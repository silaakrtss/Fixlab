"""«Bize ulaşın» formu: mesajı hukuki iziyle kaydetme, istenmeyen mesaj sınırı, admin cevap şablonları ve
cevabın e-postayla gönderilmesi.

Hukuki iz (her mesajda saklanır): IP adresi, kaynak port (vekil yoksa), tarih-saat, tarayıcı bilgisi (User-Agent),
geldiği sayfa (Referer), tarayıcı dili ve onaylanan aydınlatma metninin sürümü + onay zamanı. Cevaplarda: cevaplayan
admin, gönderilen metnin aynısı, alıcı adresi, zaman ve admin'in IP adresi. Saklama süresi:
settings.CONTACT_RETENTION_DAYS (`python manage.py iletisim_temizle`).

Cevap şablonları lang/<dil>.json'da «iletisim.sablon.<anahtar>» altındadır ve GÖNDERENİN dilinde hazırlanır
(admin paneli Türkçe olsa bile İngilizce yazan ziyaretçiye İngilizce cevap gider). {ad}, {personel} gibi yer
tutucular admin metni seçtiği anda doldurulur; admin elle {ad} yazarsa gönderirken de doldurulur.
"""
import logging
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from .i18n import M, aktif_dil, gecerli_dil, t
from .models import AuditLog, ContactMessage, ContactReply, User
from .notifications import notify_admins
from .utils import get_client_ip, get_client_port, log_action, send_contact_reply_email

logger = logging.getLogger(__name__)

# Admin'in seçebileceği hazır cevaplar (sırasıyla listelenir). «bos»: yalnızca selamlama ve imza.
SABLONLAR = ["bos", "genel", "cihaz_musteri", "cihaz_musteri_degil", "servise_davet", "fiyat", "alan_disi",
             "tesekkur"]
# Şablonlarda kullanılabilen yer tutucular (admin panelinde düğme olarak da gösterilir)
YER_TUTUCULAR = ["ad", "personel", "firma", "konu", "tarih", "telefon", "uyelik_linki", "sorgu_linki", "kayit_linki"]


class _Bos(dict):
    """Bilinmeyen yer tutucu olduğu gibi kalsın ({xyz} → {xyz}); metin bozulmasın."""
    def __missing__(self, anahtar):
        return "{" + anahtar + "}"


def doldur(metin, degerler):
    try:
        return metin.format_map(_Bos(degerler))
    # admin metninde tek başına { veya }, {0}, {ad.x} gibi şeyler varsa: metne dokunma (sayfa asla çökmesin)
    except (ValueError, IndexError, KeyError, AttributeError, TypeError):
        return metin


# ---------------------------------------------------------------- mesajı kaydetme
def musteri_bul(request, email):
    """(müşteri, giriş yapmış mı). Giriş yapmış müşteri kendisidir; değilse e-posta kayıtlı bir müşteriyle eşleşiyorsa
    o müşteri (bu kimliği KANITLAMAZ; cevap zaten o adrese gideceği için bilgi yalnızca adres sahibine ulaşır)."""
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated and user.role == User.Role.CUSTOMER:
        return user, True
    eslesen = User.objects.filter(role=User.Role.CUSTOMER, email__iexact=email, is_active=True).first()
    return eslesen, False


def limit_asildi(ip, email):
    """Aynı IP'den ya da aynı e-postadan son bir saatte settings.CONTACT_HOURLY_LIMIT kadar mesaj geldiyse True."""
    sinir = settings.CONTACT_HOURLY_LIMIT
    son_saat = ContactMessage.objects.filter(created_at__gte=timezone.now() - timedelta(hours=1))
    if ip and son_saat.filter(ip_address=ip).count() >= sinir:
        return True
    return son_saat.filter(email__iexact=email).count() >= sinir


