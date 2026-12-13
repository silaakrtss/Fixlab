"""«Bize ulaşın» formu (üye olmadan), hukuki iz kaydı, istenmeyen mesaj koruması ve admin › Mesajlar cevap akışı."""
from datetime import timedelta
from io import StringIO
from unittest import mock

from django.core import mail
from django.core.management import call_command
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import contact, i18n
from .models import ContactMessage, ContactReply, Notification, User
from .utils import get_client_ip, get_client_port


def _user(username, role, **extra):
    extra.setdefault("first_name", username.title())
    return User.objects.create_user(username, f"{username}@example.com", "Pass#12345", role=role,
                                    last_name="Yılmaz", is_temporary_password=False, **extra)


GECERLI = {"name": "Ayşe Kaya", "email": "Ayse@Example.com", "phone": "", "subject": "genel",
           "message": "Hafta sonu açık mısınız? Cihazımı getirmek istiyorum.", "consent": "1", "website": ""}
TARAYICI = {"HTTP_USER_AGENT": "Mozilla/5.0 (Macintosh) Safari/605.1.15", "HTTP_REFERER": "http://testserver/anasayfa/",
            "HTTP_ACCEPT_LANGUAGE": "tr-TR,tr;q=0.9", "REMOTE_ADDR": "203.0.113.7", "REMOTE_PORT": "51234"}


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", CONTACT_HOURLY_LIMIT=5,
                   TRUSTED_PROXY_COUNT=0, CONTACT_CONSENT_VERSION="2026-12-10", SITE_URL="https://fixlab.example")
class IletisimFormuTests(TestCase):
    def setUp(self):
        self.admin = _user("admin1", User.Role.ADMIN)

    def gonder(self, **degisen):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse("core:contact"), {**GECERLI, **degisen}, **TARAYICI)

    def test_ayni_mesaj_iki_kez_gonderilirse_tek_kayit(self):
        self.gonder()
        self.gonder()
        self.assertEqual(ContactMessage.objects.count(), 1)

    def test_uye_olmadan_sayfa_acilir_ve_ingilizce_de_calisir(self):
        r = self.client.get(reverse("core:contact"))
        self.assertContains(r, i18n.t("iletisim.sayfa.form_baslik", dil="tr"))
        self.client.cookies[i18n.CEREZ] = "en"
        self.assertContains(self.client.get(reverse("core:contact")), "Send a message")

    def test_mesaj_hukuki_iziyle_kaydedilir_ve_adminlere_bildirilir(self):
        r = self.gonder()
        self.assertRedirects(r, reverse("core:contact") + "?gonderildi=1")
        m = ContactMessage.objects.get()
        self.assertEqual((m.name, m.email, m.phone, m.status), ("Ayşe Kaya", "ayse@example.com", "", "new"))
        self.assertEqual((m.ip_address, m.ip_port), ("203.0.113.7", 51234))
        self.assertIn("Safari", m.user_agent)
        self.assertEqual(m.referer, "http://testserver/anasayfa/")
        self.assertEqual(m.accept_language, "tr-TR,tr;q=0.9")
        self.assertEqual(m.consent_version, "2026-12-10")
        self.assertIsNotNone(m.consent_at)
        self.assertEqual(m.language, "tr")
        self.assertIsNone(m.customer)
        bildirim = Notification.objects.get(recipient=self.admin)
        self.assertIn("Ayşe Kaya", bildirim.title)
        self.assertEqual(bildirim.url, reverse("core:admin_message_detail", args=[m.pk]))
        self.assertContains(self.client.get(r.url), i18n.t("iletisim.sayfa.gonderildi_baslik", dil="tr"))

    def test_eposta_zorunlu_telefon_istege_bagli(self):
        r = self.gonder(email="")
        self.assertEqual(r.status_code, 200)
        self.assertFalse(ContactMessage.objects.exists())
        self.gonder(email="gecersiz-adres")
        self.assertFalse(ContactMessage.objects.exists())
        self.gonder(phone="0533 305 54 24")
        self.assertEqual(ContactMessage.objects.get().phone, "(533) 305 54 24")

    def test_telefon_bicime_zorlanir(self):
        # Sayfada diğer formlardaki maske: yazarken «(5XX) XXX XX XX» biçimine çevirir
        self.assertContains(self.client.get(reverse("core:contact")), "core/js/phone.js")
        r = self.gonder(phone="12345")  # eksik/geçersiz numara sunucuda da reddedilir
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.context["form"].errors.get("phone"))
        self.assertFalse(ContactMessage.objects.exists())

    def test_aydinlatma_onayi_ve_ad_zorunlu(self):
        r = self.gonder(consent="")
        self.assertContains(r, i18n.t("iletisim.form.onay_zorunlu", dil="tr"))
        self.gonder(name="A1")
        self.assertFalse(ContactMessage.objects.exists())

    def test_bal_kupunu_dolduran_bot_kaydedilmez(self):
        r = self.gonder(website="http://spam.example")
        self.assertRedirects(r, reverse("core:contact") + "?gonderildi=1")
        self.assertFalse(ContactMessage.objects.exists())
        self.assertFalse(Notification.objects.exists())

    def test_saatlik_sinir_ip_ve_eposta_icin(self):
        for i in range(5):
            self.gonder(email=f"kisi{i}@example.com")
        r = self.gonder(email="baska@example.com")  # aynı IP'den 6. mesaj
        self.assertContains(r, i18n.t("iletisim.form.cok_fazla", dil="tr"))
        self.assertEqual(ContactMessage.objects.count(), 5)
        # Bir saatten eski mesajlar sayılmaz
        ContactMessage.objects.update(created_at=timezone.now() - timedelta(hours=2))
        self.gonder(email="baska@example.com")
        self.assertEqual(ContactMessage.objects.count(), 6)

    def test_giris_yapmis_musteri_ve_eposta_eslesmesi(self):
        musteri = _user("can", User.Role.CUSTOMER)
        self.client.force_login(musteri)
        self.assertContains(self.client.get(reverse("core:contact")), 'value="can@example.com"')
        self.gonder(email="can@example.com")
        m = ContactMessage.objects.get()
        self.assertEqual((m.customer, m.sent_logged_in), (musteri, True))
        self.client.logout()
        self.gonder(email="CAN@example.com",  # giriş yok ama e-posta kayıtlı müşteriyle eşleşiyor
                    message="Bir sorum daha var: kargo ücreti ne kadar?")
        m = ContactMessage.objects.latest("id")
        self.assertEqual((m.customer, m.sent_logged_in), (musteri, False))


