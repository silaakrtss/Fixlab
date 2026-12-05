"""Yapay zekâ (NLP / Named Entity Recognition) destekli anonimleştirme: Microsoft Presidio + spaCy.

anonymize.py'deki kural tabanlı çözüm aynen korunur; bu dosya onu Presidio'nun içine taşır ve
üzerine Türkçe NER modeli ekler. Kural tabanlı sistem yalnızca listedeki isimleri tanır; NER modeli
cümle bağlamına bakarak listede olmayan kişi adlarını ve yer/adres bilgilerini de bulur.

Parçalar:
  - spaCy + tr_core_news_trf (Turkish NLP Suite, BERT tabanlı, NER F1 = 0.913)
        Türkçe metindeki kişi (PERSON) ve yer (GPE/LOC/FAC) varlıklarını bulan yapay zekâ modeli.
  - Presidio Analyzer: tüm tanıyıcıları (NER + regex + bilinen değerler) çalıştırıp sonuçları toplar.
  - Presidio Anonymizer: bulunan parçaları [KİŞİSEL], [ADRES], [TELEFON]... etiketleriyle değiştirir.

Tanıyıcılar:
  1. Bilinen değerler (müşterinin adı, telefonu, adresi...)  -> Presidio deny_list
  2. anonymize.py'deki regex'ler (TC, telefon, IBAN, kart, e-posta) -> Presidio PatternRecognizer
  3. Presidio'nun hazır kart (Luhn kontrollü), IBAN (kontrol haneli) ve e-posta tanıyıcıları
  4. spaCy Türkçe NER modeli -> kişi ve yer adları
  5. anonymize.py'deki Türkiye il / ilçe / semt listesi -> model küçük harfle yazılmış yer adlarını
     ("antalyadan", "maslakta") sık kaçırdığı için; ekleri de tanır, yalnızca yer adını maskeler.
  6. anonymize.py'deki Türkçe ad/soyad listesi -> modelin kaçırdığı isimler için yedek
  Marka/cihaz listesi: model "iphone 12", "playstation 5" gibi cihazları bazen isim sanıyor;
  bu listedeki kelimeler hiçbir zaman maskelenmez (arıza analizi için gerekli).

Her şey bu bilgisayarda çalışır; metin buluta gitmeden önce maskelenir (KVKK). Kütüphaneler
kurulu değilse ya da model yüklenemezse sistem bozulmaz, anonymize.py'ye düşer.

Kurulum: requirements-ai.txt

Ayarlar (settings.py ya da ortam değişkeni):
  ANONIM_NER_MODELI = "tr_core_news_trf"   (isabetli, ~0.2 sn/mesaj)
                    | "tr_core_news_md"    (daha hafif, F1 = 0.889)
                    | "kapali"             (yalnızca kural tabanlı çözüm)

Komut satırından deneme (fixlab klasöründe):
  python -m core.anonymize_ai "Komşum Aysun Hanım Çankaya'da oturuyor."
"""
import logging
import os
import re
import threading

from .anonymize import (DESENLER, UNVANLAR, _isimleri_maskele, _kucuk, anonimlestir,  # noqa: F401
                        kullanici_bilgileri, yer_araliklari)

logger = logging.getLogger(__name__)
DIL = "tr"

# Presidio varlık adı -> metne yazılacak etiket
ETIKETLER = {
    "PERSON": "[KİŞİSEL]", "BILINEN": "[KİŞİSEL]", "LOCATION": "[ADRES]",
    "TR_E_POSTA": "[E-POSTA]", "EMAIL_ADDRESS": "[E-POSTA]",
    "TR_IBAN": "[IBAN]", "IBAN_CODE": "[IBAN]",
    "TR_KART_NO": "[KART-NO]", "CREDIT_CARD": "[KART-NO]",
    "TR_TELEFON": "[TELEFON]", "TR_TC_NO": "[TC-NO]",
}

# spaCy modelinin etiketleri -> Presidio varlıkları. ORG (kurum) ve PRODUCT bilerek maskelenmez:
# "Samsung", "Apple", "iPhone 13" gibi bilgiler arıza analizi için gereklidir.
NER_AYARI = {
    "model_to_presidio_entity_mapping": {
        "PERSON": "PERSON", "PER": "PERSON",
        "GPE": "LOCATION", "LOC": "LOCATION", "FAC": "LOCATION",
    },
    "low_confidence_score_multiplier": 0.4,
    "low_score_entity_names": [],
    "labels_to_ignore": ["ORG", "PRODUCT", "CARDINAL", "DATE", "EVENT", "LANGUAGE", "LAW", "MONEY",
                         "NORP", "ORDINAL", "PERCENT", "QUANTITY", "TIME", "TITLE", "WORK_OF_ART"],
}