def mesaj_kaydet(form, request):
    """Geçerli formdan mesajı hukuki iziyle kaydeder ve adminlere bildirim gönderir."""
    d = form.cleaned_data
    simdi = timezone.now()
    # Çift tıklama / sayfayı yenileyip yeniden gönderme: aynı kişiden aynı mesaj az önce geldiyse ikinci kayıt yok
    ayni = ContactMessage.objects.filter(email__iexact=d["email"], message=d["message"],
                                         created_at__gte=simdi - timedelta(minutes=2)).first()
    if ayni:
        return ayni
    musteri, girisli = musteri_bul(request, d["email"])
    meta = request.META
    mesaj = ContactMessage.objects.create(
        name=d["name"], email=d["email"], phone=d.get("phone") or "", subject=d["subject"], message=d["message"],
        language=aktif_dil(), customer=musteri, sent_logged_in=girisli, created_at=simdi,
        ip_address=get_client_ip(request), ip_port=get_client_port(request),
        user_agent=meta.get("HTTP_USER_AGENT", "")[:500], referer=meta.get("HTTP_REFERER", "")[:500],
        accept_language=meta.get("HTTP_ACCEPT_LANGUAGE", "")[:100],
        consent_version=settings.CONTACT_CONSENT_VERSION, consent_at=simdi)
    url = reverse("core:admin_message_detail", args=[mesaj.pk])
    transaction.on_commit(lambda: notify_admins(
        M("iletisim.bildirim.baslik", ad=mesaj.name),
        M("iletisim.bildirim.metin", konu=M(f"iletisim.konu.{mesaj.subject}"), ozet=mesaj.message[:150]), url=url))
    return mesaj


# ---------------------------------------------------------------- saklama süresi
def eski_mesajlari_sil(gun=None):
    """Saklama süresi (settings.CONTACT_RETENTION_DAYS) dolan mesajları cevaplarıyla birlikte siler; sayıyı döndürür."""
    gun = settings.CONTACT_RETENTION_DAYS if gun is None else gun
    eski = ContactMessage.objects.filter(created_at__lt=timezone.now() - timedelta(days=gun))
    sayi = eski.count()
    if sayi:
        eski.delete()  # cevaplar (ContactReply) CASCADE ile birlikte silinir
        logger.info("Saklama süresi dolan %s iletişim mesajı silindi", sayi)
    return sayi


def gunluk_temizlik():
    """Admin › Mesajlar açılınca çağrılır: günde en fazla bir kez eski kayıtları siler. Böylece ayrıca zamanlanmış
    görev kurmak gerekmez (`python manage.py iletisim_temizle` yine elle çalıştırılabilir). Hata sayfayı bozmaz."""
    anahtar = f"iletisim_temizlik:{timezone.localdate():%Y-%m-%d}"
    try:
        if not cache.add(anahtar, 1, 60 * 60 * 26):  # bugün zaten çalıştı
            return 0
        return eski_mesajlari_sil()
    except Exception:  # pragma: no cover  - temizlik hatası listeyi açmayı engellemesin
        logger.exception("İletişim mesajları otomatik temizlenemedi")
        return 0


# ---------------------------------------------------------------- admin cevabı
def _site(yol):
    return settings.SITE_URL.rstrip("/") + yol


def yer_tutucu_degerleri(mesaj, admin):
    dil = gecerli_dil(mesaj.language) or "tr"
    yerel = timezone.localtime(mesaj.created_at)
    return {
        "ad": mesaj.name,
        "personel": admin.display_name if admin else "",
        "firma": settings.COMPANY_NAME,
        "konu": t(f"iletisim.konu.{mesaj.subject}", dil=dil),
        "tarih": f"{yerel:%d.%m.%Y}",
        "telefon": settings.SUPPORT_PHONE,
        "uyelik_linki": _site(reverse("core:customer_register")),
        "sorgu_linki": _site(reverse("core:customer_device_lookup")),
        "kayit_linki": _site(reverse("core:customer_device_create")),
    }