class IstemciIpTests(TestCase):
    def test_vekil_yokken_x_forwarded_for_yok_sayilir(self):
        istek = RequestFactory().get("/", REMOTE_ADDR="198.51.100.2", REMOTE_PORT="4000",
                                     HTTP_X_FORWARDED_FOR="1.2.3.4")
        with self.settings(TRUSTED_PROXY_COUNT=0):
            self.assertEqual(get_client_ip(istek), "198.51.100.2")
            self.assertEqual(get_client_port(istek), 4000)

    def test_vekil_arkasinda_sagdan_guvenilir_adres(self):
        # İstemci «1.1.1.1» yazarak sahteleme dener; vekilimiz gerçek adresi (203.0.113.9) sona ekler
        istek = RequestFactory().get("/", REMOTE_ADDR="10.0.0.1", REMOTE_PORT="4000",
                                     HTTP_X_FORWARDED_FOR="1.1.1.1, 203.0.113.9")
        with self.settings(TRUSTED_PROXY_COUNT=1):
            self.assertEqual(get_client_ip(istek), "203.0.113.9")
            self.assertIsNone(get_client_port(istek))  # vekil arkasında port istemcinin değil

    def test_gecersiz_ip_kaydedilmez(self):
        with self.settings(TRUSTED_PROXY_COUNT=0):
            self.assertIsNone(get_client_ip(RequestFactory().get("/", REMOTE_ADDR="bozuk")))


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend", SITE_URL="https://fixlab.example",
                   COMPANY_NAME="FIXLAB Teknik Servis", SUPPORT_PHONE="0533 305 54 24", SUPPORT_EMAIL="destek@fixlab.example")
