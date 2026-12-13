"""Bekleyen kayıt hatırlatması: uzun süre aynı aşamada takılan kayıtlar için müşteriye ve personele haber verir.

settings.STALE_REMINDER_DAYS (varsayılan 3) gün boyunca ilerlemeyen kayıtlar:

=============  ==========================================================  ===================  ====================
Tür            Ne zaman                                                    Müşteri              Personel
=============  ==========================================================  ===================  ====================
approval       Teknisyen onay istedi, müşteri karar vermedi                e-posta + bildirim   admin + teknisyen
payment        Onarım bitti / onarılamadı, ödeme alınmadı                  e-posta + bildirim   admin + teknisyen
arrival        Ön kayıt açıldı, cihaz servise gönderilmedi / getirilmedi   e-posta + bildirim   admin (+ teknisyen)
shipping       Ödeme alındı (ya da ücretsiz iade), geri kargoya verilmedi  —                    admin + teknisyen
pickup         Serviste teslime hazır, müşteri gelip almadı                e-posta + bildirim   admin + teknisyen
=============  ==========================================================  ===================  ====================

«shipping» servisin kendi gecikmesidir; müşteriye «gecikiyoruz» hatırlatması gönderilmez, yalnızca personel uyarılır.

Her bekleme için yalnızca bir kez gönderilir (StaleReminder: cihaz + tür + beklemenin başladığı an). Kayıt aşama
değiştirip yeniden takılırsa yeni bir bekleme başlar. STALE_REMINDER_MAX_AGE_DAYS'ten eski (terk edilmiş) beklemeler
atlanır. Kontrol, site kullanılırken saatte en fazla bir kez arka planda yapılır (HatirlatmaMiddleware);
`python manage.py hatirlatma_gonder` ile elle de çalıştırılabilir.
"""
import logging
import threading
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.db import IntegrityError, connection, transaction
from django.db.models import Max
from django.urls import reverse
from django.utils import timezone

from .i18n import J, M
from .models import (Device, DeviceApproval, DeviceStatusHistory, ManualPayment, Notification, PaymentAttempt,
                     StaleReminder, User)
from .notifications import admin_users, customer_cargo_url, customer_device_url, notify, technician_device_url
from .payments import PAYABLE_STATUSES, needs_payment, payable_amount
from .templatetags.fixlab_tags import money as money_text

logger = logging.getLogger(__name__)

S = Device.Status
K = StaleReminder.Kind
ARRIVAL_STATUSES = (S.PRE_REGISTERED, S.AWAITING_CARGO)


@dataclass
class Bekleme:
    device: Device
    kind: str
    since: object  # datetime
    approval: DeviceApproval = None

    @property
    def gun(self):
        return max((timezone.now() - self.since).days, 0)


# ------------------------------------------------------------------ bekleyenleri bulma
def _status_since(devices):
    """Her cihazın şu anki durumuna geçtiği an (durum geçmişindeki son kayıt; yoksa kabul tarihi)."""
    ids = [d.pk for d in devices]
    rows = (DeviceStatusHistory.objects.filter(device_id__in=ids).values("device_id", "new_status")
            .annotate(son=Max("created_at")))
    by = {(r["device_id"], r["new_status"]): r["son"] for r in rows}
    return {d.pk: by.get((d.pk, d.status)) or d.received_at for d in devices}


def _paid_at(devices):
    """Ödemenin alındığı an (elden ödeme ya da başarılı online ödeme; ikisi de varsa sonraki)."""
    ids = [d.pk for d in devices]
    paid = {}
    for r in ManualPayment.objects.filter(device_id__in=ids).values("device_id").annotate(son=Max("received_at")):
        paid[r["device_id"]] = r["son"]
    for r in (PaymentAttempt.objects.filter(device_id__in=ids, status=PaymentAttempt.Status.SUCCEEDED)
              .values("device_id").annotate(son=Max("completed_at"))):
        if r["son"] and (r["device_id"] not in paid or r["son"] > paid[r["device_id"]]):
            paid[r["device_id"]] = r["son"]
    return paid


