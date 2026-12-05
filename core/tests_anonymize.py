"""Anonimleştirme testleri.

- KuralTabanliTests: core/anonymize.py (regex, isim listesi, yer listesi). Her zaman çalışır.
- AiYedekTests: NER kapalıyken core/anonymize_ai.py'nin kural tabanlı çözüme düştüğünü ve sitenin
  (core/ai.py) yeni fonksiyonu kullandığını doğrular. Her zaman çalışır.
- NerTests: Presidio + spaCy Türkçe NER modeliyle uçtan uca testler. Paketler/model kurulu değilse
  atlanır (requirements-ai.txt). Model bir kez yüklenir (~15 sn).
"""
import importlib.util
import re
from unittest import skipUnless

from django.test import SimpleTestCase, override_settings

from . import ai, anonymize_ai
from .anonymize import anonimlestir


def _ner_kurulu():
    try:
        return (importlib.util.find_spec("presidio_analyzer") is not None
                and importlib.util.find_spec("tr_core_news_trf") is not None)
    except (ImportError, ValueError):
        return False


def _motoru_sifirla():
    anonymize_ai._motor = None
    anonymize_ai._denendi = False


class KuralTabanliTests(SimpleTestCase):
    def test_bos_metin(self):
        self.assertEqual(anonimlestir(""), "")
        self.assertEqual(anonimlestir(None), "")

    def test_regex_desenleri(self):
        metin = ("Tel 0532 123 45 67, mail ali.veli@ornek.com, TC 10000000146, "
                 "IBAN TR33 0006 1005 1978 6457 8413 26")
        sonuc = anonimlestir(metin)
        for etiket in ("[TELEFON]", "[E-POSTA]", "[TC-NO]", "[IBAN]"):
            self.assertIn(etiket, sonuc)
        for parca in ("0532", "ali.veli", "10000000146", "TR33"):
            self.assertNotIn(parca, sonuc)

    def test_bilinen_degerler_silinir(self):
        sonuc = anonimlestir("Ben Zeynep Arıkan, adresim Gül Sok. No:7",
                             ["Zeynep Arıkan", "Gül Sok. No:7"])
        self.assertEqual(sonuc, "Ben [KİŞİSEL], adresim [KİŞİSEL]")

    def test_isim_listesi_ve_unvan(self):
        self.assertEqual(anonimlestir("Mehmet Bey aradı"), "[KİŞİSEL] Bey aradı")

    def test_belirsiz_isim_normal_kelimeyse_kalir(self):
        self.assertEqual(anonimlestir("deniz suyu değdi"), "deniz suyu değdi")

    def test_deyimdeki_ad_maskelenmez(self):
        self.assertEqual(anonimlestir("kasadan art arda bip sesi geliyor"), "kasadan art arda bip sesi geliyor")
        self.assertEqual(anonimlestir("Arda Yılmaz aradı, art arda iki kez"), "[KİŞİSEL] aradı, art arda iki kez")

    def test_yer_adlari_ekleriyle(self):
        ornekler = {
            "arkadaşım antalyadan gönderdi": "arkadaşım [ADRES]dan gönderdi",
            "Çankaya'da oturuyorum": "[ADRES]'da oturuyorum",
            "ofisimiz maslakta": "ofisimiz [ADRES]ta",
            "maslağa yakınız": "[ADRES]a yakınız",            # ünsüz yumuşaması
            "ben trabzondayım": "ben [ADRES]dayım",
            "ümraniyedeki adrese": "[ADRES]deki adrese",
            "İzmir'de yaşıyor": "[ADRES]'de yaşıyor",          # Türkçe büyük İ
        }
        for girdi, beklenen in ornekler.items():
            with self.subTest(girdi=girdi):
                self.assertEqual(anonimlestir(girdi), beklenen)

    def test_belirsiz_yer_yalnizca_buyuk_harfle(self):
        self.assertEqual(anonimlestir("tokat yemiş gibi kırıldı"), "tokat yemiş gibi kırıldı")
        self.assertEqual(anonimlestir("bebek odasında şarj ettim"), "bebek odasında şarj ettim")
        self.assertEqual(anonimlestir("Ordu'da oturuyoruz"), "[ADRES]'da oturuyoruz")

    def test_yer_adi_baska_kelimenin_parcasiysa_kalir(self):
        self.assertEqual(anonimlestir("samsung telefonum samsunda düştü"),
                         "samsung telefonum [ADRES]da düştü")
        self.assertEqual(anonimlestir("konyak döküldü klavyeye"), "konyak döküldü klavyeye")


