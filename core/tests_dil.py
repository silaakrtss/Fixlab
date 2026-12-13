"""Dil desteği (TR / EN) testleri: core/i18n.py, lang/*.json, dil seçici, giriş ve karşılama sayfaları."""
import re
import string
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import translation

from . import i18n

KOK = Path(settings.BASE_DIR)
# {% t "a.b" %}, {% t_html 'a.b' %}, {% t_js "a.b" %}, t("a.b"), t_lazy("a.b")
SABLON_ANAHTARI = re.compile(r"""{%\s*t(?:_html|_js)?\s+["']([\w.]+)["']""")
PYTHON_ANAHTARI = re.compile(r"""\bt(?:_lazy)?\(\s*["']([\w.]+)["']""")


def _yer_tutucular(metin):
    return {ad for _, ad, _, _ in string.Formatter().parse(metin) if ad}


class DilDosyasiTests(SimpleTestCase):
    def test_dillerin_anahtarlari_ayni(self):
        tr, en = i18n.metinler("tr"), i18n.metinler("en")
        self.assertTrue(tr, "lang/tr.json boş ya da okunamadı")
        self.assertEqual(sorted(set(tr) - set(en)), [], "en.json'da eksik anahtarlar")
        self.assertEqual(sorted(set(en) - set(tr)), [], "en.json'da tr.json'da olmayan anahtarlar")

    def test_yer_tutucular_ayni(self):
        tr, en = i18n.metinler("tr"), i18n.metinler("en")
        for anahtar, metin in tr.items():
            with self.subTest(anahtar=anahtar):
                self.assertEqual(_yer_tutucular(metin), _yer_tutucular(en[anahtar]))

    def test_kodda_kullanilan_her_anahtar_dosyada_var(self):
        tr, en = set(i18n.metinler("tr")), set(i18n.metinler("en"))
        kullanilan = {}
        for yol in (KOK / "core" / "templates").rglob("*.html"):
            for anahtar in SABLON_ANAHTARI.findall(yol.read_text(encoding="utf-8")):
                kullanilan.setdefault(anahtar, yol.name)
        for yol in (KOK / "core").rglob("*.py"):
            if "migrations" in yol.parts or yol.name.startswith("tests"):
                continue
            for anahtar in PYTHON_ANAHTARI.findall(yol.read_text(encoding="utf-8")):
                if "." in anahtar:
                    kullanilan.setdefault(anahtar, yol.name)
        self.assertGreater(len(kullanilan), 50)
        eksik_tr = {a: d for a, d in kullanilan.items() if a not in tr}
        eksik_en = {a: d for a, d in kullanilan.items() if a not in en}
        self.assertEqual(eksik_tr, {}, "tr.json'da olmayan anahtarlar (anahtar: dosya)")
        self.assertEqual(eksik_en, {}, "en.json'da olmayan anahtarlar (anahtar: dosya)")


class CeviriFonksiyonuTests(SimpleTestCase):
    def test_varsayilan_turkce(self):
        self.assertEqual(i18n.t("giris.baslik"), "Personel Girişi")

    def test_etkin_dil(self):
        with translation.override("en"):
            self.assertEqual(i18n.t("giris.baslik"), "Staff Login")

    def test_degiskenli_metin(self):
        self.assertEqual(i18n.t("anasayfa.slayt.nokta", n=2), "2. slayt")
        self.assertEqual(i18n.t("anasayfa.slayt.nokta", dil="en", n=2), "Slide 2")

    def test_eksik_ceviri_turkceye_duser(self):
        sozluk = {"tr": {"deneme.metin": "Türkçe"}, "en": {}}
        with mock.patch.object(i18n, "metinler", side_effect=lambda d: sozluk[d]):
            self.assertEqual(i18n.t("deneme.metin", dil="en"), "Türkçe")

    def test_olmayan_anahtar_sayfayi_bozmaz(self):
        self.assertEqual(i18n.t("boyle.bir.anahtar.yok"), "boyle.bir.anahtar.yok")

    def test_gecersiz_dil_kodu(self):
        self.assertIsNone(i18n.gecerli_dil("de"))
        self.assertEqual(i18n.gecerli_dil("EN"), "en")


class DilSeciciTests(TestCase):
    def _ingilizce(self):
        self.client.cookies[i18n.CEREZ] = "en"

    def test_varsayilan_turkce_giris_sayfasi(self):
        r = self.client.get(reverse("core:login"))
        self.assertContains(r, '<html lang="tr">')
        self.assertContains(r, "Personel Girişi")
        self.assertContains(r, 'class="dil-sec"')
        self.assertEqual(r.headers["Content-Language"], "tr")

    def test_ingilizce_personel_girisi(self):
        self._ingilizce()
        r = self.client.get(reverse("core:login"))
        self.assertContains(r, '<html lang="en">')
        self.assertContains(r, "Staff Login")
        self.assertContains(r, "Forgot my password")
        self.assertContains(r, 'placeholder="Email"')
        self.assertNotContains(r, "Personel Girişi")
        self.assertEqual(r.headers["Content-Language"], "en")

    def test_ingilizce_hatali_giris_mesaji(self):
        self._ingilizce()
        r = self.client.post(reverse("core:login"), {"username": "yok@example.com", "password": "yanlis"})
        self.assertContains(r, "Incorrect email or password.")

    def test_ingilizce_musteri_girisi(self):
        self._ingilizce()
        r = self.client.get(reverse("core:customer_login"))
        self.assertContains(r, "Customer Login")
        self.assertContains(r, "Don&#x27;t have an account?")
        self.assertContains(r, 'placeholder="Your email address"')
        self.assertNotContains(r, "Müşteri Girişi")

    def test_ingilizce_karsilama_sayfasi(self):
        self._ingilizce()
        r = self.client.get(reverse("core:landing"))
        self.assertContains(r, "Frequently Asked Questions")
        self.assertContains(r, 'data-label-close="Close menu"')
        self.assertNotContains(r, "Sık Sorulan Sorular")

    def test_dil_degistirme_cerez_ve_geri_donus(self):
        r = self.client.get(reverse("core:dil_degistir", args=["en"]) + "?next=" + reverse("core:login"))
        self.assertRedirects(r, reverse("core:login"), fetch_redirect_response=False)
        self.assertEqual(r.cookies[i18n.CEREZ].value, "en")
        self.assertContains(self.client.get(reverse("core:login")), "Staff Login")
        self.client.get(reverse("core:dil_degistir", args=["tr"]))
        self.assertContains(self.client.get(reverse("core:login")), "Personel Girişi")

    def test_dis_siteye_yonlendirmez(self):
        r = self.client.get(reverse("core:dil_degistir", args=["en"]) + "?next=https://kotu-site.example/")
        self.assertRedirects(r, reverse("core:home"), fetch_redirect_response=False)

    def test_gecersiz_dil_404(self):
        self.assertEqual(self.client.get(reverse("core:dil_degistir", args=["de"])).status_code, 404)

    def test_gecersiz_cerez_turkceye_duser(self):
        self.client.cookies[i18n.CEREZ] = "xx"
        self.assertContains(self.client.get(reverse("core:login")), "Personel Girişi")
