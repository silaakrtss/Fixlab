import logging
import secrets
import string

from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.urls import reverse

from .models import AuditLog, User

logger = logging.getLogger(__name__)

_TR_MAP = str.maketrans({"ç": "c", "Ç": "c", "ğ": "g", "Ğ": "g", "ı": "i", "İ": "i",
                         "ö": "o", "Ö": "o", "ş": "s", "Ş": "s", "ü": "u", "Ü": "u"})


def get_client_ip(request):
    """İstemcinin IP adresi. settings.TRUSTED_PROXY_COUNT > 0 ise (site ters vekil arkasında) X-Forwarded-For'un
    sağdan o kadarıncı adresi: sağdaki adresleri bizim vekilimiz ekler, soldakiler istemci tarafından sahtelenebilir."""
    if not request:
        return None
    vekil = getattr(settings, "TRUSTED_PROXY_COUNT", 0)
    if vekil > 0:
        zincir = [a.strip() for a in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",") if a.strip()]
        if len(zincir) >= vekil:
            return _gecerli_ip(zincir[-vekil])
    return _gecerli_ip(request.META.get("REMOTE_ADDR"))


def get_client_port(request):
    """İstemcinin kaynak portu (aynı IP'yi paylaşan aboneleri ayırt etmek için; CGNAT). Yalnızca doğrudan bağlantıda
    güvenilirdir: vekil arkasında REMOTE_PORT vekilin portudur, bu yüzden None döner."""
    if not request or getattr(settings, "TRUSTED_PROXY_COUNT", 0) > 0:
        return None
    try:
        port = int(request.META.get("REMOTE_PORT") or 0)
    except (TypeError, ValueError):
        return None
    return port if 0 < port < 65536 else None


def _gecerli_ip(deger):
    import ipaddress
    try:
        return str(ipaddress.ip_address((deger or "").strip()))
    except ValueError:
        return None


def log_action(action, user=None, request=None, target=None, description="", username=""):
    """İşlem geçmişine kayıt ekler. Log hatası asıl akışı bozmaz."""
    try:
        AuditLog.objects.create(
            user=user if (user and getattr(user, "pk", None)) else None,
            username_snapshot=username or (getattr(user, "username", "") if user else ""),
            action=action,
            target_type=target.__class__.__name__ if target is not None else "",
            target_id=str(getattr(target, "pk", "")) if target is not None else "",
            description=description,
            ip_address=get_client_ip(request),
        )
    except Exception:  # pragma: no cover
        logger.exception("Audit log yazılamadı")


def generate_username(first_name, last_name):
    """ad.soyad biçiminde benzersiz kullanıcı adı üretir (ahmet.yilmaz, ahmet.yilmaz2 ...)."""
    def clean(value):
        value = value.translate(_TR_MAP).lower().strip()
        return "".join(ch for ch in value if ch.isascii() and ch.isalnum())

    first, last = clean(first_name), clean(last_name)
    base = ".".join(part for part in (first, last) if part) or "kullanici"
    base = base[:140]
    candidate, counter = base, 1
    while User.objects.filter(username__iexact=candidate).exists():
        counter += 1
        candidate = f"{base}{counter}"
    return candidate


def generate_temp_password(length=12):
    """Güvenli geçici şifre: büyük/küçük harf, rakam ve sembol içerir; karışan karakterler yok."""
    upper = "ABCDEFGHJKLMNPQRSTUVWXYZ"
    lower = "abcdefghijkmnopqrstuvwxyz"
    digits = "23456789"
    symbols = "!@#$%*-_"
    chars = [secrets.choice(upper), secrets.choice(lower), secrets.choice(digits), secrets.choice(symbols)]
    pool = upper + lower + digits + symbols
    chars += [secrets.choice(pool) for _ in range(length - len(chars))]
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)


def _alici_dili(device=None, user=None):
    """E-postanın yazılacağı dil: alıcı hesabının dili; hesapsız müşteride varsayılan (Türkçe)."""
    from .i18n import VARSAYILAN, kullanici_dili
    if user is not None:
        return kullanici_dili(user)
    if device is not None and device.customer_id:
        return kullanici_dili(device.customer)
    return VARSAYILAN


