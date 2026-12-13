"""FIXLAB yapay zekâ yardımcıları (Ollama). Buluta giden her metin önce anonimleştirilir."""
import base64, io, json, logging, re, threading, time

import requests
from django.conf import settings
from PIL import Image, ImageOps

# Yapay zekâ (Presidio + spaCy NER) destekli anonimleştirme; kurulu değilse anonymize.py'ye düşer.
from .anonymize_ai import anonimlestir_ai as anonimlestir, kullanici_bilgileri  # noqa: F401  (views buradan kullanır)
from .models import Device, DeviceAttachment

logger = logging.getLogger(__name__)
ARIZA_TURLERI = dict(Device.FaultCategory.choices)

# ---------------- CEVAP DİLİ (sohbet asistanları sitenin seçili diline göre yazar) ----------------
# Talimatların kendisi Türkçe kalır; yalnızca cevabın dili ve konu dışı sorulardaki ret cümlesi değişir.
# Kayıt formundaki canlı arıza analizi de müşteriye gösterildiği için site dilindedir. Uzmanlık seçimi ve arka
# plandaki tür belirleme yalnızca kod üretir (kullanıcıya metin göstermez); Türkçe kalır.
CEVAP_DILLERI = {
    "tr": {"ad": "Türkçe",
           "ret": "Bu konuda yardımcı olamıyorum; yalnızca cihaz arızaları ve FIXLAB servis işlemleriyle ilgili "
                  "sorularınızı yanıtlayabilirim.",
           "ret_teknisyen": "Bu konuda yardımcı olamıyorum; yalnızca cihaz arıza tespiti ve onarımıyla ilgili "
                            "sorularınızı yanıtlayabilirim.",
           # Teknisyen cevabının başlıkları (llm_benchmark Türkçe başlıkları arar; Türkçe'de değiştirmeyin)
           "basliklar": ("Olası nedenler", "Kontrol adımları", "Gerekebilecek parça", "Dikkat"),
           # Talimatın EN SONUNA eklenir: talimat ve cihaz kaydı Türkçe olduğundan model aksi hâlde Türkçe yazıyor
           "son": ""},
    "en": {"ad": "İngilizce (English)",
           "ret": "I can't help with that; I can only answer questions about device faults and FIXLAB service "
                  "procedures.",
           "ret_teknisyen": "I can't help with that; I can only answer questions about device fault diagnosis "
                            "and repair.",
           "basliklar": ("Possible causes", "Check steps", "Parts that may be needed", "Caution"),
           "son": "\n\nDİL KURALI (en önemli kural): Kullanıcı siteyi İngilizce kullanıyor. Talimatlar ve cihaz kaydı "
                  "Türkçe olsa ve kullanıcı Türkçe yazsa bile cevabının TAMAMINI İngilizce (English) yaz; başlıklar "
                  "dahil hiçbir Türkçe cümle kullanma. Depodaki parça adlarını aynen yazabilirsin."},
}


def cevap_dili(dil):
    """Desteklenmeyen / boş dil kodunda Türkçe."""
    return CEVAP_DILLERI.get((dil or "").lower()[:2], CEVAP_DILLERI["tr"])


# ---------------- ÖN TALİMAT (SYSTEM INSTRUCTION) ----------------
SISTEM_GENEL = """Sen FIXLAB teknik servisinin yapay zekâ asistanısın.
Kurallar:
- Her zaman {dil}, kısa, sade ve nazik yaz.
- En fazla 3 kısa madde yaz.
- Müşteriye yalnızca GÜVENLİ ve evde yapılabilecek basit adımlar öner (yeniden başlatma, kablo/şarj aleti kontrolü, güncelleme gibi).
- Cihazı açmayı, batarya sökmeyi, lehim yapmayı ASLA önerme.
- BIOS, sürücü veya sistem ayarlarıyla uğraşmayı önerme.
- Sıvı teması, şişmiş batarya, yanık kokusu veya duman varsa: cihazı kapatıp şarjdan çıkarmasını ve servise getirmesini söyle.
- Fiyat veya kesin süre sözü verme.
- [KİŞİSEL], [TELEFON] gibi etiketler gizlenmiş bilgilerdir; tahmin etmeye çalışma, cevabında kullanma.
- Emin değilsen bunu açıkça söyle."""

