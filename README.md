# FIXLAB — Teknik Servis Yönetim Sistemi · 3. hafta

> Bu branch projenin **3. hafta** sonundaki hâlidir. Her haftanın son hâli ayrı bir branch'te durur:
> `1.hafta` → `2.hafta` → `3.hafta` → `4.hafta` → `5.hafta`.

FIXLAB, elektronik cihaz tamir servisleri için Django ile yazılmış web tabanlı bir yönetim sistemidir. Müşteri cihazını
internetten kaydeder, servis süreci (teslim alma → arıza tespiti → onarım → kargo) tek yerden yürütülür; müşteri her
aşamayı takip kodu ile izler. 3. haftada yapay zekâ desteği, teknisyen paneli, online ödeme ve müşteri onayı akışı eklendi.

## 3. haftada yapılanlar

**Yapay zekâ (Ollama)** — `core/ai.py`
- Müşteri cihaz kaydederken arızayı ön analiz eden ve basit sorunlarda çözüm öneren sohbet asistanı (fotoğraf da inceler).
- Teknisyenin cihaz ekranında teşhis asistanı; yöneticinin yeni kayıt ekranında arıza türü ve teknisyen önerisi.
- **Otomatik teknisyen ataması** (`core/auto_assign.py`): cihaz servise ulaşınca arıza türüne uygun uzmanlıktaki,
  açık işi en az olan teknisyene atanır.
- **KVKK anonimleştirme** (`core/anonymize.py`): yapay zekâya gitmeden önce e-posta, telefon, IBAN, kart ve TC numarası
  ile kullanıcının kayıtlı ad ve iletişim bilgileri bilgisayarda maskelenir.

**Teknisyen paneli** (`/teknisyen/`)
- Cihaz ekranı: durum güncelleme, işlem notu (müşteriye görünür/görünmez), işçilik ve ek ücret kalemleri, stoktan parça kullanma.
- Kargolanacaklar (onarılan cihazı geri kargoya verme), geçmiş işler, stok deposu ve serbest stok talebi, profil, bildirimler.
- Yönetici, teknisyenin ekranlarını onun gözünden görüntüleyebilir («Personel › Görüntüle»).

**Müşteri onayı ve ödeme**
- Teknisyen açıklamalı **onay talebi** gönderir; müşteri uygulamadan ya da e-postadaki bağlantıdan (hesap gerekmeden)
  onaylar/reddeder, karar teknisyene bildirilir.
- **Online ödeme (simülasyon — gerçek tahsilat yok)**: kart bilgisi → e-postayla doğrulama kodu → sonuç → ödeme belgesi.
  Kart numarası ve CVV saklanmaz.
- Müşteriye her durum değişikliğinde bilgilendirme e-postası.

**Yönetici**
- Kargolanacak ürünler sayfası, profil sayfası; müşteri tarafında cihaz sorgulama ve yardım sayfaları yenilendi.
- Testler 317'den 431'e çıktı (`tests_approval.py`, `tests_auto_assign.py`).

## Hızlı başlangıç

Gerekenler: Python 3.10+ ve (PostgreSQL + LDAP ile çalıştırmak için) Docker Desktop.

```
python -m venv .venv
.venv\Scripts\activate                 (Linux/macOS: source .venv/bin/activate)
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Bu hâliyle proje SQLite ve Django'nun kendi şifre sistemiyle çalışır. PostgreSQL + OpenLDAP için proje klasöründe
`.env` dosyası oluşturup `DB_ENGINE=postgres` ve `LDAP_ENABLED=1` yazın, ardından `docker compose up -d` ve
`python manage.py ldap_bootstrap` çalıştırın.

Yapay zekâ özellikleri için bir Ollama sunucusu gerekir: `.env` içine `AI_ENABLED=1`, `OLLAMA_URL=http://localhost:11434`
ve `OLLAMA_MODEL=gemma3:12b` yazın. Kapalıyken uygulama yapay zekâsız çalışır (öneri kutuları görünmez, atama iş yüküne göre yapılır).

- Personel girişi: <http://127.0.0.1:8000/giris/> · Müşteri girişi: <http://127.0.0.1:8000/musteri/giris/>
- Varsayılan admin: `admin` / `FixLab#Admin2025` (ilk `migrate` ile oluşur; `FIXLAB_ADMIN_PASSWORD` ile değiştirilebilir).

Adım adım kurulum, mimari ve sorun giderme: **[CALISTIRMA.md](CALISTIRMA.md)**.

## Testler

```
python manage.py test core
```

431 test. Testler SQLite ve bellek içi sahte LDAP kullanır; Docker ve yapay zekâ sunucusu gerekmez.

## Klasör yapısı

```
config/               Django ayarları ve kök URL'ler
core/                 Uygulamanın tamamı
  models.py           Veri modeli (kullanıcı, cihaz, stok, bildirim, ödeme, onay…)
  ai.py, auto_assign.py, anonymize.py   Yapay zekâ, otomatik atama, anonimleştirme
  cargo.py, payments.py                 Servis/kargo akışı, ödeme simülasyonu
  directory.py, ldap_backend.py, accounts.py   LDAP
  templates/core/, static/core/         Şablonlar, CSS, JS
  tests*.py           Testler
tools/                sqlite_to_postgres.py
docker-compose.yml    PostgreSQL + OpenLDAP
```