def _eposta(dil, konu, sablon, context, alici, hata_mesaji):
    """Şablonu (metin + HTML) alıcının dilinde üretip gönderir. Gönderim hatası loglanır, False döner."""
    from django.utils import translation

    from .i18n import cevir
    with translation.override(dil):
        konu = cevir(konu, dil)
        text = render_to_string(f"core/email/{sablon}.txt", context)
        html = render_to_string(f"core/email/{sablon}.html", context)
    try:
        sent = send_mail(konu, text, settings.DEFAULT_FROM_EMAIL, [alici], html_message=html, fail_silently=False)
        return sent > 0
    except Exception:
        logger.exception(hata_mesaji)
        return False


def _musteri_adi(device, dil):
    from .i18n import t
    return ((device.customer.display_name if device.customer_id else "") or device.customer_name
            or t("eposta.ortak.musterimiz", dil))


def _cihaz_etiketi(device):
    return f"{device.brand} {device.model}".strip() or device.get_device_type_display()


def send_credentials_email(user, raw_password):
    from django.utils import translation

    from .i18n import M
    dil = _alici_dili(user=user)
    with translation.override(dil):
        context = {"user": user, "raw_password": raw_password, "login_url": f"{settings.SITE_URL}/giris/",
                   "role_label": user.get_role_display().lower()}
    return _eposta(dil, M("eposta.hesap.konu"), "credentials", context, user.email,
                   f"Giriş bilgisi e-postası gönderilemedi: {user.email}")


def send_device_registered_email(device):
    """Cihaz kaydı oluşunca müşteriye sorgulama kodunu ve kayıt bilgisini e-postayla gönderir.

    Alıcı: müşteri hesabının e-postası, yoksa kayıttaki müşteri e-postası. Adres yoksa sessizce atlanır.
    E-posta müşterinin dilinde yazılır. Gönderim hatası kayıt işlemini asla bozmaz (loglanır, False döner)."""
    from django.utils import translation

    from .i18n import M
    recipient = ((device.customer.email if device.customer_id else "") or device.customer_email or "").strip()
    if not recipient:
        return False
    dil = _alici_dili(device=device)
    with translation.override(dil):
        context = {
            "name": _musteri_adi(device, dil), "tracking_id": device.tracking_id,
            "device_label": _cihaz_etiketi(device), "issue_title": device.issue_title,
            "status_label": device.get_status_display(), "is_cargo": device.is_cargo,
            "login_url": f"{settings.SITE_URL}{reverse('core:customer_login')}",
        }
    return _eposta(dil, M("eposta.kayit.konu", kod=device.tracking_id), "device_registered", context, recipient,
                   f"Cihaz kayıt e-postası gönderilemedi: {recipient} ({device.tracking_id})")


def mask_email(email):
    """ornek@site.com -> o•••••@•••••.com"""
    local, _, domain = (email or "").partition("@")
    tld = domain.rsplit(".", 1)[-1] if "." in domain else ""
    return f"{local[:1]}•••••@•••••{'.' + tld if tld else ''}"


def send_return_shipped_email(device):
    """Ürün müşteriye geri kargoya verilince bilgilendirme e-postası; içindeki «Ürünü teslim aldım» bağlantısı
    güvenli (imzalı) bir onay sayfasını açar. Alıcı: müşteri hesabı e-postası, yoksa kayıttaki e-posta.
    Onarılamayıp iade edilen cihazda «onarım tamamlandı» yerine «onarılamadı» yazılır."""
    from .cargo import receipt_token
    from .i18n import M
    from .models import Device
    recipient = ((device.customer.email if device.customer_id else "") or device.customer_email or "").strip()
    if not recipient:
        return False
    dil = _alici_dili(device=device)
    place = " / ".join(x for x in (device.return_district, device.return_city) if x)
    last = (device.status_history.exclude(new_status=Device.Status.RETURN_SHIPPING).order_by("-created_at", "-id")
            .values_list("new_status", flat=True).first())
    context = {
        "name": _musteri_adi(device, dil), "tracking_id": device.tracking_id, "device_label": _cihaz_etiketi(device),
        "return_code": device.return_cargo_code, "cargo_company": device.return_cargo_company,
        "cargo_tracking": device.return_cargo_tracking_code, "unrepaired": last == Device.Status.UNREPAIRABLE,
        "address": ", ".join(x for x in (device.return_address, place) if x), "recipient": device.return_recipient,
        "confirm_url": f"{settings.SITE_URL}{reverse('core:receipt_confirm', args=[receipt_token(device)])}",
    }
    return _eposta(dil, M("eposta.geri_kargo.konu", kod=device.tracking_id), "return_shipped", context, recipient,
                   f"Geri kargo e-postası gönderilemedi: {recipient} ({device.tracking_id})")


