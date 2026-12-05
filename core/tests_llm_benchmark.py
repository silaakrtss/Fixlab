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