# Türkiye il/ilçe/semt listesi anonymize.py'de (YERLER, yer_araliklari); burada Presidio'ya bağlanır.

# ---------------- Marka / cihaz adları: hiçbir zaman maskelenmez ----------------
MARKALAR = set("""
apple iphone ipad macbook imac airpods watch samsung galaxy xiaomi redmi poco huawei honor oppo vivo
realme oneplus nokia motorola google pixel sony xperia playstation ps3 ps4 ps5 xbox nintendo
lenovo thinkpad ideapad asus rog acer hp dell msi monster casper toshiba lg philips arçelik vestel
beko grundig bosch siemens dyson canon epson brother logitech razer steelseries jbl bose garmin
fitbit microsoft surface windows android ios macos linux intel amd nvidia ryzen geforce radeon
tecno infinix reeder tcl alcatel general mobile
""".split())


def _marka_mi(parca):
    return any(k in MARKALAR for k in re.findall(r"[^\W\d_]+", _kucuk(parca)))


def _ayar(ad, varsayilan):
    try:
        from django.conf import settings
        deger = getattr(settings, ad, None)
    except Exception:  # Django dışında (komut satırı) çalışırken
        deger = None
    return deger if deger not in (None, "") else os.environ.get(ad, varsayilan)


# ---------------- Presidio kurulumu (bir kez, ilk kullanımda) ----------------
_kilit = threading.Lock()
_motor = None     # (analyzer, anonymizer) ya da None
_denendi = False  # başarısız olsa da bir kez denenir; her istekte yeniden denenmez


def _tanicilar():
    from presidio_analyzer import EntityRecognizer, Pattern, PatternRecognizer, RecognizerResult
    from presidio_analyzer.predefined_recognizers import (
        CreditCardRecognizer, EmailRecognizer, IbanRecognizer, SpacyRecognizer)

    class YerTanici(EntityRecognizer):
        """Türkiye il/ilçe/semt listesiyle yer adı bulan Presidio tanıyıcısı."""
        def load(self):
            pass

        def analyze(self, text, entities, nlp_artifacts=None):
            return [RecognizerResult("LOCATION", bas, bit, 0.75) for bas, bit in yer_araliklari(text)]

    # anonymize.py'deki regex'ler olduğu gibi Presidio tanıyıcısına dönüşür
    eski = {"[E-POSTA]": "TR_E_POSTA", "[IBAN]": "TR_IBAN", "[KART-NO]": "TR_KART_NO",
            "[TELEFON]": "TR_TELEFON", "[TC-NO]": "TR_TC_NO"}
    tanicilar = [
        PatternRecognizer(supported_entity=eski[etiket], supported_language=DIL,
                          patterns=[Pattern(eski[etiket], desen.pattern, 0.7)])
        for etiket, desen in DESENLER
    ]
    tanicilar += [
        SpacyRecognizer(supported_language=DIL, supported_entities=["PERSON", "LOCATION"]),
        YerTanici(supported_entities=["LOCATION"], supported_language=DIL, name="TurkiyeYerTanici"),
        CreditCardRecognizer(supported_language=DIL),
        IbanRecognizer(supported_language=DIL),
        EmailRecognizer(supported_language=DIL),
    ]
    return tanicilar


def _motoru_kur():
    global _motor, _denendi
    if _denendi:
        return _motor
    with _kilit:
        if _denendi:
            return _motor
        model_adi = str(_ayar("ANONIM_NER_MODELI", "tr_core_news_trf"))
        if model_adi.lower() == "kapali":
            logger.info("ANONIM_NER_MODELI=kapali: yalnızca kural tabanlı çözüm kullanılacak.")
            _denendi = True
            return None
        try:
            from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
            from presidio_analyzer.nlp_engine import NlpEngineProvider
            from presidio_anonymizer import AnonymizerEngine

            nlp_motoru = NlpEngineProvider(nlp_configuration={
                "nlp_engine_name": "spacy",
                "models": [{"lang_code": DIL, "model_name": model_adi}],
                "ner_model_configuration": NER_AYARI,
            }).create_engine()
            kayit = RecognizerRegistry(supported_languages=[DIL])
            for t in _tanicilar():
                kayit.add_recognizer(t)
            analyzer = AnalyzerEngine(registry=kayit, nlp_engine=nlp_motoru, supported_languages=[DIL])
            _motor = (analyzer, AnonymizerEngine())
            logger.info("Presidio + spaCy (%s) hazır.", model_adi)
        except Exception as hata:
            logger.warning("Presidio/NER kurulamadı (%s), kural tabanlı çözüm kullanılacak: %s", model_adi, hata)
            _motor = None
        _denendi = True
        return _motor