@override_settings(ANONIM_NER_MODELI="kapali")
class AiYedekTests(SimpleTestCase):
    def setUp(self):
        _motoru_sifirla()
        self.addCleanup(_motoru_sifirla)

    def test_site_yeni_fonksiyonu_kullanir(self):
        self.assertIs(ai.anonimlestir, anonymize_ai.anonimlestir_ai)

    def test_ner_kapaliyken_kural_tabanli_sonuc(self):
        metin = "Mehmet Bey antalyadan aradı: 0532 123 45 67"
        self.assertFalse(anonymize_ai.ner_kullanilabilir())
        self.assertEqual(anonymize_ai.anonimlestir_ai(metin), anonimlestir(metin))
        self.assertEqual(anonymize_ai.anonimlestir_ai(""), "")


# --- Değerlendirme cümleleri: tamamı küçük harf ve kesme işaretsiz (en zor yazım) ---
ISIMLI = [
    ("annem nesrin doğru bağcılarda oturuyor cihazı o getirecek", {"nesrin", "doğru", "bağcılarda"}),
    ("telefonu kardeşim batuhandan aldım izmirde yaşıyor", {"batuhandan", "izmirde"}),
    ("kuzenim gökay ekranı değiştirdi ama dokunmatik çalışmıyor", {"gökay"}),
    ("cihazı eşim tülin teslim edecek ümraniyedeki adrese kargo yapın", {"tülin", "ümraniyedeki"}),
    ("merhaba ben kübra laptopum açılmıyor", {"kübra"}),
    ("esenyurtta oturuyorum kurye ne zaman gelir", {"esenyurtta"}),
    ("abim serkan yıldırım geçen hafta getirmişti durum ne", {"serkan", "yıldırım"}),
    ("ofisimiz maslakta şirket bilgisayarı fan sesi yapıyor", {"maslakta"}),
    ("babam hüsnü bey telefonu düşürdü ekran kırık", {"hüsnü"}),
    ("arkadaşım melisa antalyadan gönderdi", {"melisa", "antalyadan"}),
    ("cihazı nevzat amca getirecek ben trabzondayım", {"nevzat", "trabzondayım"}),
    ("kızım defne tableti suya düşürdü", {"defne"}),
]
SIRADAN = [
    "laptop fanı çok ses yapıyor ve ısınıyor deniz kenarında kullandım",
    "bilgisayar mavi ekran veriyor windows güncellemesinden sonra başladı",
    "telefon suya düştü kurutup açtım ama kamera çalışmıyor",
    "şarj soketi gevşek kablo takınca bazen şarj oluyor",
    "ekran kartı ısınıyor oyun açınca bilgisayar kapanıyor",
    "iphone 12 pil sağlığı yüzde 70 değişim ne kadar",
    "samsung telefonumun ekranında yeşil çizgi var",
    "klavyeye çay döküldü bazı tuşlar basmıyor",
    "umut ediyorum ki veriler kurtarılır harddisk tık tık ses çıkarıyor",
    "bahar temizliğinde düşürdüm kasada çatlak var",
    "can sıkıcı bir sorun wifi sürekli kopuyor",
    "gül kurusu renkli kılıfı çıkarınca arka cam kırık çıktı",
    "yağmur altında kaldı hoparlörden cızırtı geliyor",
    "doğru düzgün açılmıyor logoda takılı kalıyor",
    "güneş altında bıraktım batarya şişti",
    "macbook air m1 ekran menteşesi kırıldı",
    "playstation 5 kol bağlanmıyor bluetooth sorunu olabilir",
    "yazıcı kağıt sıkıştırıyor hp marka",
]