def _money(value):
    """1850 -> «1.850,00 ₺» (yerel biçim)."""
    from django.utils.formats import number_format
    return f"{number_format(value, decimal_pos=2, use_l10n=True, force_grouping=True)} ₺"


def send_payment_receipt_email(device):
    """Ödeme alındığında müşteriye ödeme dökümünü (makbuz) e-postayla gönderir.

    Döküm: servis kaydı, ödeme tarihi, işçilik, kullanılan parçalar ve toplam. Alıcı: müşteri hesabının e-postası,
    yoksa kayıttaki müşteri e-postası. Adres yoksa sessizce atlanır; gönderim hatası kaydı asla bozmaz.
    Döküm müşterinin dilinde (ve o dilin sayı biçiminde) yazılır."""
    from django.utils import timezone, translation

    from .i18n import M, t
    recipient = ((device.customer.email if device.customer_id else "") or device.customer_email or "").strip()
    if not recipient:
        return False
    dil = _alici_dili(device=device)
    manual = getattr(device, "_manual_payment", None)
    with translation.override(dil):
        lines = []
        if device.labor_cost:
            lines.append({"label": t("eposta.dekont.iscilik", dil), "detail": "", "amount": _money(device.labor_cost)})
        for charge in device.charges.all():
            lines.append({"label": charge.label, "detail": "", "amount": _money(charge.amount)})
        for usage in device.part_usages.select_related("part").order_by("added_at", "id"):
            lines.append({"label": usage.part.name,
                          "detail": t("eposta.dekont.adet_fiyat", dil, adet=usage.quantity, fiyat=_money(usage.unit_price)),
                          "amount": _money(usage.line_total)})
        total = device.total_cost
        if not lines or total <= 0:
            # Kalem kalem döküm yoksa tahmini ücret tek satır olarak gösterilir.
            total = device.estimated_cost or total
            lines = [{"label": t("eposta.dekont.servis_ucreti", dil), "detail": "", "amount": _money(total)}]
        if manual is not None:
            # Elden ödeme: yöneticinin girdiği tutar ödenmiştir; onarım tutarından farkı ayrı satırda gösterilir.
            if total and total > 0 and manual.amount != total:
                diff = manual.amount - total
                lines.append({"label": t("eposta.dekont.indirim" if diff < 0 else "eposta.dekont.ek_tutar", dil),
                              "detail": "", "amount": ("−" if diff < 0 else "") + _money(abs(diff))})
            elif not total or total <= 0:
                lines = [{"label": t("eposta.dekont.servis_ucreti", dil), "detail": "", "amount": _money(manual.amount)}]
            total = manual.amount
        context = {
            "name": _musteri_adi(device, dil), "tracking_id": device.tracking_id, "device_label": _cihaz_etiketi(device),
            "issue_title": device.issue_title, "paid_at": timezone.localtime(timezone.now()),
            "lines": lines, "total": _money(total),
            "login_url": f"{settings.SITE_URL}{reverse('core:customer_login')}",
            "payment": getattr(device, "_payment_attempt", None),   # online ödemede işlem no, kart, fatura bilgisi
            "manual_payment": manual,                                # elden ödemede yöntem
            "manual_method": manual.get_method_display() if manual is not None else "",
        }
    return _eposta(dil, M("eposta.dekont.konu", kod=device.tracking_id), "payment_receipt", context, recipient,
                   f"Ödeme dökümü e-postası gönderilemedi: {recipient} ({device.tracking_id})")


