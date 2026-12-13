# FIXLAB — Teknik Servis Yönetim Sistemi · 5. hafta

> Bu branch projenin **5. hafta** sonundaki hâlidir. Her haftanın son hâli ayrı bir branch'te durur:
> `1.hafta` → `2.hafta` → `3.hafta` → `4.hafta` → `5.hafta`.

FIXLAB, elektronik cihaz tamir servisleri için web tabanlı bir yönetim sistemidir. Müşteri cihazını internetten kaydeder,
servis süreci (teslim alma → arıza tespiti → onarım → kargo) tek yerden yürütülür; müşteri her aşamayı takip kodu ile izler.
Django 5 ile yazılmıştır; arayüz Türkçe ve İngilizcedir.

## Kimler ne yapar?

**Müşteri** (`/musteri/`)
- Üye olur (e-posta doğrulamalı), cihazını fotoğraf/videoyla kaydeder, `TS-YYYY-NNNN` takip kodu alır.
- Kayıt sırasında yapay zekâ asistanı arızayı ön analiz eder ve basit sorunlar için çözüm önerir.
- Cihaz durumunu zaman çizelgesinden izler; onarım ücretini onaylar ya da reddeder, kargo kodu oluşturur, teslim aldığını bildirir.
- Ödemeyi kartla yapar (**simülasyon** — gerçek tahsilat yok; e-posta koduyla doğrulama ve ödeme belgesi).

**Teknisyen** (`/teknisyen/`)
- Kendisine atanan cihazları görür, işlem kaydı ve ücret girer, stoktan parça talep eder.
- Cihaz ekranındaki yapay zekâ asistanından teşhis desteği alır; onarılan cihazı kargoya verir, geçmiş işlerini görür.

**Yönetici** (`/panel/`)
- Tüm cihazlar, yeni kayıtlar, servise getirilen cihazı müşteri adına kaydetme, teknisyene atama (iş yüküne göre sıralı).
- Serviste elden alınan ödemeyi kaydetme («Ödeme alındı»: alınan tutar, nakit / POS / havale, not); yanlış girilirse geri alma.
- Elden teslim cihazlarda «Teslim edildi» kaydı (ödemesi alınmamış cihaz teslim edilemez). Onarılamayan cihaz da müşteriye iade edilir (kargoyla ya da elden); teknisyen isteğe bağlı inceleme ücreti girebilir. Ödeme alındıktan sonra onarım ücreti ve parça kullanımı kilitlenir.
- Personel yönetimi (ekleme, izin takvimi, pasife alma, teknisyenin ekranını onun gözünden görüntüleme).
- Stok deposu (parça girişi/çıkışı, hareket kaydı, parça talebi onayı), iletişim formu mesajları, bildirimler.
- Raporlar: aylık gelir ve tamamlanan iş, ortalama onarım süresi, teknisyen performansı; dönem seçimi (3/6/12 ay, bu yıl) ve Excel'e (CSV) aktarma.

