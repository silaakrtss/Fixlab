# FIXLAB — Teknik Servis Yönetim Sistemi · 2. hafta

> Bu branch projenin **2. hafta** sonundaki hâlidir. Her haftanın son hâli ayrı bir branch'te durur:
> `1.hafta` → `2.hafta` → `3.hafta` → `4.hafta` → `5.hafta`.

Django tabanlı teknik servis yönetim sistemi. 2. haftada kimlik bilgileri LDAP'a, uygulama verisi PostgreSQL'e taşındı;
müşteri portalı, cihaz kayıt ve kargo akışı, stok deposu, bildirimler ve personel yönetimi eklendi.

## 2. haftada yapılanlar

**Altyapı**
- Kullanıcı bilgileri ve şifreler **OpenLDAP**'ta, uygulama verisi **PostgreSQL**'de (`docker-compose.yml` ile tek komutla açılır).
  Kod: `core/directory.py`, `core/ldap_backend.py`, `core/accounts.py`; komutlar `ldap_bootstrap`, `ldap_check`.
- Eski SQLite verisini PostgreSQL'e taşıma aracı: `tools/sqlite_to_postgres.py`.

**Müşteri portalı** (`/musteri/`)
- Karşılama sayfası, üye olma (e-posta doğrulama kodlu), giriş, profil, yardım, gizlilik ve şartlar sayfaları.
- Cihaz kaydı (fotoğraf/video yükleme), `TS-YYYY-NNNN` takip kodu ve kayıt e-postası, kayıtlarım, cihaz sorgulama (zaman çizelgesi).
- Kargo akışı: kargo kodu oluşturma, «teslim sağlanmadı» bildirimi, iptal, «ürünü teslim aldım» (e-postadaki imzalı bağlantıyla da).

**Yönetici paneli** (`/panel/`)
- Cihazlar: Tüm cihazlar (arama, süzgeç, sayfalama), Yeni kayıtlar, servise getirilen cihazı müşteri adına kaydetme,
  «Detay ve ata» (teknisyenler iş yüküne göre sıralı, izindeki teknisyen seçilemez).
- Stok Depo: parça ekleme/düzenleme/silme (kullanılmış parça arşivlenir), stok girişi, hareket kaydı.
- Personel Yönetimi: izin takvimi, izin ver/düzenle/iptal, silme (geçmişi olan hesap pasife alınır).
- Bildirimlerim: parça ve izin taleplerini panelden onaylama/reddetme, bildirim tercihleri.

**Herkes**
- Zil bildirimleri ve tarayıcı bildirimi (sekme açıkken 15 sn'de bir yoklanır), açık/koyu tema.
- Şifre sıfırlama (müşteri ve personel): e-posta → doğrulama kodu → yeni şifre.
- Teknisyen cihaz ekranı ve işlem kaydı; ad/soyad alanlarında yalnızca harf, telefon biçim kontrolü.
- Testler 18'den 317'ye çıktı (`core/tests_directory.py`: sahte LDAP ile dizin testleri).

## Mimari: PostgreSQL + LDAP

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
Proje klasöründe `.env` adlı bir dosya oluşturup şu iki satırı yazın (diğer bağlantı ayarlarının varsayılanları
`docker-compose.yml` ile uyumludur):
```
DB_ENGINE=postgres
LDAP_ENABLED=1
```
`.env` olmadan proje SQLite ve Django'nun kendi şifre sistemiyle çalışır (Docker gerekmez).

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

## LDAP'ı gözle görmek

* Uygulamadan: `python manage.py ldap_check` (bağlantı + dizindeki kullanıcı sayıları)
* Komut satırından: `docker compose exec ldap ldapsearch -x -H ldap://localhost:1389 -D "cn=admin,dc=fixlab,dc=local" -w fixlab_ldap_admin -b "dc=fixlab,dc=local" "(objectClass=inetOrgPerson)" uid mail`

## Testler
```
python manage.py test core
```
Testler hız için SQLite ve sahte (bellek içi) LDAP kullanır; PostgreSQL/LDAP sunucusu gerektirmez.

## Sorun giderme

| Belirti | Çözüm |
|---|---|
| `ldap_bootstrap`: "LDAP sunucusuna bağlanılamadı" | `docker compose ps` ile `fixlab-ldap` çalışıyor mu? Değilse `docker compose logs ldap --tail 40` 389 portu başka programda mı? `.env` → `LDAP_URL`, `LDAP_BIND_PASSWORD` |
| `connection refused` (5432) | `fixlab-postgres` çalışıyor mu? Bilgisayarda yerel PostgreSQL 5432'yi tutuyorsa docker-compose.yml'deki portu `"5433:5432"` yapıp `.env`'de `DB_PORT=5433` yazın |
| Giriş sayfasında "Kimlik doğrulama sunucusuna ulaşılamıyor" | LDAP kapalı: `docker compose start ldap` |
| LDAP'a ulaşılamayınca acil giriş | `python manage.py createsuperuser` ile yerel hesap açıp `.env`'de `LDAP_LOCAL_FALLBACK=1` yapın (işiniz bitince 0'a alın) |
| LDAP'sız / SQLite ile çalışmak | `.env` → `LDAP_ENABLED=0` ve/veya `DB_ENGINE=sqlite` (hesaplar o zaman Django'nun kendi şifre sistemiyle çalışır) |
| LDAP'ı sıfırlamak | `docker compose down -v` (tüm LDAP+PostgreSQL verisini siler!), sonra 2–4. adımlar |

## Bilmeniz gerekenler

* **Şifre değişimi / oturumlar:** Şifre değişince kullanıcının diğer açık oturumları düşer (gölge kayıttaki şifre alanı her değişimde yenilenir).
* **Django yönetim sitesi (/django-admin/):** Yeni kullanıcı eklemek uygulamadaki gibi LDAP'a da yazar; ad/e-posta/telefon/rol düzenlemeleri LDAP'a yansıtılır. Oradaki "şifre değiştir" ekranı LDAP şifresini **değiştirmez** — şifre için uygulamadaki akışları kullanın.
* **LDAP'ta doğrudan kullanıcı eklerseniz** (bir LDAP istemcisiyle), kullanıcı ilk girişinde veritabanında otomatik oluşur; rolü bulunduğu kutudan alır.
* **Canlıya alırken:** `docker-compose.yml` ve `.env` içindeki varsayılan şifreleri değiştirin; LDAP bağlantısını `ldaps://` ya da `LDAP_START_TLS=1` ile şifreleyin; `.env` dosyasını paylaşmayın (içinde e-posta uygulama şifreniz var); `DJANGO_DEBUG=0` ve güçlü `DJANGO_SECRET_KEY` kullanın.