def bekleyenler(now=None):
    """Hatırlatma zamanı gelmiş beklemeler (daha önce hatırlatılanlar dahil; ayıklama gonder()'de yapılır)."""
    now = now or timezone.now()
    sinir = now - timedelta(days=settings.STALE_REMINDER_DAYS)
    en_eski = now - timedelta(days=settings.STALE_REMINDER_MAX_AGE_DAYS)
    sonuc = []

    # 1) Müşteri onayı: bekleyen onay talebi
    for a in (DeviceApproval.objects.filter(status=DeviceApproval.Status.PENDING, requested_at__lte=sinir,
                                            requested_at__gte=en_eski, device__status=S.WAITING_APPROVAL)
              .select_related("device", "device__customer", "device__technician")):
        sonuc.append(Bekleme(a.device, K.APPROVAL, a.requested_at, approval=a))

    # 2) Ödeme / geri kargo / teslim alma, 3) cihaz servise ulaşmadı: aşamaya geçiş anından itibaren
    devices = list(Device.objects.filter(status__in=PAYABLE_STATUSES + ARRIVAL_STATUSES)
                   .select_related("customer", "technician"))
    since = _status_since(devices)
    paid_at = _paid_at([d for d in devices if d.is_paid])
    for d in devices:
        start = since[d.pk]
        if d.status in ARRIVAL_STATUSES:
            kind = K.ARRIVAL
        elif needs_payment(d):
            kind = K.PAYMENT
        else:
            # Ödeme sonradan alındıysa bekleme ödeme anından başlar (müşteri dün ödediyse servis 3 gündür beklemiyor)
            if d.pk in paid_at and paid_at[d.pk] > start:
                start = paid_at[d.pk]
            kind = K.SHIPPING if d.is_cargo else K.PICKUP
        if en_eski <= start <= sinir:
            sonuc.append(Bekleme(d, kind, start))
    return sonuc


# ------------------------------------------------------------------ mesajlar
def _etiket(device):
    return f"{device.tracking_id} · {device.title}"


def _musteri_mesaji(b):
    """(başlık, satırlar, bildirim bağlantısı, e-posta bağlantısı, e-posta düğmesi) ya da müşteriye gitmiyorsa None."""
    d, gun = b.device, b.gun
    if b.kind == K.APPROVAL:
        from .cargo import approval_url
        return (M("bildirim.hatirlatma.onay.baslik"),
                [M("bildirim.hatirlatma.onay.metin", gun=gun), M("bildirim.onay.aciklama", metin=b.approval.message)],
                customer_device_url(d) + "#onay", approval_url(b.approval), M("bildirim.onay.dugme"))
    if b.kind == K.PAYMENT:
        lines = [M("bildirim.hatirlatma.odeme.metin", gun=gun, tutar=money_text(payable_amount(d)))]
        if d.is_cargo and d.customer_id:
            url = reverse("core:customer_payment", args=[d.tracking_id])
            lines.append(M("bildirim.hatirlatma.odeme.online"))
        else:
            url = customer_device_url(d)
            lines.append(M("bildirim.hatirlatma.odeme.kargo_hesapsiz" if d.is_cargo else "bildirim.hatirlatma.odeme.serviste"))
        return M("bildirim.hatirlatma.odeme.baslik"), lines, url, url, ""
    if b.kind == K.ARRIVAL:
        url = customer_cargo_url(d) if (d.is_cargo and d.customer_id) else customer_device_url(d)
        line = M("bildirim.hatirlatma.ulasmadi.kargo" if d.is_cargo else "bildirim.hatirlatma.ulasmadi.elden", gun=gun)
        return M("bildirim.hatirlatma.ulasmadi.baslik"), [line], url, url, ""
    if b.kind == K.PICKUP:
        url = customer_device_url(d)
        return M("bildirim.hatirlatma.teslim_alma.baslik"), [M("bildirim.hatirlatma.teslim_alma.metin", gun=gun)], url, url, ""
    return None  # SHIPPING: servisin gecikmesi, müşteriye hatırlatma gitmez


