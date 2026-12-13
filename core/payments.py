"""Online ödeme (SİMÜLASYON). Gerçek tahsilat yapılmaz; bir ödeme sağlayıcısı bağlanana kadar akışın tamamını
(kart → 3D doğrulama kodu → sonuç → dekont + bildirimler) gerçeğe yakın şekilde işletir.

Güvenlik: kart numarası ve CVV hiçbir yerde saklanmaz; yalnızca son 4 hane ve kart türü kaydedilir.
Doğrulama kodu e-postayla gönderilir, kendisi değil yalnızca imzalı özeti (HMAC) tutulur.
Test kartı 4000 0000 0000 0002, doğru kod girilse bile «banka reddetti» sonucu verir.
"""
import secrets
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac

from .models import AuditLog, Device, PaymentAttempt
from .utils import log_action, mask_email

import logging
from .i18n import t

logger = logging.getLogger(__name__)

OTP_MINUTES = 3
OTP_MAX_ATTEMPTS = 3
OTP_MAX_SENDS = 3
OTP_RESEND_COOLDOWN = 30          # saniye
DECLINE_TEST_CARD = "4000000000000002"
VAT_RATE = Decimal("0.20")


class PaymentError(Exception):
    """Kullanıcıya gösterilebilir ödeme hatası."""


# --- Tutar --------------------------------------------------------------------------------
# Ödeme alınabilen (müşteriye dönüş bekleyen) son aşamalar: onarım bitti ya da cihaz onarılamadı.
PAYABLE_STATUSES = (Device.Status.READY, Device.Status.UNREPAIRABLE)


def payable_amount(device):
    """Ödenecek tutar (KDV dahil): işçilik + parça + ek kalemler; yoksa tahmini ücret. Belirlenmemişse 0.
    Onarılamayan cihazda yalnızca teknisyenin girdiği inceleme ücreti (ve kullanılan parça) istenir, tahmini ücret değil."""
    if device.total_cost and device.total_cost > 0:
        return device.total_cost
    if device.status == Device.Status.UNREPAIRABLE:
        return Decimal("0")
    return device.estimated_cost or Decimal("0")


def needs_payment(device):
    """Cihaz müşteriye dönmeden önce ödeme alınması gerekiyor mu? Onarılan (teslime hazır) cihaz ödeme alınmadan
    çıkmaz; onarılamayan cihaz yalnızca inceleme ücreti girildiyse ödeme bekler, yoksa ücretsiz iade edilir."""
    if device.is_paid:
        return False
    if device.status == Device.Status.UNREPAIRABLE:
        return payable_amount(device) > 0
    return True


def amount_lines(device):
    """Ödeme ekranı / dekont kalemleri: kullanılan parçalar + işçilik (yoksa tek satır servis bedeli)."""
    lines = [{"label": u.part.name, "detail": t("odeme.mesaj.adet", adet=u.quantity), "amount": u.line_total}
             for u in device.part_usages.select_related("part").order_by("added_at", "id")]
    if device.labor_cost:
        lines.append({"label": t("odeme.mesaj.onarim_ve_test_isciligi"), "detail": "", "amount": device.labor_cost})
    lines += [{"label": c.label, "detail": "", "amount": c.amount} for c in device.charges.all()]
    if not lines or not (device.total_cost and device.total_cost > 0):
        lines = [{"label": t("odeme.mesaj.servis_bedeli"), "detail": "", "amount": payable_amount(device)}]
    return lines


def vat_share(amount):
    """KDV dahil tutardaki KDV payı (%20)."""
    return (amount - amount / (1 + VAT_RATE)).quantize(Decimal("0.01"))


def payment_block_reason(device):
    """Ödeme şu an yapılamıyorsa nedeni; yapılabiliyorsa boş metin."""
    if device.is_paid:
        return t("odeme.mesaj.bu_kaydin_odemesi_zaten_alindi")
    if not device.is_cargo:
        return t("odeme.mesaj.elden_teslim_sectiginiz_icin_odemeyi")
    if device.status not in PAYABLE_STATUSES:
        return t("odeme.mesaj.online_odeme_onarim_tamamlanip_cihaz")
    if payable_amount(device) <= 0:
        return t("odeme.mesaj.servis_bedeli_henuz_belirlenmedi_belirle")
    return ""