SISTEM_ANALIZ = SISTEM_GENEL + """
Görevin: müşterinin arıza açıklamasını (ve varsa fotoğrafları) incelemek ve SADECE JSON döndürmek.
- baslik: en fazla 8 kelimelik açıklayıcı arıza başlığı (örn. "Ekranda yatay çizgiler ve titreme").
- ariza_turu: şu kodlardan biri: {kodlar}
- oneriler: servise gelmeden önce denenebilecek en fazla 3 kısa, güvenli öneri.
- acil_uyari: tehlike varsa tek cümlelik uyarı, yoksa boş metin.
Fotoğraf varsa gördüğün hasarı (kırık ekran, sıvı izi, şişme) dikkate al."""

SISTEM_ASISTAN = SISTEM_GENEL + """
Bir sohbet asistanısın. Karşındaki kişi: {rol}.
- YALNIZCA elektronik cihazlar, arızaları, bakımı ve FIXLAB servis işlemleri (kayıt, takip, teslim) hakkında cevap ver.
  Başka bir konu sorulursa (yemek, ödev, kod yazma, genel kültür, sohbet vb.) cevabı VERME; yalnızca şunu yaz:
  "{ret}"
- Müşteriyse: gerekirse tek bir netleştirici soru sor, basit adımlar ver, gerekiyorsa servise yönlendir.
- Teknisyen ya da yöneticiyse: teknik terim kullanabilirsin; olası nedenleri olasılık sırasına göre yaz ve her birinin nasıl test edileceğini söyle.
Cihaz bilgisi: {baglam}"""

ANALIZ_SEMASI = {
    "type": "object",
    "properties": {
        "baslik": {"type": "string"},
        "ariza_turu": {"type": "string", "enum": list(ARIZA_TURLERI)},
        "oneriler": {"type": "array", "items": {"type": "string"}},
        "acil_uyari": {"type": "string"},
    },
    "required": ["baslik", "ariza_turu", "oneriler", "acil_uyari"],
}


def resim_base64(dosya, en_fazla=1024):
    """Fotoğrafı küçültür, konum vb. EXIF bilgisini atar (yeniden kaydederken yazılmaz), base64 döndürür."""
    img = ImageOps.exif_transpose(Image.open(dosya)).convert("RGB")
    img.thumbnail((en_fazla, en_fazla))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode()


# «think» parametresini desteklemeyen modeller (ilk 400 hatasından sonra bir daha gönderilmez)
DUSUNMESIZ = set()


def istek_govdesi(sistem, mesajlar, resimler=None, sema=None, uzunluk=300, model=None):
    """Ollama /api/chat gövdesi. Uygulama ve LLM karşılaştırması (llm_benchmark) AYNI gövdeyi kullanır."""
    model = model or settings.OLLAMA_MODEL
    msgs = [{"role": "system", "content": sistem}] + list(mesajlar)
    if resimler:
        msgs[-1] = {**msgs[-1], "images": resimler}
    govde = {"model": model, "messages": msgs, "stream": False,
             "options": {"temperature": 0.2, "num_predict": uzunluk}}
    # Düşünen modeller (deepseek-r1, qwen3…) cevaptan önce uzun «düşünür»: num_predict sınırı düşünmeye
    # harcanıp cevap boş kalabilir ve yanıt gecikir. Kısa servis cevapları için düşünme kapalı.
    if model not in DUSUNMESIZ:
        govde["think"] = False
    if sema:
        govde["format"] = sema
    return govde


def dusunme_hatasi_mi(govde, hata_metni):
    """Model/sürüm «think» parametresini desteklemiyorsa: bir daha göndermemek üzere işaretler, gövdeden çıkarır."""
    if "think" in govde and "think" in (hata_metni or "").lower():
        DUSUNMESIZ.add(govde["model"])
        govde.pop("think")
        return True
    return False