PERSONEL_BASLIK = {
    K.APPROVAL: "bildirim.hatirlatma.personel.onay", K.PAYMENT: "bildirim.hatirlatma.personel.odeme",
    K.ARRIVAL: "bildirim.hatirlatma.personel.ulasmadi", K.SHIPPING: "bildirim.hatirlatma.personel.kargolama",
    K.PICKUP: "bildirim.hatirlatma.personel.teslim_alma",
}


def _personeli_uyar(b, musteriye_gitti):
    d = b.device
    body = J(" · ", _etiket(d), M("bildirim.hatirlatma.personel.metin", gun=b.gun),
             M("bildirim.hatirlatma.personel.musteriye_hatirlatildi") if musteriye_gitti else "")
    title = M(PERSONEL_BASLIK[b.kind])
    kw = {"device": d, "kind": Notification.Kind.DELAY}
    admin_url = (reverse("core:admin_cargo_devices") if b.kind == K.SHIPPING
                 else reverse("core:admin_device_detail", args=[d.pk]))
    notify(list(admin_users()), title, body, admin_url, **kw)
    tech = d.technician
    if tech is not None and tech.is_active and tech.role == User.Role.TECHNICIAN:
        tech_url = reverse("core:technician_cargo") if b.kind == K.SHIPPING else technician_device_url(d)
        notify(tech, title, body, tech_url, **kw)


def _musteriyi_uyar(b):
    from .utils import send_status_update_email
    mesaj = _musteri_mesaji(b)
    if mesaj is None:
        return False
    title, lines, notif_url, mail_url, action = mesaj
    d = b.device
    gitti = False
    if d.customer_id and d.customer.is_active:
        notify(d.customer, title, J(" · ", _etiket(d), *lines), url=notif_url, device=d)
        gitti = True
    if send_status_update_email(d, title, "", lines, mail_url, action_label=action, reminder=True):
        gitti = True
    return gitti


# ------------------------------------------------------------------ gönderim
def gonder(now=None):
    """Zamanı gelmiş, daha önce hatırlatılmamış beklemeler için hatırlatma gönderir; gönderilenleri döndürür."""
    gonderilen = []
    for b in bekleyenler(now):
        try:
            with transaction.atomic():
                # Önce kayıt: aynı anda iki işlem çalışsa bile benzersizlik kısıtı ikinci gönderimi engeller
                _, yeni = StaleReminder.objects.get_or_create(device=b.device, kind=b.kind, since=b.since)
        except IntegrityError:
            continue
        if not yeni:
            continue
        try:
            musteriye_gitti = _musteriyi_uyar(b)
            _personeli_uyar(b, musteriye_gitti)
            gonderilen.append(b)
        except Exception:  # pragma: no cover - bir kaydın hatası diğerlerini engellemesin
            logger.exception("Hatırlatma gönderilemedi: %s (%s)", b.device.tracking_id, b.kind)
    return gonderilen


def _arka_planda():
    try:
        gonder()
    except Exception:  # pragma: no cover
        logger.exception("Bekleyen kayıt hatırlatmaları kontrol edilemedi")
    finally:
        connection.close()


def saatlik_kontrol():
    """HatirlatmaMiddleware çağırır: saatte en fazla bir kez arka planda gonder() çalıştırır (istek beklemez)."""
    anahtar = f"bekleyen_hatirlatma:{timezone.now():%Y%m%d%H}"
    try:
        if not cache.add(anahtar, 1, 60 * 70):
            return False
    except Exception:  # pragma: no cover - önbellek hatası sayfayı bozmasın
        return False
    threading.Thread(target=_arka_planda, name="fixlab-hatirlatma", daemon=True).start()
    return True
