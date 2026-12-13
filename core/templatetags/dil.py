"""Şablonlarda dil dosyasındaki metinler (core/i18n.py, lang/*.json).

    {% load dil %}
    {% t "giris.baslik" %}                      düz metin (otomatik HTML kaçışlı)
    {% t "anasayfa.altbilgi.telif" yil=yil %}   değişkenli metin
    {% t "giris.baslik" as baslik %}            değişkene ata
    {% t_html "ortak.panel_metin" %}            dil dosyasında <br> gibi HTML olan metin (yalnızca kendi dosyalarımız)
    {% t_js "ortak.eposta_bos" %}               <script> içindeki tırnaklı JS dizgisi için
    {% dil_js %}                                dil dosyasının «js» bölümünü window.FX_DIL olarak sayfaya verir;
                                                JS dosyalarında FX_T("kopyala") / FX_T("dosya_sayisi", {n: 3})
"""
import json

from django import template
from django.utils.html import escapejs
from django.utils.safestring import mark_safe

from core import i18n

register = template.Library()


@register.simple_tag
def t(anahtar, **degerler):
    return i18n.t(anahtar, **degerler)


@register.simple_tag
def t_html(anahtar, **degerler):
    # Metin bizim dil dosyalarımızdan gelir (kullanıcı girdisi değil); değişkenler kaçışlanır.
    from django.utils.html import conditional_escape
    return mark_safe(i18n.t(anahtar, **{k: conditional_escape(v) for k, v in degerler.items()}))


@register.simple_tag
def t_js(anahtar, **degerler):
    return mark_safe(escapejs(i18n.t(anahtar, **degerler)))


@register.filter
def varsayilan_t(deger, anahtar):
    """{{ x|default:"Metin" }} yerine: {{ x|varsayilan_t:"anahtar" }} — değer boşsa dil dosyasındaki metin."""
    return deger if deger else i18n.t(anahtar)


@register.simple_tag
def dil_js():
    """JS dosyalarının metinleri: etkin dilin «js.*» anahtarları (eksikse Türkçesi) + FX_T yardımcı fonksiyonu."""
    etkin, varsayilan = i18n.metinler(i18n.aktif_dil()), i18n.metinler(i18n.VARSAYILAN)
    sozluk = {k[3:]: etkin.get(k, v) for k, v in varsayilan.items() if k.startswith("js.")}
    veri = json.dumps(sozluk, ensure_ascii=False).replace("<", "\\u003c")
    return mark_safe(
        "<script>window.FX_DIL=" + veri + ";"
        "window.FX_T=function(k,d){var s=(window.FX_DIL||{})[k];if(s==null)return k;"
        "if(d)for(var a in d)s=s.split('{'+a+'}').join(d[a]);return s;};</script>")
