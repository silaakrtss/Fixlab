import functools
from datetime import timedelta

from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.db import transaction
from django.db.models.signals import post_save, pre_save
from django.utils import timezone
from django.dispatch import receiver
from django.urls import reverse

from .i18n import CEREZ, J, M, cevir, gecerli_dil
from .models import (AuditLog, Device, DeviceStatusHistory, Notification, PartRequest, StockMovement, StockPart,
                     TechnicianLeave, User)
from .notifications import customer_cargo_url, customer_device_url, notify, notify_admins, notify_device_staff
from .staffing import business_days as _business_days, open_job_count
from .templatetags.fixlab_tags import money as money_text
from .utils import (link_guest_devices, log_action, send_device_registered_email, send_payment_receipt_email,
                    send_return_shipped_email, send_status_update_email)


@receiver(user_logged_in)
def on_login(sender, request, user, **kwargs):
    log_action(AuditLog.Action.LOGIN, user=user, request=request, target=user, description="Sisteme giriş yapıldı")
    # Giriş öncesi seçilen dil (çerez) hesaba yazılır: bildirim ve e-postalar bu dilde gelir.
    dil = gecerli_dil(request.COOKIES.get(CEREZ)) if request is not None else None
    if dil and getattr(user, "language", dil) != dil:
        User.objects.filter(pk=user.pk).update(language=dil)
        user.language = dil
    if getattr(user, "role", None) == User.Role.CUSTOMER:
        # Önceden üye olmuş müşterinin serviste hesapsız açılmış kayıtları da girişte hesabına bağlanır.
        link_guest_devices(user, request=request)


@receiver(user_logged_out)
def on_logout(sender, request, user, **kwargs):
    if user:
        log_action(AuditLog.Action.LOGOUT, user=user, request=request, target=user, description="Çıkış yapıldı")


@receiver(user_login_failed)
def on_login_failed(sender, credentials, request=None, **kwargs):
    log_action(AuditLog.Action.LOGIN_FAILED, request=request,
               username=str(credentials.get("username", ""))[:150], description="Başarısız giriş denemesi")


# --------------------------------------------------------------------------
# Cihaz değişiklikleri: durum geçmişi + müşteri / admin bildirimleri
# --------------------------------------------------------------------------
# Müşterinin görebildiği alanlar. İç notlar (teşhis notu, atanan teknisyen, parça/işçilik) bildirim üretmez.
TRACKED_FIELDS = ("status", "estimated_cost", "estimated_delivery", "is_paid",
                  "return_cargo_company", "return_cargo_tracking_code")

S = Device.Status
# Müşteriye giden durum bildiriminin başlığı (alıcının dilinde): bildirim.durum.<durum>
STATUS_TITLES = {status: M(f"bildirim.durum.{status}") for status in Device.Status.values}


def _money2(value):
    """1250 -> «1.250,00» (iki ondalıklı, binlik ayraçlı; ₺ işaretini metin ekler)."""
    return f"{value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _skip_raw(func):
    """loaddata gibi ham (raw) yüklemelerde bildirim/geçmiş üretmesin (örn. SQLite -> PostgreSQL veri taşıma)."""
    @functools.wraps(func)
    def wrapper(sender, instance, *args, **kwargs):
        if kwargs.get("raw"):
            return None
        return func(sender, instance, *args, **kwargs)
    return wrapper


def _admin_url(device):
    return reverse("admin:core_device_change", args=[device.pk])


@receiver(pre_save, sender=Device)
@_skip_raw
def device_remember_old_values(sender, instance, **kwargs):
    instance._old_values = None
    if instance.pk:
        instance._old_values = Device.objects.filter(pk=instance.pk).values(*TRACKED_FIELDS).first()


@receiver(pre_save, sender=Device)
@_skip_raw
def device_remember_technician(sender, instance, **kwargs):
    """İş ataması değiştiyse atanma zamanını yazar; bildirim için eski teknisyeni hatırlar."""
    previous = Device.objects.filter(pk=instance.pk).values_list("technician_id", flat=True).first() if instance.pk else None
    instance._old_technician_id = previous
    if instance.technician_id != previous:
        instance.assigned_at = timezone.now() if instance.technician_id else None


