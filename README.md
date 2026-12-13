# FIXLAB — Teknik Servis Yönetim Sistemi · 4. hafta

> Bu branch projenin **4. hafta** sonundaki hâlidir. Her haftanın son hâli ayrı bir branch'te durur:
> `1.hafta` → `2.hafta` → `3.hafta` → `4.hafta` → `5.hafta`.

FIXLAB, elektronik cihaz tamir servisleri için Django ile yazılmış web tabanlı bir yönetim sistemidir. Müşteri cihazını
internetten kaydeder, servis süreci (teslim alma → arıza tespiti → onarım → kargo) tek yerden yürütülür; müşteri her
aşamayı takip kodu ile izler. 4. haftada arayüz Türkçe/İngilizce iki dilli oldu, anonimleştirme Türkçe NER modeliyle güçlendirildi ve yapay zekâ modelleri karşılaştırıldı.

## 4. haftada yapılanlar

**Çok dillilik (TR / EN)** — `core/i18n.py`, `lang/tr.json`, `lang/en.json`
- Tüm arayüz metinleri koddan çıkarılıp dil dosyalarına taşındı (dil başına ~2.400 satır).
- Üst şeritteki **TR / EN** düğmesiyle dil değişir; seçim çerezde hatırlanır, adresler değişmez.
- Şablon etiketleri `{% t %}`, `{% t_html %}`, `{% t_js %}`; `core.tests_dil` iki dosyada eksik anahtarı yakalar.

**Anonimleştirme: Türkçe NER** — `core/anonymize_ai.py`
- Kural tabanlı maskelemeye ek olarak spaCy Türkçe modeliyle (`tr_core_news_trf` / `tr_core_news_md`) metinde geçen (kayıtta olmayan) kişi adı
  ve adresler de yapay zekâya gitmeden çıkarılır. Model kurulu değilse kural tabanlı çözüm kullanılır.
- Ek paketler `requirements-ai.txt` içinde (isteğe bağlı).

**LLM karşılaştırması** — `python manage.py llm_benchmark`, sonuçlar `llm_karsilastirma/`
- Yerel ve bulut modelleri uygulamanın gerçek görevleriyle puanlar: 30 Türkçe arıza vakası × 3 tekrar, gerçek arıza
  fotoğrafları, müşteri ve teknisyen asistanı soruları, tutarlılık ve hız; kör insan değerlendirmesi.
- Rapor: [`llm_karsilastirma/sonuc_20261204_1820.md`](llm_karsilastirma/sonuc_20261204_1820.md).

- Testler 431'den 474'e çıktı (`tests_dil.py`, `tests_anonymize.py`, `tests_llm_benchmark.py`).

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

NER modelini kurmak için (isteğe bağlı): `pip install -r requirements-ai.txt` (ayrıntı CALISTIRMA.md'de).

- Personel girişi: <http://127.0.0.1:8000/giris/> · Müşteri girişi: <http://127.0.0.1:8000/musteri/giris/>
- Varsayılan admin: `admin` / `FixLab#Admin2025` (ilk `migrate` ile oluşur; `FIXLAB_ADMIN_PASSWORD` ile değiştirilebilir).

Adım adım kurulum, mimari ve sorun giderme: **[CALISTIRMA.md](CALISTIRMA.md)**.

## Testler

```
python manage.py test core
```

474 test. Testler SQLite ve bellek içi sahte LDAP kullanır; Docker ve yapay zekâ sunucusu gerekmez. NER testleri yalnızca model kuruluysa çalışır (kurulu değilse «skipped» görünür).

## Klasör yapısı

```
config/               Django ayarları ve kök URL'ler
core/                 Uygulamanın tamamı
  i18n.py, templatetags/dil.py   Çok dillilik
  anonymize.py, anonymize_ai.py  KVKK anonimleştirme (kural + NER)
  ai.py, auto_assign.py          Yapay zekâ ve otomatik atama
  management/commands/llm_benchmark.py   LLM karşılaştırması
  templates/core/, static/core/  Şablonlar, CSS, JS
  tests*.py           Testler
lang/                 Arayüz metinleri (tr.json, en.json)
llm_karsilastirma/    Karşılaştırma fotoğrafları ve sonuç raporları
tools/                sqlite_to_postgres.py
docker-compose.yml    PostgreSQL + OpenLDAP
requirements-ai.txt   NER için isteğe bağlı paketler
```