class AdminMesajlarTests(TestCase):
    def setUp(self):
        self.admin = _user("admin1", User.Role.ADMIN, first_name="Elif")
        self.mesaj = ContactMessage.objects.create(name="Ayşe Kaya", email="ayse@example.com", subject="cihaz",
                                                   message="Laptopum ne zaman hazır olur?\nTakip kodum yok.",
                                                   ip_address="203.0.113.7")

    def detay(self):
        return reverse("core:admin_message_detail", args=[self.mesaj.pk])

    def test_yalnizca_admin_gorebilir(self):
        self.assertEqual(self.client.get(reverse("core:admin_messages")).status_code, 302)
        self.client.force_login(_user("tek", User.Role.TECHNICIAN))
        self.assertEqual(self.client.get(reverse("core:admin_messages")).status_code, 403)
        self.assertEqual(self.client.get(self.detay()).status_code, 403)

    def test_liste_menu_rozeti_ve_durum_filtresi(self):
        self.client.force_login(self.admin)
        r = self.client.get(reverse("core:admin_messages"))
        self.assertContains(r, "Ayşe Kaya")
        self.assertContains(r, reverse("core:admin_messages"))
        self.assertEqual(r.context["nav_new_messages"], 1)
        self.assertNotContains(self.client.get(reverse("core:admin_messages") + "?durum=answered"), "Ayşe Kaya")

    def test_musteri_degilse_cihaz_bilgisi_vermeyen_sablon_onerilir_ve_alanlar_dolu(self):
        self.client.force_login(self.admin)
        r = self.client.get(self.detay())
        self.assertEqual(r.context["suggested"], "cihaz_musteri_degil")
        self.assertContains(r, i18n.t("iletisim.admin.uyari_musteri_degil", dil="tr"))
        metin = r.context["text"]
        self.assertTrue(metin.startswith("Merhaba Ayşe Kaya,"))
        self.assertIn("yalnızca cihazın kayıtlı sahibiyle", metin)
        self.assertIn("https://fixlab.example" + reverse("core:customer_device_lookup"), metin)
        self.assertIn("Elif Yılmaz\nFIXLAB Teknik Servis\n0533 305 54 24", metin)
        self.assertNotRegex(metin, r"\{\w+\}")  # doldurulmamış yer tutucu kalmadı
        self.mesaj.refresh_from_db()
        self.assertIsNotNone(self.mesaj.read_at)

    def test_kayitli_musteriye_farkli_sablon_ve_alan_disi_hazir_mesaj(self):
        self.mesaj.customer = _user("ayse", User.Role.CUSTOMER)
        self.mesaj.save()
        self.client.force_login(self.admin)
        r = self.client.get(self.detay())
        self.assertEqual(r.context["suggested"], "cihaz_musteri")
        sablonlar = {h["anahtar"]: h["metin"] for h in r.context["templates"]}
        self.assertIn("kapsamı dışında", sablonlar["alan_disi"])
        self.assertEqual(sablonlar["bos"], "Merhaba Ayşe Kaya,\n\nSaygılarımızla,\nElif Yılmaz\nFIXLAB Teknik Servis\n"
                                           "0533 305 54 24")

    def test_ingilizce_yazana_sablonlar_ingilizce_admin_paneli_turkce(self):
        self.mesaj.language = "en"
        self.mesaj.save()
        self.client.force_login(self.admin)
        r = self.client.get(self.detay())
        self.assertTrue(r.context["text"].startswith("Hello Ayşe Kaya,"))
        self.assertContains(r, i18n.t("iletisim.admin.cevapla", dil="tr"))

    def test_cevap_e_postayla_gider_ve_kaydedilir(self):
        self.client.force_login(self.admin)
        r = self.client.post(self.detay(), {"islem": "gonder", "sablon": "genel",
                                            "metin": "Merhaba {ad},\n\nCihazınız yarın hazır olacak."},
                             REMOTE_ADDR="198.51.100.5")
        self.assertRedirects(r, self.detay())
        self.assertEqual(len(mail.outbox), 1)
        e = mail.outbox[0]
        self.assertEqual(e.to, ["ayse@example.com"])
        # diğer FIXLAB e-postaları gibi: metin + HTML şablon (core/email/contact_reply.*)
        html = e.alternatives[0][0]
        self.assertIn("Cihazınız yarın hazır olacak.", html)
        self.assertIn(i18n.t("iletisim.eposta.alt_bilgi", dil="tr"), html)
        self.assertIn(i18n.t("iletisim.eposta.alt_bilgi", dil="tr"), e.body)
        self.assertIn("Merhaba Ayşe Kaya,", e.body)  # elle yazılan {ad} de dolduruldu
        self.assertIn("> Laptopum ne zaman hazır olur?\n> Takip kodum yok.", e.body)  # özgün mesaj alıntılandı
        cevap = ContactReply.objects.get()
        self.assertEqual((cevap.admin, cevap.sent_to, cevap.template_key, cevap.ip_address),
                         (self.admin, "ayse@example.com", "genel", "198.51.100.5"))
        self.assertIn("yarın hazır", cevap.body)
        self.mesaj.refresh_from_db()
        self.assertEqual(self.mesaj.status, "answered")

    def test_eposta_gonderilemezse_hicbir_sey_kaydedilmez_metin_kaybolmaz(self):
        self.client.force_login(self.admin)
        with mock.patch("core.utils.send_mail", side_effect=OSError("SMTP kapalı")):
            r = self.client.post(self.detay(), {"islem": "gonder", "sablon": "genel", "metin": "Uzun bir cevap metni."})
        self.assertContains(r, i18n.t("iletisim.admin.gonderilemedi", dil="tr"))
        self.assertContains(r, "Uzun bir cevap metni.")
        self.assertFalse(ContactReply.objects.exists())
        self.mesaj.refresh_from_db()
        self.assertEqual(self.mesaj.status, "new")

    def test_cevapsiz_kapatma_ve_yeniden_acma(self):
        self.client.force_login(self.admin)
        self.client.post(self.detay(), {"islem": "kapat"})
        self.mesaj.refresh_from_db()
        self.assertEqual(self.mesaj.status, "closed")
        self.client.post(self.detay(), {"islem": "yeniden_ac"})
        self.mesaj.refresh_from_db()
        self.assertEqual(self.mesaj.status, "new")

    def test_cift_tiklamada_tek_e_posta_gider(self):
        self.client.force_login(self.admin)
        veri = {"islem": "gonder", "sablon": "genel", "metin": "Merhaba, cihazınız yarın hazır olacak."}
        self.client.post(self.detay(), veri)
        self.client.post(self.detay(), veri)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(ContactReply.objects.count(), 1)
        # farklı bir metin (ek bilgi) yine gönderilebilir
        self.client.post(self.detay(), {**veri, "metin": "Ek bilgi: kargo kodu yarın gelecek."})
        self.assertEqual(len(mail.outbox), 2)

    def test_tuhaf_suslu_parantez_ve_bilinmeyen_sablon_sayfayi_cokertmez(self):
        self.client.force_login(self.admin)
        r = self.client.post(self.detay(), {"islem": "gonder", "sablon": "genel",
                                            "metin": "Merhaba {ad.x} {0} {ad!z} {ad}, cevabımız budur."})
        self.assertRedirects(r, self.detay())
        self.assertIn("{ad.x}", mail.outbox[0].body)
        r = self.client.post(self.detay(), {"islem": "gonder", "sablon": "olmayan", "metin": ""})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context["selected"], "cihaz_musteri_degil")

    def test_e_postadaki_baglantilar_tiklanabilir(self):
        self.client.force_login(self.admin)
        self.client.post(self.detay(), {"islem": "gonder", "sablon": "genel",
                                        "metin": "Üye olmak için: {uyelik_linki} adresine gidin."})
        html = mail.outbox[0].alternatives[0][0]
        self.assertIn('<a href="https://fixlab.example/', html)