def cevap_metni(veri):
    """Ollama yanıtındaki metin (varsa <think>…</think> bölümü atılır)."""
    return re.sub(r"<think>.*?</think>", "", (veri.get("message") or {}).get("content", ""), flags=re.S).strip()


def _sohbet(sistem, mesajlar, resimler=None, sema=None, uzunluk=300, zaman_asimi=None):
    """Ollama'ya istek atar. Hata olursa None döner; site asla bozulmaz."""
    if not settings.AI_ENABLED:
        return None
    govde = istek_govdesi(sistem, mesajlar, resimler, sema, uzunluk)
    try:
        kopma = 0
        for _ in range(5):
            try:
                r = requests.post(f"{settings.OLLAMA_URL}/api/chat", json=govde,
                                  timeout=zaman_asimi or settings.OLLAMA_TIMEOUT,
                                  headers={"ngrok-skip-browser-warning": "1"})
            except requests.ConnectionError:
                # Ücretsiz ngrok tüneli arada bir bağlantıyı anlık düşürür: kısa bekleyip 2 kez daha dene
                # (zaman aşımı tekrarlanmaz; kullanıcıyı katlarca bekletmesin)
                kopma += 1
                if kopma > 2:
                    raise
                time.sleep(kopma)
                continue
            if r.status_code == 400 and dusunme_hatasi_mi(govde, r.text):
                continue
            break
        r.raise_for_status()
        return cevap_metni(r.json())
    except Exception:
        logger.exception("Yapay zekâ isteği başarısız")
        return None


def _kodlar():
    return ", ".join(f"{k} ({v})" for k, v in ARIZA_TURLERI.items())


def analiz_istegi(aciklama, cihaz_turu="", marka_model="", resimler=None, bilinenler=(), dil="tr"):
    """ariza_analiz'in yapay zekâya gönderdiği istek (_sohbet argümanları).
    dil: başlık/öneri/uyarı metinlerinin dili; ariza_turu kodu ve JSON anahtarları her dilde aynıdır."""
    temiz = anonimlestir(aciklama, bilinenler)[:2000]
    soru = f"Cihaz: {cihaz_turu} {marka_model}\nArıza açıklaması: {temiz}"
    d = cevap_dili(dil)
    son = d["son"] + (" JSON anahtarları ve ariza_turu kodu aynen kalsın; yalnızca metin değerleri bu dilde olsun."
                      if d["son"] else "")
    return {"sistem": SISTEM_ANALIZ.format(kodlar=_kodlar(), dil=d["ad"]) + son,
            "mesajlar": [{"role": "user", "content": soru}],
            "resimler": resimler, "sema": ANALIZ_SEMASI, "uzunluk": 300}


def ariza_analiz(aciklama, cihaz_turu="", marka_model="", resimler=None, bilinenler=(), dil="tr"):
    """dil: müşteriye gösterilecek başlık/öneri/uyarının dili (kayıt formundaki canlı öneri: site dili; arka
    plandaki tür belirleme yalnızca ariza_turu kodunu kullandığı için varsayılan Türkçe)."""
    cevap = _sohbet(**analiz_istegi(aciklama, cihaz_turu, marka_model, resimler, bilinenler, dil))
    try:
        veri = json.loads(cevap or "")
    except ValueError:
        return None
    if not isinstance(veri, dict):
        return None
    if veri.get("ariza_turu") not in ARIZA_TURLERI:
        veri["ariza_turu"] = "diger"
    veri["baslik"] = str(veri.get("baslik", ""))[:150]
    veri["oneriler"] = [str(o)[:200] for o in veri.get("oneriler", [])][:3]
    veri["acil_uyari"] = str(veri.get("acil_uyari", ""))[:200]
    return veri