@receiver(post_save, sender=Device)
@_skip_raw
def device_assignment_changed(sender, instance, created, **kwargs):
    """Admin bir cihazı teknisyene atadığında (ya da başka teknisyene aktardığında) teknisyene bildirim gider."""
    previous = getattr(instance, "_old_technician_id", None)
    if instance.technician_id == previous:
        return
    actor = getattr(instance, "_actor", None)
    actor = actor if actor and actor.pk else None
    label = f"{instance.tracking_id} · {instance.title}"
    url = reverse("core:technician_dashboard")
    if instance.technician_id:
        note = getattr(instance, "_assign_note", "")
        # Not düz metin (yöneticinin yazdığı) ya da i18n.M (sistemin ürettiği) olabilir; alıcının dilinde yazılır.
        notify(instance.technician, M("bildirim.atama.baslik"),
               J("", label, M("bildirim.ortak.not_tire", not_=note)) if note else label,
               url=url, device=instance, actor=actor)
        log_action(AuditLog.Action.UPDATE, user=actor, target=instance,
                   description=f"{label} cihazı {instance.technician.display_name} teknisyenine atandı"
                               + (f" (Not: {cevir(note, 'tr')})" if note else ""))
    if previous:
        old_tech = User.objects.filter(pk=previous).first()
        if old_tech:
            notify(old_tech, M("bildirim.atama.alindi"), label, url=url, device=instance, actor=actor)


@receiver(post_save, sender=Device)
@_skip_raw
def device_auto_assign(sender, instance, created, **kwargs):
    """Kayıt atanabilir hale geldiyse (servis kabulü / kargoya verildi / elden teslim) ve teknisyeni yoksa
    AI + iş yüküne göre otomatik atama planlanır (arka planda, kayıt işlendikten sonra)."""
    from . import auto_assign  # döngüsel içe aktarmayı önlemek için burada
    old = getattr(instance, "_old_values", None) or {}
    if auto_assign.atanabilir_hale_geldi(instance, created, old.get("status")):
        auto_assign.planla(instance.pk)


def _changes(instance, old):
    """(başlık, [ek satırlar]) döndürür; değişiklik yoksa (None, []). Metinler i18n.M: alıcının dilinde yazılır."""
    title, lines = None, []
    if old["status"] != instance.status:
        title = STATUS_TITLES.get(instance.status, M("bildirim.durum.guncellendi"))
    if old["estimated_cost"] != instance.estimated_cost:
        lines.append(M("bildirim.degisiklik.tahmini_ucret", tutar=money_text(instance.estimated_cost)))
    if old["estimated_delivery"] != instance.estimated_delivery and instance.estimated_delivery:
        when = instance.estimated_delivery
        lines.append(M("bildirim.degisiklik.tahmini_teslim",
                       tarih=when.strftime("%d.%m.%Y") if hasattr(when, "strftime") else str(when)))
    if not old["is_paid"] and instance.is_paid:
        lines.append(M("bildirim.degisiklik.odemeniz_alindi"))
    if old["return_cargo_tracking_code"] != instance.return_cargo_tracking_code and instance.return_cargo_tracking_code:
        lines.append(M("bildirim.degisiklik.geri_kargo_kodu", kod=instance.return_cargo_tracking_code))
    return title, lines