class IletisimDilVeTemizlikTests(TestCase):
    def test_kodda_birlestirilen_dil_anahtarlari_iki_dilde_var(self):
        anahtarlar = ["iletisim.sablon.selamlama", "iletisim.sablon.imza"]
        anahtarlar += [f"iletisim.sablon.{s}.{alt}" for s in contact.SABLONLAR for alt in ("ad", "metin")]
        anahtarlar += [f"iletisim.yer_tutucu.{y}" for y in contact.YER_TUTUCULAR]
        anahtarlar += [f"iletisim.konu.{k}" for k in ContactMessage.Subject.values]
        anahtarlar += [f"iletisim.durum.{d}" for d in ContactMessage.Status.values]
        for dil in ("tr", "en"):
            metinler = i18n.metinler(dil)
            self.assertEqual([a for a in anahtarlar if a not in metinler], [], dil)
            for s in contact.SABLONLAR:  # şablonlarda bilinmeyen yer tutucu olmasın
                yer = {ad for _, ad, _, _ in __import__("string").Formatter().parse(metinler[f"iletisim.sablon.{s}.metin"])
                       if ad}
                self.assertLessEqual(yer, set(contact.YER_TUTUCULAR), (dil, s))

    def test_saklama_suresi_dolan_mesajlar_silinir(self):
        eski = ContactMessage.objects.create(name="Eski", email="e@example.com", message="x" * 20,
                                             created_at=timezone.now() - timedelta(days=800))
        ContactReply.objects.create(message=eski, subject="s", body="b", sent_to="e@example.com")
        ContactMessage.objects.create(name="Yeni", email="y@example.com", message="y" * 20)
        cikti = StringIO()
        call_command("iletisim_temizle", "--deneme", stdout=cikti)
        self.assertEqual(ContactMessage.objects.count(), 2)
        call_command("iletisim_temizle", stdout=StringIO())
        self.assertEqual(list(ContactMessage.objects.values_list("name", flat=True)), ["Yeni"])
        self.assertFalse(ContactReply.objects.exists())

    def test_mesajlar_sayfasi_acilinca_gunde_bir_kez_otomatik_temizlenir(self):
        from django.core.cache import cache
        cache.clear()
        self.client.force_login(_user("admin9", User.Role.ADMIN))
        ContactMessage.objects.create(name="Eski", email="e@example.com", message="x" * 20,
                                      created_at=timezone.now() - timedelta(days=800))
        self.client.get(reverse("core:admin_messages"))
        self.assertFalse(ContactMessage.objects.filter(name="Eski").exists())
        # aynı gün ikinci açılışta tekrar çalışmaz (her sayfa açılışında veritabanı taranmaz)
        ContactMessage.objects.create(name="Eski2", email="e2@example.com", message="x" * 20,
                                      created_at=timezone.now() - timedelta(days=800))
        self.client.get(reverse("core:admin_messages"))
        self.assertTrue(ContactMessage.objects.filter(name="Eski2").exists())
        cache.clear()