def ner_kullanilabilir():
    return _motoru_kur() is not None


def _sinirlari_duzelt(metin, sonuclar):
    """Türkçe ekleri ve ünvanları maskenin dışında bırakır:
    "Çankaya'da" -> "[ADRES]'da",  "Mehmet Bey" -> "[KİŞİSEL] Bey"."""
    for s in sonuclar:
        if s.entity_type not in ("PERSON", "LOCATION"):
            continue
        parca = metin[s.start:s.end]
        for isaret in ("'", "’"):
            if isaret in parca:
                s.end = s.start + parca.index(isaret)
                parca = metin[s.start:s.end]
        kelimeler = parca.split()
        while len(kelimeler) > 1 and kelimeler[-1].lower() in UNVANLAR:
            s.end = s.start + parca.rstrip().rindex(kelimeler[-1]) - 1
            kelimeler.pop()
            parca = metin[s.start:s.end]
    return [s for s in sonuclar if s.end > s.start]


def varliklari_bul(metin, bilinenler=()):
    """Presidio'nun bulduklarını döndürür: [(tür, metin parçası, skor), ...]  (deneme/rapor için)"""
    motor = _motoru_kur()
    if not motor or not metin:
        return []
    return [(s.entity_type, metin[s.start:s.end], round(s.score, 2))
            for s in _analiz(motor[0], metin, bilinenler)]


def _analiz(analyzer, metin, bilinenler):
    from presidio_analyzer import PatternRecognizer
    ek = []
    degerler = sorted({str(b).strip() for b in bilinenler if b and len(str(b).strip()) >= 3}, key=len, reverse=True)
    if degerler:
        ek.append(PatternRecognizer(supported_entity="BILINEN", supported_language=DIL, deny_list=degerler))
    sonuclar = analyzer.analyze(text=metin, language=DIL, ad_hoc_recognizers=ek or None)
    # Model cihaz/marka adını kişi ya da yer sandıysa bırak ("iphone 12", "playstation 5")
    sonuclar = [s for s in sonuclar
                if not (s.entity_type in ("PERSON", "LOCATION") and _marka_mi(metin[s.start:s.end]))]
    return _sinirlari_duzelt(metin, sonuclar)


def anonimlestir_ai(metin, bilinenler=()):
    """anonymize.anonimlestir ile aynı arayüz. Presidio + spaCy NER; olmazsa kural tabanlı çözüm."""
    if not metin:
        return ""
    motor = _motoru_kur()
    if not motor:  # Presidio/model yoksa: kural tabanlı çözüm (yer listesi dahil)
        return anonimlestir(metin, bilinenler)
    try:
        from presidio_anonymizer.entities import OperatorConfig
        analyzer, anonymizer = motor
        sonuclar = _analiz(analyzer, metin, bilinenler)
        islemler = {tur: OperatorConfig("replace", {"new_value": etiket}) for tur, etiket in ETIKETLER.items()}
        islemler["DEFAULT"] = OperatorConfig("replace", {"new_value": "[KİŞİSEL]"})
        maskeli = anonymizer.anonymize(text=metin, analyzer_results=sonuclar, operators=islemler).text
    except Exception as hata:
        logger.warning("Presidio çalışırken hata, kural tabanlı çözüm kullanıldı: %s", hata)
        return anonimlestir(metin, bilinenler)
    # Modelin kaçırdığı isimler için eski Türkçe ad/soyad listesi yedek olarak çalışır
    return _isimleri_maskele(maskeli)


if __name__ == "__main__":
    import sys
    import warnings
    warnings.filterwarnings("ignore")
    logging.basicConfig(level=logging.WARNING)
    ornekler = sys.argv[1:] or [
        "Komşum Aysun Hanım Çankaya'da oturuyor, telefonu kardeşim Batuhan'dan aldım.",
        "Ekranı kırıldı, Mehmet Bey aradı: 0532 123 45 67",
        "Deniz suyu değdi, Samsung cihaz açılmıyor.",
        "Kadıköy Moda Caddesi'ndeki eve kurye gönderin, Elif Kaya teslim alacak.",
        "iPhone 13 şarj olmuyor. IBAN: TR33 0006 1005 1978 6457 8413 26, TC: 10000000146",
    ]
    print("NER modeli:", "Presidio + spaCy hazır" if ner_kullanilabilir() else "YOK (yalnızca kural tabanlı)")
    for o in ornekler:
        print("\nOrijinal     :", o)
        print("Kural tabanlı:", anonimlestir(o))
        print("NER destekli :", anonimlestir_ai(o))
        print("Bulunanlar   :", varliklari_bul(o))