def _sizanlar(maskeli, beklenen):
    kelimeler = set(re.findall(r"\w+", maskeli.lower()))
    return {b for b in beklenen if b in kelimeler}


@skipUnless(_ner_kurulu(), "Presidio / tr_core_news_trf kurulu değil (requirements-ai.txt)")
@override_settings(ANONIM_NER_MODELI="tr_core_news_trf")
class NerTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _motoru_sifirla()
        cls.addClassCleanup(_motoru_sifirla)
        if not anonymize_ai.ner_kullanilabilir():
            raise AssertionError("NER modeli kurulu görünüyor ama yüklenemedi")

    def test_listede_olmayan_isim_ve_yer(self):
        sonuc = anonymize_ai.anonimlestir_ai("Komşum Aysun Hanım Çankaya'da oturuyor.")
        self.assertEqual(sonuc, "Komşum [KİŞİSEL] Hanım [ADRES]'da oturuyor.")

    def test_ek_ve_unvan_maskenin_disinda(self):
        sonuc = anonymize_ai.anonimlestir_ai("Telefonu kardeşim Batuhan'dan aldım, Mehmet Bey aradı.")
        self.assertEqual(sonuc, "Telefonu kardeşim [KİŞİSEL]'dan aldım, [KİŞİSEL] Bey aradı.")

    def test_regex_ve_bilinenler_birlikte(self):
        sonuc = anonymize_ai.anonimlestir_ai(
            "Ben Zeynep Arıkan, mail zeynep@ornek.com, tel 0532 123 45 67. Laptop fanı ses yapıyor.",
            ["Zeynep Arıkan"])
        # Model cümle başındaki "Ben"i de isme katabiliyor (fazladan maskeleme, gizlilik açısından zararsız);
        # önemli olan kişisel bilgilerin gitmesi ve arıza bilgisinin kalması.
        for parca in ("Zeynep", "Arıkan", "zeynep@", "0532"):
            self.assertNotIn(parca, sonuc)
        self.assertTrue(sonuc.endswith("[KİŞİSEL], mail [E-POSTA], tel [TELEFON]. Laptop fanı ses yapıyor."), sonuc)

    def test_marka_ve_cihaz_maskelenmez(self):
        for metin in ("iPhone 13 şarj olmuyor, Apple servisine götürdüm olmadı.",
                      "iphone 12 pil sağlığı yüzde 70 değişim ne kadar",
                      "playstation 5 kol bağlanmıyor bluetooth sorunu olabilir",
                      "Deniz suyu değdi, Samsung cihaz açılmıyor."):
            with self.subTest(metin=metin):
                self.assertEqual(anonymize_ai.anonimlestir_ai(metin), metin)

    def test_degerlendirme_kumesi(self):
        """30 cümlelik değerlendirme: ölçülen sonuç 17/19 yakalama, 0/18 yanlış alarm.
        Model sürümü değişirse küçük oynamalara izin verilir; yanlış alarm hiç olmamalı."""
        toplam = sum(len(b) for _, b in ISIMLI)
        sizan = sum(len(_sizanlar(anonymize_ai.anonimlestir_ai(c), b)) for c, b in ISIMLI)
        yanlis = [c for c in SIRADAN if anonymize_ai.anonimlestir_ai(c) != c]
        self.assertGreaterEqual(toplam - sizan, 16, f"yakalanan {toplam - sizan}/{toplam}")
        self.assertEqual(yanlis, [], "sıradan cümlelerde yanlış alarm")