class CevaplananlarListesiTests(TestCase):
    def setUp(self):
        self.client.force_login(_user("admin8", User.Role.ADMIN))
        simdi = timezone.now()
        # 25 cevaplanmış mesaj; i. mesaja i dakika önce cevap verilmiş (0 = en son cevaplanan)
        for i in range(25):
            m = ContactMessage.objects.create(name=f"Kisi {i:02d}", email=f"k{i}@example.com", message="m" * 20,
                                              status="answered", created_at=simdi - timedelta(days=30 - i))
            ContactReply.objects.create(message=m, subject="s", body="b", sent_to=m.email,
                                        sent_at=simdi - timedelta(minutes=i))

    def test_yalnizca_son_cevaplanan_20_mesaj_listelenir(self):
        r = self.client.get(reverse("core:admin_messages"), {"durum": "answered"})
        adlar = [m.name for m in r.context["page_obj"]]
        self.assertEqual(adlar, [f"Kisi {i:02d}" for i in range(20)])  # son cevaba göre, en yeni üstte
        self.assertContains(r, i18n.t("iletisim.admin.son_cevaplananlar", dil="tr", n=20))
        self.assertEqual(ContactMessage.objects.count(), 25)  # eskiler silinmedi (hukuki iz)

    def test_aramada_eski_cevaplananlar_da_bulunur(self):
        r = self.client.get(reverse("core:admin_messages"), {"durum": "answered", "q": "Kisi 24"})
        self.assertEqual([m.name for m in r.context["page_obj"]], ["Kisi 24"])
        self.assertNotContains(r, i18n.t("iletisim.admin.son_cevaplananlar", dil="tr", n=20))