def sablon_metni(anahtar, mesaj, admin):
    """Seçilen şablonun gönderenin dilinde, yer tutucuları doldurulmuş tam metni (selamlama + gövde + imza)."""
    dil = gecerli_dil(mesaj.language) or "tr"
    if anahtar not in SABLONLAR:
        anahtar = "bos"
    parcalar = [t("iletisim.sablon.selamlama", dil=dil), t(f"iletisim.sablon.{anahtar}.metin", dil=dil),
                t("iletisim.sablon.imza", dil=dil)]
    return doldur("\n\n".join(p for p in parcalar if p.strip()), yer_tutucu_degerleri(mesaj, admin))


def onerilen_sablon(mesaj):
    """Konuya ve gönderenin müşteri olup olmadığına göre önerilen şablon."""
    S = ContactMessage.Subject
    if mesaj.subject == S.DEVICE:
        return "cihaz_musteri" if mesaj.is_customer else "cihaz_musteri_degil"
    if mesaj.subject == S.PRICE:
        return "fiyat"
    return "genel"


def hazir_cevaplar(mesaj, admin):
    """Admin panelindeki seçim listesi: [{anahtar, ad (admin'in dilinde), metin (gönderenin dilinde)}]."""
    return [{"anahtar": a, "ad": t(f"iletisim.sablon.{a}.ad"), "metin": sablon_metni(a, mesaj, admin)}
            for a in SABLONLAR]


class CevapGonderilemedi(Exception):
    pass


def cevap_gonder(mesaj, admin, metin, sablon, request):
    """Cevabı e-postayla gönderir; ancak gönderim başarılıysa kaydeder ve mesajı «cevaplandı» yapar.
    Gönderilemezse CevapGonderilemedi (hiçbir şey kaydedilmez; admin metnini kaybetmez)."""
    dil = gecerli_dil(mesaj.language) or "tr"
    govde = doldur(metin.strip(), yer_tutucu_degerleri(mesaj, admin))
    yerel = timezone.localtime(mesaj.created_at)
    konu = t("iletisim.eposta.konu", dil=dil, konu=t(f"iletisim.konu.{mesaj.subject}", dil=dil),
             firma=settings.COMPANY_NAME)
    with transaction.atomic():
        # Satır kilidi: çift tıklama ya da iki admin aynı anda gönderirse ikinci istek ilkinin bitmesini bekler...
        ContactMessage.objects.select_for_update().filter(pk=mesaj.pk).first()
        # ...ve aynı metin az önce gönderildiyse ikinci kez e-posta atılmaz.
        ayni = mesaj.replies.filter(body=govde, sent_at__gte=timezone.now() - timedelta(minutes=10)).last()
        if ayni:
            return ayni
        # Projedeki diğer e-postalarla aynı yol: utils.send_* → send_mail + core/email/*.txt/.html şablonları.
        gonderildi = send_contact_reply_email(
            mesaj.email, konu, govde, quote=mesaj.message, footer=t("iletisim.eposta.alt_bilgi", dil=dil),
            quote_title=t("iletisim.eposta.alinti", dil=dil, tarih=f"{yerel:%d.%m.%Y %H:%M}"))
        if not gonderildi:
            raise CevapGonderilemedi("send_mail başarısız")
        cevap = ContactReply.objects.create(
            message=mesaj, admin=admin, admin_name=admin.display_name, template_key=sablon if sablon in SABLONLAR
            else "", subject=konu, body=govde, sent_to=mesaj.email, ip_address=get_client_ip(request))
        mesaj.status = ContactMessage.Status.ANSWERED
        mesaj.save(update_fields=["status"])
    log_action(AuditLog.Action.OTHER, user=admin, request=request, target=mesaj,
               description=f"İletişim mesajı #{mesaj.pk} e-postayla cevaplandı ({mesaj.email})")
    return cevap