**Herkes:** zil bildirimleri (tarayıcı bildirimi dahil), açık/koyu tema, TR/EN dil seçimi (bildirim ve e-postalar da kullanıcının seçtiği dilde gelir), e-posta ile şifre sıfırlama, giriş deneme sınırı (15 dakikada aynı hesaba 5 / aynı IP'den 20 hatalı deneme).

**Bekleyen kayıt hatırlatması:** Onay, ödeme, cihazın servise gönderilmesi ya da teslim alınması 3 gün aynı aşamada beklerse müşteriye e-posta + bildirim, yöneticilere ve sorumlu teknisyene «gecikme» bildirimi gider. Ödemesi alınıp 3 gündür geri kargoya verilmeyen cihazda yalnızca personel uyarılır. Her bekleme için bir kez gönderilir; kontrol site kullanılırken saatte bir arka planda kendiliğinden yapılır (`python manage.py hatirlatma_gonder [--deneme]` ile elle de çalışır).

## 5. haftada yapılanlar

- **Raporlar** (`/panel/raporlar/`): aylık gelir ve tamamlanan iş, ortalama onarım süresi, teknisyen performansı; dönem seçimi ve CSV'ye aktarma.
- **İletişim formu ve Mesajlar**: ziyaretçiler «Bize ulaşın» formundan yazar, yönetici panelden e-postayla cevaplar; saklama süresi dolan mesajlar silinir (KVKK).
- **Elden ödeme**: serviste alınan ödemeyi kaydetme (tutar, nakit / POS / havale), yanlış girişi geri alma, elden teslim.
- **Onarılamayan cihazın iadesi**: isteğe bağlı inceleme ücreti, kargoyla ya da elden iade; ücretsiz iade.
- **Bekleyen kayıt hatırlatması**: 3 gün aynı aşamada bekleyen kayıtlarda müşteriye e-posta + bildirim, personele bildirim.
- **Alıcının dilinde bildirim ve e-posta**: her kullanıcının seçtiği dil (TR/EN) hesabında saklanır.
- **Giriş deneme sınırı**: kaba kuvvet şifre denemesine karşı hesap ve IP başına sınır.
- **LLM karşılaştırmasına iki model eklendi:** `qwen4:35b-a3b` (93.1 puanla birinci sıraya yerleşti) ve
  `kimi-vl:a3b-instruct` (64.4, 5. sıra). Böylece karşılaştırılan model sayısı 5'ten 7'ye çıktı. Ölçütlere **halüsinasyon**
  (uydurma bilgi oranı) ve **«hep aynı yanlış»** (tutarlı ama yanlış cevap) eklendi; tüm modellerin puanları bu ölçütlerle
  yeniden hesaplandı. Ölçütlerden önceki sonuçlar `*_halusinasyon_oncesi.*` dosyalarında duruyor.
- Mantık ve tutarlılık düzeltmeleri (ödeme tutarı doğrulama, ödeme sonrası ücret/parça kilidi, atamada yarış durumu vb.).
- `.env.example`, sabit sürümlü `requirements.txt` ve bu README eklendi.
- Testler 474'ten 602'ye çıktı; son tam çalıştırmada 629 testin hepsi geçti.

## Öne çıkan teknik özellikler

| Özellik | Açıklama | Kod |
|---|---|---|
| LDAP kimlik doğrulama | Kullanıcı bilgileri ve şifreler OpenLDAP'ta; rol, kullanıcının bulunduğu OU'dan gelir | `core/directory.py`, `core/ldap_backend.py`, `core/accounts.py` |
| PostgreSQL | Cihaz, stok, bildirim, işlem kayıtları (geliştirme/testte SQLite da çalışır) | `core/models.py` |
| Yapay zekâ (Ollama) | Arıza türü tahmini, fotoğraf analizi, müşteri ve teknisyen asistanı | `core/ai.py` |
| Otomatik atama | Yeni kaydı arıza türüne ve iş yüküne göre uygun teknisyene atar | `core/auto_assign.py` |
| KVKK anonimleştirme | Yapay zekâya giden metinden ad, telefon, adres vb. önce bilgisayarda çıkarılır (kural tabanlı + isteğe bağlı Türkçe NER) | `core/anonymize.py`, `core/anonymize_ai.py` |
| LLM karşılaştırması | Yerel ve bulut modelleri uygulamanın gerçek görevleriyle puanlar (30 vaka, fotoğraf testi, kör insan değerlendirmesi) | `core/management/commands/llm_benchmark.py`, `llm_karsilastirma/` |
| Raporlar | Gelir, onarım süresi ve teknisyen performansı durum geçmişinden hesaplanır; CSV dışa aktarma | `core/reports.py` |
| Çok dillilik | Metinler koddan ayrı JSON dosyalarında | `lang/tr.json`, `lang/en.json`, `core/i18n.py` |

LLM karşılaştırmasında (Aralık 2026, 7 model) ilk sıralar: `qwen4:35b-a3b` 93.1 · `gemma3:12b` 90.7 · `qwen3.8:27b` 89.8.
Ayrıntılı rapor: [`llm_karsilastirma/sonuc_20261204_1820.md`](llm_karsilastirma/sonuc_20261204_1820.md).

## Hızlı başlangıç

Gerekenler: Python 3.10+ (3.12 ile geliştirildi) ve Docker Desktop.

```
python -m venv .venv
.venv\Scripts\activate                 (Linux/macOS: source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env                 (Linux/macOS: cp .env.example .env)
docker compose up -d                   (PostgreSQL + OpenLDAP)
python manage.py migrate
python manage.py ldap_bootstrap
python manage.py runserver
```

- Personel girişi: <http://127.0.0.1:8000/giris/> · Müşteri girişi: <http://127.0.0.1:8000/musteri/giris/>
- Docker olmadan denemek için `.env` içinde `DB_ENGINE=sqlite` ve `LDAP_ENABLED=0` yazın.

Adım adım kurulum, yapay zekâ/NER kurulumu, LLM karşılaştırmasını çalıştırma ve sorun giderme: **[CALISTIRMA.md](CALISTIRMA.md)**.

## Testler

```
python manage.py test core
```

Testler SQLite ve bellek içi sahte LDAP kullanır; Docker gerekmez.

## Klasör yapısı

```
config/               Django ayarları ve kök URL'ler
core/                 Uygulamanın tamamı
  models.py           Veri modeli (kullanıcı, cihaz, stok, bildirim, ödeme…)
  views.py, urls.py   Sayfalar
  templates/core/     HTML şablonları (email/ altında e-posta şablonları)
  static/core/        CSS, JS, görseller
  management/commands/  ldap_bootstrap, ldap_check, llm_benchmark, iletisim_temizle, hatirlatma_gonder…
  tests*.py           Testler
lang/                 Arayüz metinleri (tr.json, en.json)
llm_karsilastirma/    LLM karşılaştırma fotoğrafları ve sonuç raporları
tools/                sqlite_to_postgres.py (eski SQLite verisini taşıma)
docker-compose.yml    PostgreSQL + OpenLDAP
.env.example          Ortam ayarları örneği
```