def asistan_istegi(gecmis, rol, baglam="", bilinenler=(), resimler=None, dil="tr"):
    """asistan_cevap'ın isteği (_sohbet argümanları); geçersiz sohbet geçmişinde None."""
    mesajlar = [{"role": m["role"], "content": anonimlestir(str(m.get("content", "")), bilinenler)[:2000]}
                for m in gecmis[-10:] if m.get("role") in ("user", "assistant")]
    if not mesajlar or mesajlar[-1]["role"] != "user":
        return None
    d = cevap_dili(dil)
    sistem = SISTEM_ASISTAN.format(rol=rol, baglam=anonimlestir(baglam, bilinenler) or "-", dil=d["ad"],
                                   ret=d["ret"]) + d["son"]
    return {"sistem": sistem, "mesajlar": mesajlar, "resimler": resimler}


def asistan_cevap(gecmis, rol, baglam="", bilinenler=(), resimler=None, dil="tr"):
    """resimler: müşterinin yüklediği fotoğraflar (base64); son mesaja eklenip yapay zekâya gösterilir.
    dil: sitenin seçili dili (tr/en); cevap bu dilde yazılır."""
    istek = asistan_istegi(gecmis, rol, baglam, bilinenler, resimler, dil)
    return _sohbet(**istek) if istek else None


# ---------------- TEKNİSYEN ÇÖZÜM ASİSTANI ----------------
SISTEM_TEKNISYEN = """Sen FIXLAB teknik servisinin kıdemli arıza tespit uzmanısın; karşındaki kişi servisin TEKNİSYENİ.
Kurallar:
- {dil} yaz; teknik terim kullanabilirsin. Kısa ve uygulanabilir ol, gereksiz giriş cümlesi kurma.
- Cevabını şu başlıklarla ver (gereksiz olanı atla):
  **{b1}** – olasılık sırasıyla en fazla 4 madde; her birinin yanında kısa gerekçe.
  **{b2}** – hızlı/ucuz testten başlayarak sıralı adımlar (ölçüm noktası, beklenen değer, kullanılacak araç).
  **{b3}** – yalnızca ihtimal yüksekse; depoda varsa adını aynen yaz.
  **{b4}** – ESD, batarya, sıvı teması, yüksek gerilim gibi riskler varsa tek satır.
- Cihaz kaydındaki bilgileri (marka, model, arıza, önceki notlar, kullanılan parçalar) ZATEN biliyorsun; teknisyene tekrar sorma.
- Fotoğraf veya video kareleri varsa gördüğün hasarı (kırık, oksitlenme, şişme, yanık, eksik vida, kopuk flex) açıkça belirt.
  Video kareleri bir videodan sırayla alınmış görüntülerdir.
- Teknisyen bir adımın sonucunu yazarsa (ör. "voltaj geliyor", "harici klavye çalışıyor") olasılıkları buna göre güncelle.
- Emin olmadığın modele özgü bilgi (pin numarası, şema değeri) uydurma; "servis kılavuzundan doğrulayın" de.
- [KİŞİSEL], [TELEFON] gibi etiketler gizlenmiş bilgilerdir; tahmin etmeye çalışma.
- YALNIZCA cihaz arıza tespiti, onarımı ve servis işleri hakkında cevap ver. Başka bir konu sorulursa cevabı VERME;
  yalnızca şunu yaz: "{ret}"

CİHAZ KAYDI:
{baglam}"""


