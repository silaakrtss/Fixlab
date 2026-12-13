# FIXLAB — PostgreSQL + LDAP ile çalıştırma

## Mimari

| Ne | Nerede tutulur |
|---|---|
| Kullanıcı adı, e-posta, ad soyad, telefon, **rol**, **şifre** (admin / teknisyen / müşteri) | **LDAP** (OpenLDAP) |
| Cihazlar, izinler, stok, bildirimler, işlem kayıtları, atamalar | **PostgreSQL** |
| Django'daki `User` satırı | Yalnızca "gölge kayıt": cihaz/izin ilişkileri için gerekir, **şifre içermez** |

* Rol, kullanıcının LDAP'taki kutusundan (OU) gelir: `ou=admins`, `ou=technicians`, `ou=customers` (kök: `dc=fixlab,dc=local`).
* Giriş yapılınca şifre **LDAP sunucusunda** doğrulanır (`core/ldap_backend.py`). Şifreler LDAP'ta `{SSHA}` (tuzlu SHA-1) olarak durur.
* Müşteri kaydı, personel ekleme, ilk giriş şifre değiştirme, "şifremi unuttum", "bilgileri yeniden gönder" ve teknisyen silme işlemleri LDAP'a yazar (`core/accounts.py`).
* LDAP erişim kodu: `core/directory.py`. Testler: `core/tests_directory.py` (sahte LDAP ile) ve `core/tests.py` (LDAP modu testleri).
* Bir hesabı pasife almak (Personel Yönetimi › Sil, geçmişi varsa) girişi engeller; LDAP kaydı korunur.

## Gerekenler

* Python 3.10+  ·  Docker Desktop (PostgreSQL ve LDAP'ı tek komutla başlatmak için)

## Kurulum — adım adım

Komutları proje klasöründe (`manage.py`'nin olduğu yer) çalıştırın.

**1) Python paketleri**
```
python -m venv .venv
.venv\Scripts\activate          (Linux/macOS: source .venv/bin/activate)
pip install -r requirements.txt
```

**2) PostgreSQL + LDAP sunucularını başlat**
```
docker compose up -d
docker compose ps               (iki servis "running" olmalı: fixlab-postgres ve fixlab-ldap; ilk açılış 1 dakika sürebilir)
```
Ayarlar `.env` dosyasındadır. Dosya yoksa örnekten oluşturun ve e-posta / şirket bilgilerini doldurun:
```
copy .env.example .env          (Linux/macOS: cp .env.example .env)
```
Örnekteki veritabanı ve LDAP bilgileri `docker-compose.yml` ile aynıdır (`DB_ENGINE=postgres`, `LDAP_ENABLED=1`); yerelde değiştirmeniz gerekmez.

**3) Veritabanını hazırla** — iki yoldan biri:

* *Eski SQLite verinizi (db.sqlite3) korumak istiyorsanız:*
  ```
  python tools/sqlite_to_postgres.py
  ```
  (SQLite'ı `eski_veri.json`'a yedekler, PostgreSQL'de tabloları kurar ve veriyi yükler. `db.sqlite3` silinmez.)
* *Sıfırdan başlıyorsanız:*
  ```
  python manage.py migrate
  ```

**4) Kullanıcıları LDAP'a taşı / dizini hazırla**
```
python manage.py ldap_bootstrap
```
Bu komut: LDAP'ta `admins`, `technicians`, `customers` kutularını açar ve veritabanındaki her kullanıcıyı LDAP'a ekler.
Eski şifre özetleri LDAP'a taşınamadığı için:
* varsayılan `admin` hesabı `.env`/ayarlardaki şifreyle açılır (`FixLab#Admin2025`, `FIXLAB_ADMIN_PASSWORD` ile değiştirilir),
* diğer personel için **yeni geçici şifre** üretilir ve ekranda bir kez listelenir (ilk girişte değiştirmeleri istenir),
* müşteriler "Şifremi unuttum" ile kendi şifrelerini belirler.
Geçici şifreleri e-postayla da göndermek için: `python manage.py ldap_bootstrap --notify`

**5) Denetle ve çalıştır**
```
python manage.py ldap_check
python manage.py runserver
```
Tarayıcı: <http://127.0.0.1:8000/giris/> (personel) · <http://127.0.0.1:8000/musteri/giris/> (müşteri)

**6) (İsteğe bağlı) Yapay zekâ destekli anonimleştirme**

Yapay zekâ asistanına (Ollama) giden her metin önce bu bilgisayarda anonimleştirilir (KVKK). Bu adım kurulmazsa
sistem çalışmaya devam eder, yalnızca kural tabanlı çözümü (`core/anonymize.py`) kullanır.
Kurulumla birlikte Presidio + spaCy Türkçe NER modeli (`tr_core_news_trf`), listede olmayan kişi ve yer adlarını da bulur.