@receiver(post_save, sender=Device)
@_skip_raw
def device_saved(sender, instance, created, **kwargs):
    actor = getattr(instance, "_actor", None)
    by_customer = bool(actor and instance.customer_id and actor.pk == instance.customer_id)
    old = getattr(instance, "_old_values", None)
    label = f"{instance.tracking_id} · {instance.title}"

    if created:
        DeviceStatusHistory.objects.create(
            device=instance, old_status="", new_status=instance.status,
            note=getattr(instance, "_history_note", "") or "Kayıt oluşturuldu",
            changed_by=actor if actor and actor.pk else None)
        if not getattr(instance, "_skip_email", False):
            # Müşteriye sorgulama kodu + kayıt bilgilendirmesi (müşteri ya da personel kaydı fark etmez).
            # Kayıt veritabanına işlendikten sonra gönderilir; hata kaydı bozmaz.
            transaction.on_commit(lambda: send_device_registered_email(instance))
        if by_customer:
            how = M("bildirim.on_kayit.kargo" if instance.is_cargo else "bildirim.on_kayit.elden")
            # Ayrıntılar bildirimin içinde: müşteri, iletişim, cihaz, arıza ve teslim yöntemi (bildirim gövdesi 300 karakterle sınırlı,
            # bu yüzden en değerli bilgiler başta, uzun olabilen arıza metni en sonda ve kısaltılmış).
            issue = " ".join((instance.issue_description or "").split())
            issue = (issue[:100].rstrip() + "…") if len(issue) > 100 else issue
            first = J("", f"{instance.customer_name} · {label} (", instance.get_device_type_display, ")")
            body = J(" · ", J(" — ", first, how),
                     M("bildirim.on_kayit.tel", tel=instance.customer_phone) if instance.customer_phone else "",
                     M("bildirim.on_kayit.ariza", ariza=issue) if issue else "")
            notify_admins(M("bildirim.on_kayit.baslik"), body, url=_admin_url(instance), device=instance)
        elif instance.customer_id:
            notify(instance.customer, M("bildirim.kayit_olusturuldu"), label,
                   url=customer_device_url(instance), device=instance)
        return

    if not old:
        return
    title, lines = _changes(instance, old)
    if not old["is_paid"] and instance.is_paid and not getattr(instance, "_skip_email", False):
        # Ödeme alındı: ödeme dökümü müşteriye e-postayla gider (kayıt işlendikten sonra; hata kaydı bozmaz).
        transaction.on_commit(lambda: send_payment_receipt_email(instance))
    if not old["is_paid"] and instance.is_paid:
        # Ödeme alındı: yöneticilere ve sorumlu teknisyene haber ver (teslime hazır kargolu cihaz kargo kuyruğuna geçer).
        # Elden ödemede girilen, online ödemede çekilen tutar; ikisi de yoksa onarım tutarı.
        paid = getattr(instance, "_manual_payment", None) or getattr(instance, "_payment_attempt", None)
        amount = paid.amount if paid is not None else (
            instance.total_cost if instance.total_cost > 0 else instance.estimated_cost)
        money = money_text(amount) if amount and amount > 0 else ""
        notify_device_staff(instance, M("bildirim.odeme.baslik"),
                            M("bildirim.odeme.metin_tutarli", etiket=label, tutar=money) if money
                            else M("bildirim.odeme.metin", etiket=label))
    status_changed = old["status"] != instance.status
    if status_changed:
        DeviceStatusHistory.objects.create(
            device=instance, old_status=old["status"], new_status=instance.status,
            note=getattr(instance, "_history_note", ""), changed_by=actor if actor and actor.pk else None)

    if not (status_changed or lines):
        return
    if getattr(instance, "_approval", None) is not None:
        return  # onay talebi: açıklamalı bildirim + onay bağlantılı e-posta cargo.request_customer_approval'dan gider

    if by_customer:
        # Müşterinin kendi işlemi (örn. «kargoya verdim», «teslim aldım»): yöneticilere haber ver;
        # durum değiştiyse müşteriye de onay niteliğinde tarayıcı bildirimi + e-posta gider.
        if status_changed:
            _inform_customer(instance, old["status"], title, lines, customer_device_url(instance))
        if status_changed and instance.status == S.IN_TRANSIT:
            # Kargoya verildi: admin + (atanmışsa) teknisyene bildirim. Kod oluşturulduysa bildirimde kod görünür.
            extra = J(" · ", M("bildirim.kargoya_verildi.kod", kod=instance.cargo_code) if instance.cargo_code else "",
                      instance.cargo_company, instance.cargo_tracking_code)
            has_extra = any((instance.cargo_code, instance.cargo_company, instance.cargo_tracking_code))
            notify_device_staff(instance, M("bildirim.kargoya_verildi.baslik"),
                                M("bildirim.kargoya_verildi.musteri", etiket=label,
                                  ek=J("", " (", extra, ")") if has_extra else ""))
        return

    if status_changed and instance.status == S.RETURN_SHIPPING and not getattr(instance, "_skip_email", False):
        # Geri kargoya verildi: müşteriye «Ürünü teslim aldım» bağlantılı e-posta (kayıt işlendikten sonra).
        transaction.on_commit(lambda: send_return_shipped_email(instance))

    if instance.customer_id:
        url = customer_cargo_url(instance) if (instance.is_cargo and (
            instance.awaiting_arrival or instance.status == S.RETURN_SHIPPING)) else customer_device_url(instance)
        if status_changed and instance.status == S.READY and instance.is_cargo and not instance.is_paid:
            # Onarım bitti, kargoyla gönderilecek: müşteri bildirimden doğrudan online ödeme ekranına gider.
            url = reverse("core:customer_payment", args=[instance.tracking_id])
            total = instance.total_cost
            if total and total > 0:
                lines.append(M("bildirim.degisiklik.onarim_tutari", tutar=_money2(total)))
            lines.append(M("bildirim.degisiklik.online_odeyin"))
        if status_changed and instance.status == S.UNREPAIRABLE:
            # Onarılamadı: cihaz müşteriye iade edilir; inceleme ücreti girildiyse önce ödenir.
            from .payments import needs_payment, payable_amount
            if needs_payment(instance):
                lines.append(M("bildirim.onarilamadi.ucret", tutar=_money2(payable_amount(instance))))
                if instance.is_cargo:
                    url = reverse("core:customer_payment", args=[instance.tracking_id])
                    lines.append(M("bildirim.onarilamadi.online_odeyin"))
                else:
                    lines.append(M("bildirim.onarilamadi.serviste_odeyin"))
            else:
                lines.append(M("bildirim.onarilamadi.kargo_iade" if instance.is_cargo else "bildirim.onarilamadi.elden_iade"))
        notify(instance.customer, title or M("bildirim.durum.kayitta_guncelleme"),
               J(" · ", label, *lines), url=url, device=instance)
    else:
        url = customer_device_url(instance)
    # Geri kargoda «Ürünü teslim aldım» bağlantılı özel e-posta zaten gidiyor; diğer tüm durumlarda bilgilendirme e-postası.
    if status_changed and instance.status != S.RETURN_SHIPPING:
        _email_customer(instance, old["status"], title, lines, url)


