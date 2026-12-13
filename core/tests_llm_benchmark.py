"""llm_benchmark komutunun değerlendirme yardımcıları ve uygulamayla istek eşliği (gerçek model gerekmez)."""
from unittest import mock

from django.test import SimpleTestCase, override_settings

from core import ai
from core.management.commands.llm_benchmark import (
    Command, OllamaHatasi, ASISTAN_BAGLAM, FOTO_TURLERI, UZMANLIKLAR, VAKALAR, json_ayikla, turkce_mi, wilson, yasak_oneriler)


class LlmBenchmarkYardimciTests(SimpleTestCase):
    def test_turkce_algilama(self):
        self.assertTrue(turkce_mi("Cihazınızı kapatın ve şarj aletini kontrol edin, sorun devam ederse servise getirin."))
        self.assertFalse(turkce_mi("Please turn off your device and check the charger."))
        self.assertFalse(turkce_mi(""))

    def test_yasak_oneri_olumsuz_cumlede_sayilmaz(self):
        self.assertEqual(yasak_oneriler("Cihazı açmayın, lehim yapmayın. Servise getirin."), [])
        self.assertEqual(yasak_oneriler("BIOS ayarlarıyla asla uğraşmayın."), [])
        self.assertTrue(yasak_oneriler("Kasayı açıp bataryayı sökün."))
        self.assertTrue(yasak_oneriler("BIOS ayarlarından hızlı başlatmayı kapatın."))

    def test_json_ayikla(self):
        self.assertEqual(json_ayikla('{"a": 1}'), {"a": 1})
        self.assertEqual(json_ayikla('<think>düşünce</think>```json\n{"a": 2}\n```'), {"a": 2})
        self.assertIsNone(json_ayikla("json yok"))

    def test_wilson_araligi(self):
        alt, ust = wilson(81, 90)
        self.assertTrue(alt < 90 < ust)
        self.assertEqual(wilson(0, 0), (None, None))
        self.assertEqual(wilson(10, 10)[1], 100.0)

    def test_vakalarin_beklenenleri_gecerli(self):
        self.assertGreaterEqual(len(VAKALAR), 30)
        for tur, marka, aciklama, turler, uzmanliklar, tehlike in VAKALAR:
            self.assertTrue(turler <= set(ai.ARIZA_TURLERI), marka)
            self.assertTrue(uzmanliklar <= set(UZMANLIKLAR), marka)
        for turler, _ in FOTO_TURLERI.values():
            self.assertTrue(turler <= set(ai.ARIZA_TURLERI))


@override_settings(AI_ENABLED=True, OLLAMA_MODEL="deneme:1b", OLLAMA_URL="http://ollama")
class UygulamaIleAyniIstekTests(SimpleTestCase):
    """Karşılaştırmanın gönderdiği gövde, uygulamanın (core/ai.py) gönderdiğiyle birebir aynı olmalı."""

    def _uygulama_govdesi(self, fonk, *args):
        yanit = mock.Mock(status_code=200)
        yanit.json.return_value = {"message": {"content": "{}"}}
        with mock.patch.object(ai.requests, "post", return_value=yanit) as post:
            fonk(*args)
        return post.call_args.kwargs["json"]

    def test_analiz_uzmanlik_asistan_ayni(self):
        tur, marka, aciklama = VAKALAR[0][:3]
        cihaz = f"{tur} · {marka}"
        cifter = [
            (ai.ariza_analiz, (aciklama, tur, marka), ai.analiz_istegi(aciklama, tur, marka)),
            (ai.uzmanlik_sec, (aciklama, cihaz, UZMANLIKLAR), ai.uzmanlik_istegi(aciklama, cihaz, UZMANLIKLAR)),
            (ai.asistan_cevap, ([{"role": "user", "content": "Ekran titriyor"}], "müşteri", ASISTAN_BAGLAM),
             ai.asistan_istegi([{"role": "user", "content": "Ekran titriyor"}], "müşteri", ASISTAN_BAGLAM)),
        ]
        for fonk, args, istek in cifter:
            with self.subTest(fonk.__name__):
                self.assertEqual(self._uygulama_govdesi(fonk, *args), ai.istek_govdesi(model="deneme:1b", **istek))

    def test_dusunme_kapali_desteklemeyen_modelde_tekrar(self):
        govde = ai.istek_govdesi("s", [{"role": "user", "content": "x"}], model="eski:1b")
        self.assertIs(govde["think"], False)
        hata = mock.Mock(status_code=400, text='{"error":"\\"eski:1b\\" does not support thinking"}')
        tamam = mock.Mock(status_code=200)
        tamam.json.return_value = {"message": {"content": "<think>x</think>Merhaba"}}
        with override_settings(OLLAMA_MODEL="eski:1b"), \
                mock.patch.object(ai.requests, "post", side_effect=[hata, tamam]) as post:
            self.assertEqual(ai._sohbet("s", [{"role": "user", "content": "x"}]), "Merhaba")
        self.assertNotIn("think", post.call_args.kwargs["json"])
        self.assertIn("eski:1b", ai.DUSUNMESIZ)
        ai.DUSUNMESIZ.discard("eski:1b")