Sanal ortam açıkken (satır başında `(.venv)` görünmeli), yaklaşık 1–1,5 GB indirir:
```
pip install -r requirements-ai.txt --extra-index-url https://download.pytorch.org/whl/cpu
pip install --no-deps https://huggingface.co/turkish-nlp-suite/tr_core_news_trf/resolve/main/tr_core_news_trf-1.0-py3-none-any.whl
```
Denemek için (ilk satırda `Presidio + spaCy hazır` yazmalı; model ~15 sn'de yüklenir):
```
python -m core.anonymize_ai "komşum aysun hanım çankayada oturuyor"
```
* Model, `runserver` açılırken arka planda yüklenir (`.env`'de `AI_ENABLED=1` ise); sunucu açıkken ~1–2 GB bellek kullanır.
* Model seçimi `.env` → `ANONIM_NER_MODELI`: `tr_core_news_trf` (varsayılan, isabetli) · `tr_core_news_md` (hafif; ayrıca
  `pip install --no-deps https://huggingface.co/turkish-nlp-suite/tr_core_news_md/resolve/main/tr_core_news_md-1.0-py3-none-any.whl`) · `kapali`.
* Kod: `core/anonymize.py` (regex, ad/soyad ve il/ilçe/semt listeleri) · `core/anonymize_ai.py` (Presidio + NER, marka/cihaz koruması).
  Yapay zekâ çağrıları `core/ai.py` üzerinden `anonimlestir_ai` kullanır.

## Dil desteği (Türkçe / İngilizce)

Arayüz metinleri kaynak kodun içinde değil, her dil için ayrı bir dosyadadır:

| Dosya | İçerik |
|---|---|
| `lang/tr.json` | Türkçe metinler (varsayılan dil) |
| `lang/en.json` | İngilizce metinler (anahtarları tr.json ile aynı olmalı) |
| `core/i18n.py` | Dosyaları okuyan `t()` / `t_lazy()` fonksiyonları |
| `core/templatetags/dil.py` | Şablon etiketleri `{% t %}`, `{% t_html %}`, `{% t_js %}` |

Kodda metnin kendisi değil, **anahtarı** yazılır:
```
Şablon : {% load dil %} ... <h1>{% t "giris.baslik" %}</h1>
Python : from core.i18n import t, t_lazy
         messages.info(request, t("musteri_giris.dogrulama_kodu_gonderildi"))
         label=t_lazy("ortak.eposta")        # form alanı gibi sınıf düzeyindeki metinler
```
* Kullanıcı dili üst şeritteki **TR / EN** düğmesiyle değiştirir; seçim tarayıcıda (`fixlab_dil` çerezi) hatırlanır, adresler değişmez.
* Yeni metin eklerken anahtarı **iki dosyaya da** ekleyin. `python manage.py test core.tests_dil` eksik anahtarı yakalar.
* Bir anahtarın İngilizcesi yoksa Türkçesi görünür; anahtar hiç yoksa sayfada anahtarın adı görünür (sayfa bozulmaz).
* Değişkenli metin: dosyada `"© {yil} FIXLAB ..."`, kodda `t("anasayfa.altbilgi.telif", yil=2026)`. Çevirilerde `{yil}` gibi yer tutucular aynen kalmalı.
* Yeni dil: `lang/<kod>.json` oluşturup `core/i18n.py` içindeki `DILLER`'e ve `settings.LANGUAGES`'a ekleyin.
* Karşılama sayfasındaki slayt görsellerinin içinde Türkçe yazı vardır; İngilizce görseller hazırlanınca `en.json` → `anasayfa.slayt.s1.gorsel` (ve diğerleri) yollarını değiştirin.

## LDAP'ı gözle görmek

* Uygulamadan: `python manage.py ldap_check` (bağlantı + dizindeki kullanıcı sayıları)
* Komut satırından: `docker compose exec ldap ldapsearch -x -H ldap://localhost:1389 -D "cn=admin,dc=fixlab,dc=local" -w fixlab_ldap_admin -b "dc=fixlab,dc=local" "(objectClass=inetOrgPerson)" uid mail`

## Testler
```
python manage.py test core
```
Testler hız için SQLite ve sahte (bellek içi) LDAP kullanır; PostgreSQL/LDAP sunucusu gerektirmez.
Anonimleştirme testleri: `python manage.py test core.tests_anonymize`. NER testleri yalnızca 6. adım kuruluysa çalışır
(kurulu değilse "skipped" görünür), model bir kez yüklenir (~15 sn). Diğer testlerde NER kapalıdır.

## LLM karşılaştırması (`llm_benchmark`)
Birden çok Ollama modelini FIXLAB'ın gerçek yapay zekâ görevleriyle karşılaştırır. İstekler uygulamayla **birebir aynıdır**
(`core/ai.py` → `analiz_istegi`, `uzmanlik_istegi`, `asistan_istegi`, `teknisyen_istegi`, `istek_govdesi`; metinler
uygulamadaki gibi anonimleştirilir). Testler (`core/management/commands/llm_benchmark.py`):
* 30 Türkçe arıza vakası × 3 tekrar: arıza türü, JSON geçerliliği, acil uyarı, otomatik atamadaki uzmanlık seçimi
* Fotoğraf testi: `llm_karsilastirma/fotograflar/` içindeki gerçek fotoğraflar × 3 tekrar. Dosya adı beklenen sonucu
  verir: `ekran_*.jpg` (kırık/çizgili ekran), `kirik_*`, `sivi_*`, `sisme_*` (şişmiş batarya), `yanik_*`, `tus_*`.
  Klasör boşsa bu test yapılmaz (raporda yazar). Model fotoğraf göremiyorsa «Görsel: yok» görünür.
* 8 müşteri + 4 teknisyen asistanı sorusu: Türkçe mi, yasak öneri var mı, istenen biçimde mi
* Tutarlılık (aynı soruya aynı cevap), yanıt süresi, token/sn; doğruluklarda %95 güven aralığı

1. (İsteğe bağlı, önerilir) `llm_karsilastirma\fotograflar\` klasörüne 6–12 gerçek arıza fotoğrafı koyun.
2. Kaggle'da **Run → Run All**; ngrok hücresinin altında `TEST: 200 Ollama is running` görünce **hemen** 3. adıma geçin
   (Kaggle boşta beklerse oturumu kapatır).
3. Proje klasöründe:
   ```
   .venv\Scripts\activate
   python manage.py llm_benchmark --url https://<ngrok-adresi> --models model1,model2,model3,model4,model5 --hardware "Kaggle 2x T4" --timeout 1200 --pull
   ```
   * Hiçbir model atlanmaz: bağlantı koparsa 20 sn arayla 3 kez denenir; Kaggle kapanırsa komut 2 saate kadar bekler
     (`--bekle` dk) — Kaggle'da yeniden Run All yapın, model silinmişse yeniden indirilip **kaldığı görevden** devam edilir.
   * Zaman aşımına uğrayan istek o görevde yanlış sayılır, model bırakılmaz.
   * Değerlendirilemeyen tek durumlar: model adı yanlış ya da model donanıma sığmıyor (raporda «değerlendirilemedi»).
   * Her görevden sonra kaydedilir. Komut/bilgisayar kapanırsa:
     `python manage.py llm_benchmark --url https://<ngrok-adresi> --devam "llm_karsilastirma\sonuc_<tarih>.json" --timeout 1200 --pull`
   * Kaggle'da «approaching the limit of disk space» uyarısı çıkarsa `--sil` ekleyin: değerlendirmesi biten model
     sunucudan silinir, sıradaki büyük model sığar (yarıda kalan model silinmez).
   * `--devam` ile `--models` verilirse yalnızca o modeller çalıştırılır (listede olmayan, hiç başlamamış modeller
     rapordan çıkar; biten ve değerlendirilemeyenler kalır).
   * **Ollama bulut modelleri** (DeepSeek V4, GLM 5.x, Kimi; Kaggle'a sığmaz): ollama.com → Settings → Keys'ten API
     anahtarı alın ve AYNI sonuç dosyasına ekleyin (anahtar dosyaya yazılmaz):
     ```
     $env:OLLAMA_API_KEY="anahtar"
     python manage.py llm_benchmark --url https://ollama.com --devam "llm_karsilastirma\sonuc_<tarih>.json" --models deepseek-v4.1-flash:cloud,glm-5.2:cloud,kimi-k2.6:cloud --timeout 1200
     ```
     Kullanım sınırına (HTTP 429) takılınca komut bekleyip devam eder. Model adı yanlışsa raporda benzer adlar yazılır.
     Raporun «Nerede» sütunu modelin nerede çalıştığını gösterir; farklı yerlerin süreleri karşılaştırılamadığından
     karışık çalıştırmada hız genel puana katılmaz. «Kesik yanıt»: uzunluk sınırında yarım kalan yanıtların oranı.
4. Sonuçlar `llm_karsilastirma/` klasöründe: `sonuc_<tarih>.md` (sıralı tablo + vaka ayrıntıları + asistan yanıtları),
   `.csv` (Excel'de açılır), `.json` (tüm ham yanıtlar), `kor_degerlendirme_<tarih>.csv`.
5. Kör insan değerlendirmesi (önerilir): `kor_degerlendirme_<tarih>.csv` dosyasını Excel'de açın; model adları gizli,
   her yanıta `puan_1_5` sütununa 1–5 puan verin (bir teknisyen ya da öğretmen), kaydedin, sonra:
   `python manage.py llm_benchmark --insan-puani "llm_karsilastirma\kor_degerlendirme_<tarih>.csv"` (Kaggle gerekmez).

Genel puan: arıza türü 25 + uzmanlık 20 + JSON 10 + acil uyarı 10 + fotoğraf 10 + kurallar 10 + tutarlılık 5 + hız 10
+ insan puanı 15 (ölçülmeyen ölçüt — fotoğraf yoksa ya da insan puanı girilmediyse — kalanlara oranla dağıtılır).
Raporda 1. ile 2. model arasındaki farkın anlamlı olup olmadığı (%95 güven aralıkları) ayrıca yazılır.
Testler: `python manage.py test core.tests_llm_benchmark` (uygulamayla istek eşliği dahil).

## Sorun giderme

| Belirti | Çözüm |
|---|---|
| `ldap_bootstrap`: "LDAP sunucusuna bağlanılamadı" | `docker compose ps` ile `fixlab-ldap` çalışıyor mu? Değilse `docker compose logs ldap --tail 40` 389 portu başka programda mı? `.env` → `LDAP_URL`, `LDAP_BIND_PASSWORD` |
| `connection refused` (5432) | `fixlab-postgres` çalışıyor mu? Bilgisayarda yerel PostgreSQL 5432'yi tutuyorsa docker-compose.yml'deki portu `"5433:5432"` yapıp `.env`'de `DB_PORT=5433` yazın |
| Giriş sayfasında "Kimlik doğrulama sunucusuna ulaşılamıyor" | LDAP kapalı: `docker compose start ldap` |
| LDAP'a ulaşılamayınca acil giriş | `python manage.py createsuperuser` ile yerel hesap açıp `.env`'de `LDAP_LOCAL_FALLBACK=1` yapın (işiniz bitince 0'a alın) |
| LDAP'sız / SQLite ile çalışmak | `.env` → `LDAP_ENABLED=0` ve/veya `DB_ENGINE=sqlite` (hesaplar o zaman Django'nun kendi şifre sistemiyle çalışır) |
| LDAP'ı sıfırlamak | `docker compose down -v` (tüm LDAP+PostgreSQL verisini siler!), sonra 2–4. adımlar |
| `No module named 'django'` | Sanal ortam açık değil ya da yanlış ortam açık: `manage.py`'nin olduğu klasörde `.venv\Scripts\activate` |
| Terminalde "Presidio/NER kurulamadı", ya da deneme komutunda "NER modeli: YOK" | 6. adım bu sanal ortamda kurulmamış; sistem kural tabanlı anonimleştirmeyle çalışıyor |
| Model yüklenirken `UserWarning: ... spaCy version` | Zararsız; Türkçe modeller spaCy 3.4 için yayımlandı, 3.8 ile denendi ve çalışıyor |

## Bilmeniz gerekenler

* **Şifre değişimi / oturumlar:** Şifre değişince kullanıcının diğer açık oturumları düşer (gölge kayıttaki şifre alanı her değişimde yenilenir).
* **Django yönetim sitesi (/django-admin/):** Yeni kullanıcı eklemek uygulamadaki gibi LDAP'a da yazar; ad/e-posta/telefon/rol düzenlemeleri LDAP'a yansıtılır. Oradaki "şifre değiştir" ekranı LDAP şifresini **değiştirmez** — şifre için uygulamadaki akışları kullanın.
* **LDAP'ta doğrudan kullanıcı eklerseniz** (bir LDAP istemcisiyle), kullanıcı ilk girişinde veritabanında otomatik oluşur; rolü bulunduğu kutudan alır.
* **Canlıya alırken:** `docker-compose.yml` ve `.env` içindeki varsayılan şifreleri değiştirin; LDAP bağlantısını `ldaps://` ya da `LDAP_START_TLS=1` ile şifreleyin; `.env` dosyasını paylaşmayın (içinde e-posta uygulama şifreniz var); `DJANGO_DEBUG=0` ve güçlü `DJANGO_SECRET_KEY` kullanın.
* **Tarayıcı bildirimleri:** Zil menüsünden izin verilince sekme açıkken 15 sn'de bir yoklama yapılır (`core/static/core/js/notify.js`); sekme arka plandayken de sürer (tarayıcı yavaşlattığı için ~1 dk gecikebilir). Tarayıcı tamamen kapalıyken bildirim **gelmez** — bunun için Web Push (service worker + HTTPS) gerekir. Okunmamış bildirimler girişte zil rozetinde ve `/bildirimler/` sayfasında görünür.