def _email_customer(instance, old_status, title, lines, url):
    """Durum değişikliği e-postası: kayıt veritabanına işlendikten sonra gönderilir; hata kaydı bozmaz."""
    if getattr(instance, "_skip_email", False):
        return
    title = title or M("bildirim.durum.guncellendi")
    lines = list(lines)
    transaction.on_commit(lambda: send_status_update_email(instance, title, old_status, lines, url))


def _inform_customer(instance, old_status, title, lines, url):
    """Müşterinin kendi yaptığı durum değişikliği: tarayıcı/uygulama bildirimi + e-posta (onay)."""
    title = title or M("bildirim.durum.guncellendi")
    if instance.customer_id:
        notify(instance.customer, title, J(" · ", f"{instance.tracking_id} · {instance.title}", *lines),
               url=url, device=instance)
    _email_customer(instance, old_status, title, lines, url)


# --------------------------------------------------------------------------
# Admin bildirim paneli: parça talebi, izin talebi, teknisyenin stok kullanımı
# --------------------------------------------------------------------------
@receiver(post_save, sender=PartRequest)
@_skip_raw
def part_request_created(sender, instance, created, **kwargs):
    if not created or instance.status != PartRequest.Status.PENDING:
        return
    notify_admins(
        instance.technician.display_name,
        M("bildirim.parca_talebi.admin", kod=instance.device.tracking_id, parca=instance.part.name),
        url=_admin_url(instance.device), device=instance.device, kind=Notification.Kind.PART_REQUEST,
        actor=instance.technician, part_request=instance)




@receiver(post_save, sender=TechnicianLeave)
@_skip_raw
def leave_created(sender, instance, created, **kwargs):
    if not created or instance.status != TechnicianLeave.Status.PENDING:
        return
    tech = instance.technician
    open_jobs = open_job_count(tech)
    body = J("", M("bildirim.izin_talebi.admin", aralik=f"{instance.start_date:%d.%m.%Y} – {instance.end_date:%d.%m.%Y}",
                   tur=lambda: instance.get_leave_type_display().lower(),
                   gun=_business_days(instance.start_date, instance.end_date)),
             M("bildirim.izin_talebi.acik_is", n=open_jobs) if open_jobs else "")
    notify_admins(tech.display_name, body, url=reverse("admin:core_technicianleave_changelist"),
                  kind=Notification.Kind.LEAVE, actor=tech, leave=instance)


@receiver(post_save, sender=StockMovement)
@_skip_raw
def stock_movement_created(sender, instance, created, **kwargs):
    """Teknisyen bir parçayı cihazda kullanınca adminlere «Stok» bildirimi gider (admin kendi işlemini görmez)."""
    if not created or instance.movement_type != StockMovement.MovementType.OUT or getattr(instance, "_skip_notify", False):
        return
    actor = instance.created_by
    if actor is None or actor.role == User.Role.ADMIN:
        return
    quantity = StockPart.objects.filter(pk=instance.part_id).values_list("quantity", flat=True).first()
    body = (M("bildirim.stok.kullandi_cihaz", parca=instance.part.name, kod=instance.device.tracking_id, adet=quantity)
            if instance.device_id else M("bildirim.stok.kullandi", parca=instance.part.name, adet=quantity))
    notify_admins(actor.display_name, body,
                  url=reverse("core:stock_detail", args=[instance.part_id]), device=instance.device,
                  kind=Notification.Kind.STOCK, actor=actor)