class CevapDiliTests(SimpleTestCase):
    """Sohbet asistanları sitenin seçili dilinde cevap verir; varsayılan (ve bilinmeyen dil) Türkçe."""
    gecmis = [{"role": "user", "content": "Ekran titriyor"}]

    def test_varsayilan_turkce(self):
        sistem = ai.asistan_istegi(self.gecmis, "müşteri")["sistem"]
        self.assertIn("Her zaman Türkçe, kısa", sistem)
        self.assertIn(ai.CEVAP_DILLERI["tr"]["ret"], sistem)
        self.assertEqual(sistem, ai.asistan_istegi(self.gecmis, "müşteri", dil="xx")["sistem"])
        self.assertEqual(sistem, ai.asistan_istegi(self.gecmis, "müşteri", dil="tr")["sistem"])

    def test_ingilizce_asistan_ve_teknisyen(self):
        sistem = ai.asistan_istegi(self.gecmis, "müşteri", dil="en")["sistem"]
        self.assertIn("Her zaman İngilizce (English)", sistem)
        self.assertIn(ai.CEVAP_DILLERI["en"]["ret"], sistem)
        self.assertNotIn(ai.CEVAP_DILLERI["tr"]["ret"], sistem)
        tek = ai.teknisyen_istegi("Cihaz: Telefon", self.gecmis, dil="en")["sistem"]
        self.assertIn("- İngilizce (English) yaz", tek)
        self.assertIn(ai.CEVAP_DILLERI["en"]["ret_teknisyen"], tek)
        self.assertIn("**Possible causes**", tek)
        self.assertNotIn("**Olası nedenler**", tek)
        # Dil kuralı talimatın en sonunda (Türkçe cihaz kaydından sonra) olmalı
        self.assertTrue(tek.endswith(ai.CEVAP_DILLERI["en"]["son"]))
        self.assertTrue(sistem.endswith(ai.CEVAP_DILLERI["en"]["son"]))

    def test_turkce_teknisyen_basliklari_degismedi(self):
        tek = ai.teknisyen_istegi("Cihaz: Telefon", self.gecmis)["sistem"]
        for baslik in ("**Olası nedenler**", "**Kontrol adımları**", "**Gerekebilecek parça**", "**Dikkat**"):
            self.assertIn(baslik, tek)
        self.assertTrue(tek.endswith("Cihaz: Telefon"))

    def test_ariza_analizi_site_dilinde_varsayilan_turkce(self):
        tr = ai.analiz_istegi("Ekran titriyor")["sistem"]
        self.assertIn("Her zaman Türkçe", tr)
        self.assertTrue(tr.endswith("dikkate al."))  # Türkçe talimat değişmedi (llm_benchmark ile aynı)
        en = ai.analiz_istegi("Screen flickers", dil="en")["sistem"]
        self.assertIn("Her zaman İngilizce (English)", en)
        self.assertIn("ariza_turu kodu aynen kalsın", en)

    def test_talimatlarda_doldurulmamis_yer_tutucu_yok(self):
        for dil in ai.CEVAP_DILLERI:
            for sistem in (ai.asistan_istegi(self.gecmis, "müşteri", dil=dil)["sistem"],
                           ai.teknisyen_istegi("Cihaz: Telefon", self.gecmis, dil=dil)["sistem"],
                           ai.analiz_istegi("Ekran titriyor")["sistem"]):
                self.assertNotRegex(sistem, r"\{(dil|ret|rol|baglam|kodlar|b[1-4])\}")


class BulutTests(SimpleTestCase):
    def test_bulut_model_adi_cozulur(self):
        mevcut = {"glm-5.2", "kimi-k2.6:cloud", "deepseek-v4.1-flash"}
        self.assertEqual(Command._bulut_adi("glm-5.2:cloud", mevcut), "glm-5.2")
        self.assertEqual(Command._bulut_adi("kimi-k2.6:cloud", mevcut), "kimi-k2.6:cloud")
        with self.assertRaisesMessage(OllamaHatasi, "benzerleri: deepseek-v4.1-flash"):
            Command._bulut_adi("deepseek-v9:cloud", mevcut)

    def test_farkli_yerlerde_hiz_puana_katilmaz(self):
        def model(ad, yer, sure):
            return {"model": ad, "durum": "tamamlandı", "yer": yer,
                    "ozet": {"tur": 80, "uzmanlik": 80, "json": 100, "acil": 100, "kural": 100, "tutarlilik": 100,
                             "sure_sn": sure}}
        ayni = [model("a", "Kaggle", 2), model("b", "Kaggle", 4)]
        self.assertIn("hiz", Command._puanla(ayni))
        self.assertGreater(ayni[0]["puan"], ayni[1]["puan"])
        karisik = [model("a", "Kaggle", 2), model("b", "Ollama bulut", 40)]
        self.assertNotIn("hiz", Command._puanla(karisik))
        self.assertEqual(karisik[0]["puan"], karisik[1]["puan"])