# --- Kart -----------------------------------------------------------------------------------
def luhn_ok(number):
    total, alt = 0, False
    for ch in reversed(number):
        d = int(ch)
        if alt:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
        alt = not alt
    return total % 10 == 0


def card_brand(number):
    if number.startswith("4"):
        return "Visa"
    if number[:2] in {"51", "52", "53", "54", "55"} or 2221 <= int(number[:4] or 0) <= 2720:
        return "Mastercard"
    if number[:2] in {"34", "37"}:
        return "American Express"
    if number.startswith("9792"):
        return "Troy"
    return "Kart"


# --- Doğrulama kodu ----------------------------------------------------------------------------
def _otp_hash(attempt, code):
    return salted_hmac("fixlab.payment-otp", f"{attempt.pk}:{code}").hexdigest()


def _send_code(attempt):
    code = f"{secrets.randbelow(10 ** 6):06d}"
    attempt.otp_hash = _otp_hash(attempt, code)
    attempt.otp_expires_at = timezone.now() + timedelta(minutes=OTP_MINUTES)
    attempt.otp_sent_at = timezone.now()
    attempt.otp_sends += 1
    attempt.otp_attempts = 0
    attempt.save(update_fields=["otp_hash", "otp_expires_at", "otp_sent_at", "otp_sends", "otp_attempts"])
    from django.template.defaultfilters import floatformat
    from django.utils import translation

    from .i18n import M, kullanici_dili
    from .utils import _eposta
    dil = kullanici_dili(attempt.customer)
    with translation.override(dil):   # tutar müşterinin dilinin sayı biçiminde (1.250,00 / 1,250.00)
        amount_label = floatformat(attempt.amount, "2g")
    context = {"name": attempt.customer.display_name, "code": code, "minutes": OTP_MINUTES, "amount_label": amount_label,
               "tracking_id": attempt.device.tracking_id, "last4": attempt.card_last4}
    return _eposta(dil, M("eposta.odeme_kodu.konu"), "payment_code", context, attempt.customer.email,
                   f"Ödeme doğrulama kodu gönderilemedi (deneme {attempt.pk})")


@transaction.atomic
def start_payment(device, customer, data, request=None):
    """Kart + fatura bilgileriyle ödeme denemesi açar ve doğrulama kodunu e-postayla yollar."""
    reason = payment_block_reason(device)
    if reason:
        raise PaymentError(reason)
    # Önceki yarım kalmış denemeler kapatılır (aynı anda tek açık deneme).
    PaymentAttempt.objects.filter(device=device, status=PaymentAttempt.Status.PENDING).update(
        status=PaymentAttempt.Status.CANCELLED, completed_at=timezone.now())
    number = data["card_number"]
    attempt = PaymentAttempt.objects.create(
        device=device, customer=customer, amount=payable_amount(device),
        holder_name=data["holder_name"], card_last4=number[-4:], card_brand=card_brand(number),
        billing_name=data["billing_name"], billing_phone=data["billing_phone"], billing_address=data["billing_address"],
        simulate_decline=(number == DECLINE_TEST_CARD))
    sent = _send_code(attempt)
    log_action(AuditLog.Action.OTHER, user=customer, request=request, target=device,
               description=f"Online ödeme başlatıldı: {device.tracking_id} · {attempt.card_brand} **** {attempt.card_last4}")
    return attempt, sent


def resend_code(attempt):
    if attempt.status != PaymentAttempt.Status.PENDING:
        raise PaymentError(t("odeme.mesaj.bu_odeme_islemi_artik_acik"))
    if attempt.otp_sends >= OTP_MAX_SENDS:
        raise PaymentError(t("odeme.mesaj.yeniden_kod_gonderme_hakkiniz_doldu"))
    if attempt.otp_sent_at and (timezone.now() - attempt.otp_sent_at).total_seconds() < OTP_RESEND_COOLDOWN:
        raise PaymentError(t("odeme.mesaj.yeni_kod_istemek_icin_saniye", OTP_RESEND_COOLDOWN=OTP_RESEND_COOLDOWN))
    return _send_code(attempt)