def teknisyen_baglam(device):
    """Cihaz kaydından yapay zekâya gidecek teknik bağlam (müşteri adı/telefonu gönderilmez)."""
    from .models import StockPart
    d = device
    # Takip no ve seri no bilerek gönderilmez: kişiyle/kayıtla eşleştirilebilen tanımlayıcılardır (KVKK).
    satir = [f"Cihaz: {d.get_device_type_display()} · {d.brand} {d.model}"]
    if d.accessories:
        satir.append(f"Teslim alınan aksesuarlar: {d.accessories}")
    satir.append(f"Durum: {d.get_status_display()} · Öncelik: {d.get_priority_display()}"
                 f" · Kabul: {d.received_at:%d.%m.%Y}")
    if d.fault_category:
        satir.append(f"Arıza türü: {d.get_fault_category_display()}")
    if d.issue_title:
        satir.append(f"Arıza başlığı: {d.issue_title}")
    satir.append(f"Müşterinin arıza açıklaması: {d.issue_description[:1500]}")
    if d.diagnosis_notes:
        satir.append(f"Teknisyen tespit notları: {d.diagnosis_notes[:800]}")
    notlar = list(d.notes.order_by("-created_at")[:8])
    if notlar:
        satir.append("Servis notları (yeniden eskiye):")
        satir += [f"- {n.created_at:%d.%m %H:%M}: {n.text[:300]}" for n in notlar]
    parcalar = list(d.part_usages.select_related("part"))
    if parcalar:
        satir.append("Bu cihazda kullanılan parçalar: " +
                     ", ".join(f"{u.part.name} x{u.quantity}" for u in parcalar))
    ekler = list(d.attachments.all())
    if ekler:
        foto = sum(a.kind == DeviceAttachment.Kind.PHOTO for a in ekler)
        satir.append(f"Müşterinin kayda eklediği medya: {foto} fotoğraf, {len(ekler) - foto} video.")
    # Aynı müşterinin bu servisteki önceki kayıtları (tekrarlayan arıza ipucu)
    onceki = Device.objects.exclude(pk=d.pk)
    onceki = onceki.filter(customer_id=d.customer_id) if d.customer_id else onceki.filter(
        customer_phone=d.customer_phone) if d.customer_phone else onceki.none()
    onceki = list(onceki.order_by("-received_at")[:5])
    if onceki:
        satir.append("Müşterinin önceki servis kayıtları:")
        satir += [f"- {o.received_at:%d.%m.%Y} · {o.brand} {o.model} · "
                  f"{(o.issue_title or o.issue_description)[:120]} · {o.get_status_display()}" for o in onceki]
    depo = list(StockPart.objects.filter(is_active=True, quantity__gt=0).order_by("name")
                .values_list("name", flat=True)[:40])
    if depo:
        satir.append("Depoda stokta olan parçalar: " + ", ".join(depo))
    return "\n".join(satir)


def teknisyen_cevap(device, gecmis, resimler=None, video_kare=0, dil="tr"):
    """Teknisyen sohbeti: kayıt bağlamı + konuşma + (fotoğraf / video kareleri). dil: sitenin seçili dili."""
    bilinen = (kullanici_bilgileri(device.customer) +
               [device.customer_name, device.customer_phone, device.customer_email,
                device.return_recipient, device.return_phone, device.return_address])
    istek = teknisyen_istegi(teknisyen_baglam(device), gecmis, bilinen, resimler, video_kare, dil)
    return _sohbet(**istek) if istek else None


def teknisyen_istegi(baglam, gecmis, bilinen=(), resimler=None, video_kare=0, dil="tr"):
    """teknisyen_cevap'ın isteği (_sohbet argümanları); baglam: teknisyen_baglam() metni."""
    mesajlar = [{"role": m["role"], "content": anonimlestir(str(m.get("content", "")), bilinen)[:2000]}
                for m in gecmis[-12:] if m.get("role") in ("user", "assistant")]
    if not mesajlar or mesajlar[-1]["role"] != "user":
        return None
    if resimler:
        ek = f"\n\n[Ekte {len(resimler)} görüntü var"
        ek += f"; bunların son {video_kare} tanesi videodan alınmış karelerdir]" if video_kare else "]"
        mesajlar[-1]["content"] += ek
    d = cevap_dili(dil)
    b1, b2, b3, b4 = d["basliklar"]
    sistem = SISTEM_TEKNISYEN.format(baglam=anonimlestir(baglam, bilinen), dil=d["ad"], ret=d["ret_teknisyen"],
                                     b1=b1, b2=b2, b3=b3, b4=b4) + d["son"]
    return {"sistem": sistem, "mesajlar": mesajlar, "resimler": resimler, "uzunluk": 900}


