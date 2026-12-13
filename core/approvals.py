"""Admin bildirim panelindeki Onayla / Reddet işlemleri (parça ve izin talepleri)."""
from django.db import transaction
from django.utils import timezone

from .models import AuditLog, DevicePartUsage, Notification, PartRequest, StockRequest, TechnicianLeave
from .notifications import notify, notify_admins
from .stock import StockError, use_stock
from .utils import log_action
from django.urls import reverse
from .i18n import J, M, t


@transaction.atomic
def decide_part_request(part_request, admin, approve, request=None):
    pr = (PartRequest.objects.select_for_update().select_related("part", "device", "technician")
          .get(pk=part_request.pk))
    if pr.status != PartRequest.Status.PENDING:
        raise StockError(t("stok.hata.bu_talep_daha_once_sonuclandirilmis"))
    label = M("bildirim.parca_talebi.etiket", kod=pr.device.tracking_id, parca=pr.part.name, adet=pr.quantity)
    if approve and pr.device.is_paid:
        # Ödeme alındıktan sonra eklenen parça tutarı ödenenden farklı yapar (teknisyen ekranındaki kilitle aynı kural).
        raise StockError(t("kargo.hata.odemesi_alinmis_kayda_parca_eklenemez"))
    if approve:
        # Talebi yapan teknisyen adına stoktan düşülür; cihazın parça maliyeti güncellenir.
        use_stock(pr.part, pr.quantity, pr.device, pr.technician, note="Parça talebi onaylandı",
                  request=request, notify_admins_flag=False)
        DevicePartUsage.objects.create(device=pr.device, part=pr.part, quantity=pr.quantity, added_by=pr.technician)
        pr.device.recalculate_parts_cost()
    pr.status = PartRequest.Status.APPROVED if approve else PartRequest.Status.REJECTED
    pr.reviewed_by = admin
    pr.reviewed_at = timezone.now()
    pr.save(update_fields=["status", "reviewed_by", "reviewed_at"])
    notify(pr.technician, M("bildirim.parca_talebi.onaylandi" if approve else "bildirim.parca_talebi.reddedildi"), label,
           url=reverse("core:technician_dashboard"))
    log_action(AuditLog.Action.STOCK_CHANGE, user=admin, request=request, target=pr,
               description=f"Parça talebi {'onaylandı' if approve else 'reddedildi'}: {label.cevir('tr')}")
    return pr


@transaction.atomic
def decide_leave(leave, admin, approve, request=None):
    lv = TechnicianLeave.objects.select_for_update().select_related("technician").get(pk=leave.pk)
    if lv.status != TechnicianLeave.Status.PENDING:
        raise StockError(t("stok.hata.bu_talep_daha_once_sonuclandirilmis"))
    lv.status = TechnicianLeave.Status.APPROVED if approve else TechnicianLeave.Status.REJECTED
    lv.reviewed_by = admin
    lv.reviewed_at = timezone.now()
    lv.save(update_fields=["status", "reviewed_by", "reviewed_at"])
    span = f"{lv.start_date:%d.%m.%Y} – {lv.end_date:%d.%m.%Y}"
    notify(lv.technician, M("bildirim.izin_talebi.onaylandi" if approve else "bildirim.izin_talebi.reddedildi"), span,
           url=reverse("core:technician_dashboard"))
    log_action(AuditLog.Action.LEAVE, user=admin, request=request, target=lv,
               description=f"İzin talebi {'onaylandı' if approve else 'reddedildi'}: {lv.technician.display_name} ({span})")
    return lv


# --- Teknisyen Stok Depo › Yeni parça talebi -------------------------------------------
@transaction.atomic
def create_stock_request(technician, part_name, quantity, note="", request=None):
    """Teknisyen serbest parça talebi açar; yöneticilere «Parça talebi» bildirimi (Onayla / Reddet) gider."""
    req = StockRequest.objects.create(technician=technician, part_name=part_name, quantity=quantity, note=note)
    body = J("", M("bildirim.stok_talebi.metin", kod=req.code, parca=part_name, adet=quantity),
             M("bildirim.ortak.not_ek", not_=note) if note else "")
    notify_admins(technician.display_name, body, url=reverse("core:notifications_list"),
                  kind=Notification.Kind.PART_REQUEST, actor=technician, stock_request=req)
    log_action(AuditLog.Action.STOCK_CHANGE, user=technician, request=request, target=req,
               description=f"Parça talebi oluşturuldu: {req.code} {part_name} x{quantity}")
    return req


@transaction.atomic
def decide_stock_request(stock_request, admin, approve, request=None):
    """Yönetici talebi onaylar / reddeder. Depoya stok girişi YAPMAZ (girişi yönetici Stok Depo'dan ayrıca yapar)."""
    req = StockRequest.objects.select_for_update().select_related("technician").get(pk=stock_request.pk)
    if req.status != StockRequest.Status.PENDING:
        raise StockError(t("stok.hata.bu_talep_daha_once_sonuclandirilmis"))
    req.status = StockRequest.Status.APPROVED if approve else StockRequest.Status.REJECTED
    req.reviewed_by = admin
    req.reviewed_at = timezone.now()
    req.save(update_fields=["status", "reviewed_by", "reviewed_at"])
    label = M("bildirim.parca_talebi.etiket", kod=req.code, parca=req.part_name, adet=req.quantity)
    notify(req.technician, M("bildirim.parca_talebi.onaylandi" if approve else "bildirim.parca_talebi.reddedildi"), label,
           url=reverse("core:technician_stock"))
    log_action(AuditLog.Action.STOCK_CHANGE, user=admin, request=request, target=req,
               description=f"Parça talebi {'onaylandı' if approve else 'reddedildi'}: {label.cevir('tr')}")
    return req