def cancel(attempt):
    if attempt.status == PaymentAttempt.Status.PENDING:
        attempt.status = PaymentAttempt.Status.CANCELLED
        attempt.completed_at = timezone.now()
        attempt.save(update_fields=["status", "completed_at"])


def _fail(attempt, reason):
    attempt.status = PaymentAttempt.Status.FAILED
    attempt.failure_reason = reason
    attempt.completed_at = timezone.now()
    attempt.save(update_fields=["status", "failure_reason", "completed_at"])
    return attempt


def verify(attempt, code, request=None):
    """Kodu doğrular. Dönüş: ('ok'|'wrong'|'failed', mesaj). Başarıda cihaz «ödendi» olur:
    dekont e-postası + yönetici/teknisyen bildirimi cihaz kaydı sinyalinden gider."""
    with transaction.atomic():
        attempt = PaymentAttempt.objects.select_for_update().select_related("device", "customer").get(pk=attempt.pk)
        if attempt.status != PaymentAttempt.Status.PENDING:
            raise PaymentError(t("odeme.mesaj.bu_odeme_islemi_artik_acik"))
        if timezone.now() > attempt.otp_expires_at:
            _fail(attempt, "Doğrulama kodunun süresi doldu.")
            return "failed", attempt.failure_reason
        code = (code or "").strip()
        if not (len(code) == 6 and code.isdigit() and constant_time_compare(attempt.otp_hash, _otp_hash(attempt, code))):
            attempt.otp_attempts += 1
            attempt.save(update_fields=["otp_attempts"])
            left = OTP_MAX_ATTEMPTS - attempt.otp_attempts
            if left <= 0:
                _fail(attempt, "Doğrulama kodu üst üste hatalı girildi.")
                return "failed", attempt.failure_reason
            return "wrong", t("odeme.mesaj.kod_hatali_deneme_hakkiniz_kaldi", left=left)
        if attempt.simulate_decline:
            _fail(attempt, "Banka ödemeyi onaylamadı (test kartı).")
            return "failed", attempt.failure_reason
        device = Device.objects.select_for_update().get(pk=attempt.device_id)
        if device.is_paid or payment_block_reason(device):
            _fail(attempt, payment_block_reason(device) or "Bu kaydın ödemesi zaten alındı.")
            return "failed", attempt.failure_reason
        if attempt.amount != payable_amount(device):
            # Kod beklenirken servis ücreti değişti: eski tutar çekilmez, müşteri yeni tutarla yeniden başlatır.
            _fail(attempt, t("odeme.mesaj.tutar_degisti_yeniden_baslatin"))
            return "failed", attempt.failure_reason
        attempt.status = PaymentAttempt.Status.SUCCEEDED
        attempt.completed_at = timezone.now()
        attempt.reference = f"FXP-{timezone.localtime():%y%m%d}-{attempt.pk:05d}"
        attempt.save(update_fields=["status", "completed_at", "reference"])
        device.is_paid = True
        device._actor = attempt.customer
        device._payment_attempt = attempt        # dekont e-postasına işlem ayrıntıları eklenir
        device.save()
    log_action(AuditLog.Action.UPDATE, user=attempt.customer, request=request, target=device,
               description=f"Online ödeme alındı (simülasyon): {device.tracking_id} · {attempt.reference}")
    return "ok", ""


def masked_email(user):
    return mask_email(user.email)


# --- Elden ödeme (serviste nakit / POS / havale) -----------------------------------------------
MANUAL_NOTE_MAX = 200