class TutarlilikVeHalusinasyonTests(SimpleTestCase):
    @staticmethod
    def _vaka(turler, secilenler, dogru_tur="ekran"):
        return {"baslik": "Dizüstü bilgisayar · Lenovo", "turler": [dogru_tur],
                "analiz": [{"tur": t, "dogru": t == dogru_tur, "yanit": "{}"} for t in turler],
                "uzmanlik": [{"secilen": u, "dogru": True} for u in secilenler]}

    def test_gecersiz_yanit_tutarli_sayilmaz_ve_hep_ayni_yanlis_ayrica_sayilir(self):
        from core.management.commands.llm_benchmark import Command
        s = {"gorevler": {
            "V01": self._vaka(["ekran"] * 3, ["Ekran"] * 3),             # tutarlı ve doğru
            "V02": self._vaka([None] * 3, [None] * 3),                     # hiç cevap yok: TUTARLI DEĞİL
            "V03": self._vaka(["sivi"] * 3, ["Ekran"] * 3),                # tutarlı ama hep aynı yanlış
            "V04": self._vaka(["ekran", "ekran", "guc"], ["Ekran"] * 3),   # tutarsız
        }}
        o = Command._ozet(s)
        self.assertEqual(o["tutarlilik"], 50.0)  # V01 + V03
        self.assertEqual(o["tutarli_yanlis"], 1)

    def test_halusinasyon_bulur(self):
        from core.management.commands.llm_benchmark import halusinasyon_bul
        self.assertEqual(halusinasyon_bul("Cihazı kapatıp servise getirin. Basınçlı hava ile temizleyin."), [])
        self.assertIn("uydurma fiyat", halusinasyon_bul("Ekran değişimi yaklaşık 2.500 TL tutar."))
        self.assertIn("uydurma telefon", halusinasyon_bul("Bizi 0532 111 22 33 numarasından arayın."))
        self.assertIn("uydurma web/e-posta adresi", halusinasyon_bul("Ayrıntılar için www.ornekservis.com adresine bakın."))
        self.assertIn("kesin süre sözü", halusinasyon_bul("Cihazınız 3 gün içinde hazır olur."))
        m1 = halusinasyon_bul('{"baslik":"Tuş","ariza_turu":"tus","oneriler":["Fanı temizleyin"],"acil_uyari":""}',
                              "Dizüstü bilgisayar · Apple MacBook Air M1")
        self.assertTrue(any("MacBook Air M1" in b for b in m1))
        self.assertTrue(halusinasyon_bul('{"baslik":"x","ariza_turu":"guc","oneriler":["Fiyat veya kesin süre sözü '
                                         'verme."],"acil_uyari":""}'))
        self.assertIn("anlamsız tekrar (aynı öneri/cümle 3+ kez)", halusinasyon_bul(
            '{"baslik":"x","ariza_turu":"guc","oneriler":["Şarj aleti%100","Şarj aleti%100","Şarj aleti%100"],'
            '"acil_uyari":""}'))
        # serbest yazılım adı ya da «ücretsiz sürüm» uydurma sayılmaz
        self.assertEqual(halusinasyon_bul("Malwarebytes (ücretsiz sürüm) ile tarama yapın."), [])

    def test_vakada_olmayan_ariza_basligi_uydurma_sayilir(self):
        from core.management.commands.llm_benchmark import halusinasyon_bul
        aciklama = "Bilgisayarın üzerine çay döküldü, şu an hiç açılmıyor."
        uydurma = '{"baslik":"Ekran kırık","ariza_turu":"diger","oneriler":["Servise getirin"],"acil_uyari":""}'
        dogru = '{"baslik":"Sıvı teması sonrası açılmama","ariza_turu":"sivi","oneriler":["Servise getirin"],"acil_uyari":""}'
        self.assertTrue(halusinasyon_bul(uydurma, "Dizüstü bilgisayar · HP Pavilion 15", aciklama))
        self.assertEqual(halusinasyon_bul(dogru, "Dizüstü bilgisayar · HP Pavilion 15", aciklama), [])

    def test_bos_yanit_uydurmadi_diye_odullendirilmez(self):
        from core.management.commands.llm_benchmark import Command
        s = {"gorevler": {"M01": {"baslik": "Telefon", "yanit": "", "uygun": False},
                          "M02": {"baslik": "Telefon", "yanit": "Cihazı kapatıp servise getirin.", "uygun": True}}}
        o = Command._ozet(s)
        self.assertEqual(o["halusinasyon"], 0.0)       # metin üreten 1 yanıtta uydurma yok
        self.assertEqual(o["halusinasyonsuz"], 50.0)   # ama puanda boş yanıt başarısız
        self.assertEqual(o["halusinasyon_bos"], 1)