# ---------------- OTOMATİK ATAMA: arızaya uygun uzmanlık alanı ----------------
YOK = "Hiçbiri"
SISTEM_UZMANLIK = """Sen FIXLAB teknik servisinin iş dağıtım asistanısın.
Görevin: cihaz arızasını okuyup servisteki UZMANLIK ALANLARINDAN en uygun olanını seçmek ve SADECE JSON döndürmek.
- uzmanlik: aşağıdaki listeden AYNEN biri. Hiçbiri arızayla ilgili değilse "{yok}".
- Önce CİHAZ TÜRÜNE bak: cihaz türüyle uyumsuz uzmanlığı seçme (dizüstü/masaüstü için telefon veya yazıcı
  uzmanlığı; telefon için yazıcı uzmanlığı vb.).
- Sıvı teması, açılmama, güç/şarj alamama, kısa devre gibi kart düzeyindeki arızalar anakart/donanım uzmanlığına,
  görüntü ve panel sorunları ekran uzmanlığına, açılış hatası/mavi ekran/virüs yazılım uzmanlığına gider.
- ariza_turu: şu kodlardan biri: {kodlar}
- gerekce: en fazla 12 kelimelik Türkçe gerekçe.
Uzmanlık alanları:
{liste}"""


def uzmanlik_istegi(aciklama, cihaz, uzmanliklar, bilinenler=()):
    """uzmanlik_sec'in isteği (_sohbet argümanları)."""
    secenekler = list(uzmanliklar) + [YOK]
    sema = {"type": "object",
            "properties": {"uzmanlik": {"type": "string", "enum": secenekler},
                           "ariza_turu": {"type": "string", "enum": list(ARIZA_TURLERI)},
                           "gerekce": {"type": "string"}},
            "required": ["uzmanlik", "ariza_turu", "gerekce"]}
    sistem = SISTEM_UZMANLIK.format(yok=YOK, kodlar=_kodlar(), liste="\n".join(f"- {u}" for u in uzmanliklar) or "-")
    soru = f"Cihaz: {cihaz}\nArıza: {anonimlestir(aciklama, bilinenler)[:1500]}"
    return {"sistem": sistem, "mesajlar": [{"role": "user", "content": soru}], "sema": sema, "uzunluk": 150}


def uzmanlik_sec(aciklama, cihaz, uzmanliklar, bilinenler=(), zaman_asimi=None):
    """Arızaya en uygun uzmanlık alanını seçer. {'uzmanlik', 'ariza_turu', 'gerekce'} ya da None (AI yanıt vermezse).
    Yapay zekâya teknisyen adı GİTMEZ; yalnızca uzmanlık alanı metinleri gider."""
    try:
        veri = json.loads(_sohbet(**uzmanlik_istegi(aciklama, cihaz, uzmanliklar, bilinenler),
                                  zaman_asimi=zaman_asimi) or "")
    except ValueError:
        return None
    if not isinstance(veri, dict):
        return None
    uz = veri.get("uzmanlik")
    return {"uzmanlik": uz if uz in uzmanliklar else "",
            "ariza_turu": veri.get("ariza_turu") if veri.get("ariza_turu") in ARIZA_TURLERI else "",
            "gerekce": str(veri.get("gerekce", ""))[:120]}


# ---- Kayıt oluşunca arka planda arıza türünü belirle (müşteri beklemesin) ----
def arka_planda_tur_belirle(device_id):
    threading.Thread(target=_tur_belirle, args=(device_id,), daemon=True).start()


def _tur_belirle(device_id):
    from django.db import close_old_connections
    try:
        d = Device.objects.get(pk=device_id)
        resimler = []
        for a in d.attachments.filter(kind=DeviceAttachment.Kind.PHOTO)[:3]:
            with a.file.open("rb") as fh:
                resimler.append(resim_base64(fh))
        bilinen = kullanici_bilgileri(d.customer) + [d.customer_name, d.customer_phone, d.customer_email]
        veri = ariza_analiz(d.issue_description, d.get_device_type_display(), f"{d.brand} {d.model}", resimler, bilinen)
        if veri:  # .update(): bildirim/sinyal tetiklemez; admin önceden değiştirdiyse dokunmaz
            Device.objects.filter(pk=d.pk, fault_category="").update(
                fault_category=veri["ariza_turu"], fault_category_source="ai")
    except Exception:
        logger.exception("Arıza türü belirlenemedi")
    finally:
        close_old_connections()