def parse_manual_amount(raw):
    """«1.250,50», «1.250», «1250.50», «1250» -> Decimal. Geçersizse PaymentError.

    Virgül varsa Türkçe yazım (nokta binlik, virgül ondalık). Yalnızca nokta varsa: her noktadan sonra tam üç rakam
    geliyorsa binlik ayraçtır («1.250» = 1250, «12.500.000»), değilse ondalık («1250.50», «99.9»)."""
    import re
    from decimal import InvalidOperation
    from .cargo import FEE_MAX
    text = (raw or "").strip().replace(" ", "").replace("\u00a0", "").replace("₺", "")
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", text):
        text = text.replace(".", "")
    try:
        value = Decimal(text).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        raise PaymentError(t("odeme.elden.hata_tutar"))
    if not value.is_finite() or value <= 0:
        raise PaymentError(t("odeme.elden.hata_tutar"))
    if value >= FEE_MAX:
        raise PaymentError(t("odeme.elden.hata_ust_sinir", ust_sinir=f"{FEE_MAX:,.0f}".replace(",", ".")))
    return value


def manual_payment_block_reason(device):
    """Elden ödeme şu an kaydedilemiyorsa nedeni; kaydedilebiliyorsa boş metin."""
    if device.is_paid:
        return t("odeme.mesaj.bu_kaydin_odemesi_zaten_alindi")
    if device.status == Device.Status.CANCELLED:
        return t("odeme.elden.hata_iptal")
    if device.awaiting_arrival:
        return t("odeme.elden.hata_servise_ulasmadi")
    return ""


def record_manual_payment(device, user, raw_amount, method, note="", request=None):
    """Yönetici «Ödeme alındı»: tutar kaydedilir, cihaz «Ödendi» olur. Sinyal: müşteriye «Ödemeniz alındı» bildirimi,
    ödeme dökümü e-postası, yönetici + teknisyene «Ödeme alındı» bildirimi (online ödemeyle aynı)."""
    from .models import ManualPayment
    amount = parse_manual_amount(raw_amount)
    if method not in ManualPayment.Method.values:
        raise PaymentError(t("odeme.elden.hata_yontem"))
    note = " ".join((note or "").split())[:MANUAL_NOTE_MAX]
    with transaction.atomic():
        device = Device.objects.select_for_update().get(pk=device.pk)
        reason = manual_payment_block_reason(device)
        if reason:
            raise PaymentError(reason)
        payment = ManualPayment.objects.create(device=device, amount=amount, method=method, note=note,
                                               received_by=user)
        device.is_paid = True
        device._actor = user
        device._manual_payment = payment   # bildirim + dekont girilen tutarı gösterir
        device.save()
    from .templatetags.fixlab_tags import money
    expected = payable_amount(device)
    diff = f" (onarım tutarı {money(expected)} ₺)" if expected and expected != amount else ""
    log_action(AuditLog.Action.UPDATE, user=user, request=request, target=device,
               description=f"Elden ödeme alındı: {device.tracking_id} · {money(amount)} ₺ · "
                           f"{payment.get_method_display()}{diff}")
    return payment


MANUAL_UNDO_LOCKED = (Device.Status.RETURN_SHIPPING, Device.Status.DELIVERED)


def cancel_manual_payment(payment, user, request=None):
    """Yanlış girilen elden ödemeyi geri alır: kayıt silinir, cihaz yeniden «Ödenmedi» olur.
    Müşteriye bildirim gitmez (signals: ödendi → ödenmedi değişikliği bildirim üretmez)."""
    with transaction.atomic():
        device = Device.objects.select_for_update().get(pk=payment.device_id)
        if device.status in MANUAL_UNDO_LOCKED:
            # Cihaz müşteriye gitti: ödeme geri alınırsa kayıt «teslim edildi ama ödenmedi» kalırdı.
            raise PaymentError(t("odeme.elden.hata_teslim_edildi"))
        amount, method = payment.amount, payment.get_method_display()
        payment.delete()
        online = device.payment_attempts.filter(status=PaymentAttempt.Status.SUCCEEDED).exists()
        if device.is_paid and not online and not device.manual_payments.exists():
            device.is_paid = False
            device._actor = user
            device.save()
    from .templatetags.fixlab_tags import money
    log_action(AuditLog.Action.UPDATE, user=user, request=request, target=device,
               description=f"Elden ödeme geri alındı: {device.tracking_id} · {money(amount)} ₺ · {method}")
    return device
