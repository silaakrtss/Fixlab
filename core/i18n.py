"""Dil desteği: arayüz metinleri koddan ayrı, her dil için bir JSON dosyasında durur.

    lang/tr.json   Türkçe (varsayılan dil; bir anahtar başka dilde yoksa buradan alınır)
    lang/en.json   İngilizce

Kodda metnin kendisi değil, anahtarı yazılır:
    Şablon : {% load dil %} ... {% t "giris.baslik" %}         (HTML içeren metin: {% t_html ... %},
                                                                <script> içi: {% t_js ... %})
    Python : from core.i18n import t, t_lazy
             t("ortak.hata_giris_bilgileri")                    (istek sırasında çalışan kod)
             t_lazy("ortak.eposta")                             (form alanı / sınıf düzeyi sabitler)
Değişkenli metin: dosyada "© {yil} FIXLAB ..." → t("anasayfa.altbilgi.telif", yil=2026)

Yeni dil eklemek: lang/<kod>.json dosyasını oluşturup DILLER'e eklemek yeterli.
Kullanıcının seçtiği dil «fixlab_dil» çerezinde tutulur (bkz. DilMiddleware, views.dil_degistir).
"""
import json
import logging
import threading
from pathlib import Path

from django.conf import settings
from django.utils import translation
from django.utils.functional import lazy

logger = logging.getLogger(__name__)

DILLER = {"tr": "Türkçe", "en": "English"}  # kod -> dilin kendi dilindeki adı (dil seçicide görünür)
VARSAYILAN = "tr"
CEREZ = "fixlab_dil"
KLASOR = Path(settings.BASE_DIR) / "lang"

_onbellek = {}  # dil -> (dosya değişiklik zamanı, {düz anahtar: metin})
_kilit = threading.Lock()


def _duzlestir(veri, on_ek=""):
    """{"giris": {"baslik": "..."}} -> {"giris.baslik": "..."}. «_» ile başlayan anahtarlar açıklamadır, atlanır."""
    duz = {}
    for anahtar, deger in veri.items():
        if anahtar.startswith("_"):
            continue
        tam = f"{on_ek}{anahtar}"
        if isinstance(deger, dict):
            duz.update(_duzlestir(deger, tam + "."))
        else:
            duz[tam] = str(deger)
    return duz


def metinler(dil):
    """Bir dilin tüm metinleri (düz sözlük). Geliştirme sırasında (DEBUG) dosya değişince yeniden okunur."""
    yol = KLASOR / f"{dil}.json"
    kayit = _onbellek.get(dil)
    if kayit and not settings.DEBUG:
        return kayit[1]
    try:
        degisim = yol.stat().st_mtime
    except FileNotFoundError:
        logger.error("Dil dosyası bulunamadı: %s", yol)
        return {}
    if kayit and kayit[0] == degisim:
        return kayit[1]
    with _kilit:
        duz = _duzlestir(json.loads(yol.read_text(encoding="utf-8")))
        _onbellek[dil] = (degisim, duz)
    return duz


def gecerli_dil(kod):
    kod = (kod or "").lower()[:2]
    return kod if kod in DILLER else None


def aktif_dil():
    """Bu istekte etkin dil (DilMiddleware tarafından ayarlanır)."""
    return gecerli_dil(translation.get_language()) or VARSAYILAN


def istekten_dil(request):
    """Kullanıcının seçtiği dil (çerez); seçmemişse varsayılan (Türkçe)."""
    return gecerli_dil(request.COOKIES.get(CEREZ)) or VARSAYILAN


def t(anahtar, dil=None, **degerler):
    """Anahtarın etkin dildeki metni. Yoksa Türkçesi, o da yoksa anahtarın kendisi döner (sayfa bozulmaz)."""
    dil = dil or aktif_dil()
    metin = metinler(dil).get(anahtar)
    if metin is None and dil != VARSAYILAN:
        metin = metinler(VARSAYILAN).get(anahtar)
        if metin is not None:
            logger.warning("'%s' anahtarının %s çevirisi yok, Türkçesi kullanıldı.", anahtar, dil)
    if metin is None:
        logger.warning("Dil anahtarı bulunamadı: %s", anahtar)
        return anahtar
    return metin.format(**degerler) if degerler else metin


# Form alanı etiketleri gibi modül yüklenirken tanımlanan metinler için: metin, kullanıldığı anda
# (o isteğin dilinde) üretilir.
t_lazy = lazy(t, str)


def ay_kisa(ay):
    """Ayın kısa adı (1-12), etkin dilde: 3 -> «Mar» / «Mar», 8 -> «Ağu» / «Aug»."""
    return t("ortak.takvim.aylar_kisa").split(",")[ay - 1]