def send_status_update_email(device, title, old_status, lines=(), url="", action_label="", reminder=False):
    """Cihazın her durum değişikliğinde müşteriye bilgilendirme e-postası (yeni/önceki durum + ayrıntılar + bağlantı).

    Alıcı: müşteri hesabının e-postası, yoksa kayıttaki müşteri e-postası. Adres yoksa sessizce atlanır;
    gönderim hatası kaydı asla bozmaz (loglanır, False döner). title / lines / action_label düz metin ya da
    i18n.M olabilir: e-posta müşterinin dilinde yazılır. reminder=True: bekleyen kayıt hatırlatması (core/reminders.py);
    giriş cümlesi «durum güncellendi» yerine hatırlatma olur, durum satırı «Yeni durum» yerine «Durum» yazar."""
    from django.utils import translation

    from .i18n import M, cevir
    from .models import Device
    recipient = ((device.customer.email if device.customer_id else "") or device.customer_email or "").strip()
    if not recipient:
        return False
    dil = _alici_dili(device=device)
    is_payment = "/odeme/" in (url or "")
    with translation.override(dil):
        title = cevir(title, dil)
        context = {
            "name": _musteri_adi(device, dil), "title": title, "tracking_id": device.tracking_id,
            "device_label": _cihaz_etiketi(device), "issue_title": device.issue_title,
            "status_label": device.get_status_display(), "reminder": reminder,
            "old_status_label": str(dict(Device.Status.choices).get(old_status, "")) if old_status else "",
            "lines": [x for x in (cevir(line, dil) for line in lines) if x],
            "action_url": f"{settings.SITE_URL}{url}" if url else f"{settings.SITE_URL}{reverse('core:customer_login')}",
            "action_label": cevir(action_label, dil) if action_label else cevir(
                M("eposta.durum.odeme_yap" if is_payment else "eposta.durum.kaydi_gor"), dil),
        }
    return _eposta(dil, M("eposta.durum.konu", baslik=title, kod=device.tracking_id), "status_update", context,
                   recipient, f"Durum bilgilendirme e-postası gönderilemedi: {recipient} ({device.tracking_id})")


def send_contact_reply_email(recipient, subject, body, quote_title, quote, footer):
    """«Bize ulaşın» mesajına admin cevabı: diğer FIXLAB e-postalarıyla aynı düzen (metin + HTML şablon).
    Metinler gönderenin dilinde hazır gelir. Gönderim hatası loglanır, False döner."""
    context = {"body": body, "quote_title": quote_title, "quote": quote, "footer": footer,
               "site_url": settings.SITE_URL, "company": settings.COMPANY_NAME}
    text = render_to_string("core/email/contact_reply.txt", context)
    html = render_to_string("core/email/contact_reply.html", context)
    try:
        sent = send_mail(subject, text, settings.DEFAULT_FROM_EMAIL, [recipient], html_message=html, fail_silently=False)
        return sent > 0
    except Exception:
        logger.exception("İletişim cevabı e-postası gönderilemedi: %s", recipient)
        return False


def link_guest_devices(user, request=None):
    """Hesapsız açılmış servis kayıtlarını (ör. servis kabulünde, müşterinin henüz hesabı yokken) aynı e-postayla
    açılan müşteri hesabına bağlar. Yalnızca e-postası doğrulanmış, aktif müşteri hesapları için çalışır;
    başka bir hesaba bağlı kayıtlara dokunmaz. Bağlanan kayıt sayısını döndürür."""
    from .models import Device
    email = (getattr(user, "email", "") or "").strip()
    if not (email and user.pk and user.is_active and user.role == User.Role.CUSTOMER and user.email_verified):
        return 0
    try:
        qs = Device.objects.filter(customer__isnull=True, customer_email__iexact=email)
        codes = list(qs.values_list("tracking_id", flat=True))
        if not codes:
            return 0
        # update(): sinyal tetiklenmez, yani bağlama işlemi müşteriye «durum değişti» bildirimi/e-postası üretmez.
        linked = qs.update(customer=user)
    except Exception:  # pragma: no cover  - bağlama hatası giriş/doğrulama akışını bozmaz
        logger.exception("Hesapsız kayıtlar hesaba bağlanamadı: %s", email)
        return 0
    log_action(AuditLog.Action.UPDATE, user=user, request=request, target=user,
               description=f"Hesapsız servis kayıtları müşteri hesabına bağlandı: {', '.join(codes)}")
    return linked


def send_verification_code_email(user, code, minutes):
    from .i18n import M
    return _eposta(_alici_dili(user=user), M("eposta.dogrulama.konu"), "verify_code",
                   {"user": user, "code": code, "minutes": minutes}, user.email,
                   f"E-posta doğrulama kodu gönderilemedi: {user.email}")


def send_reset_code_email(user, code, minutes):
    from .i18n import M
    return _eposta(_alici_dili(user=user), M("eposta.sifirlama.konu"), "reset_code",
                   {"user": user, "code": code, "minutes": minutes}, user.email,
                   f"Şifre sıfırlama kodu e-postası gönderilemedi: {user.email}")