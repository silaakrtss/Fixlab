"""FIXLAB veritabanı modelleri.

Bu aşamada yalnızca kullanıcı/giriş akışı arayüze bağlıdır; cihaz, stok, izin ve
log modelleri ileride eklenecek modüller için şimdiden eksiksiz tanımlanmıştır.
"""
import uuid
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import AbstractUser, UserManager as DjangoUserManager
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from django.utils import timezone

from .i18n import t_lazy
from .i18n import t

phone_validator = RegexValidator(
    regex=r"^\+?[0-9\s\-()]{10,20}$",
    message=t_lazy("ortak.gecerli_telefon", ornek="(533) 305 54 24"),
)


# --------------------------------------------------------------------------
# Kullanıcı
# --------------------------------------------------------------------------
class UserManager(DjangoUserManager):
    def create_superuser(self, username, email=None, password=None, **extra_fields):
        extra_fields.setdefault("role", User.Role.ADMIN)
        extra_fields.setdefault("is_temporary_password", False)
        return super().create_superuser(username, email, password, **extra_fields)


class User(AbstractUser):
    class Role(models.TextChoices):
        # Görünen adlar dil dosyasından (lang/*.json → rol.*): get_role_display() seçilen dilde döner.
        ADMIN = "admin", t_lazy("rol.admin")
        TECHNICIAN = "technician", t_lazy("rol.technician")
        CUSTOMER = "customer", t_lazy("rol.customer")

    email = models.EmailField("E-posta", unique=True)
    role = models.CharField("Rol", max_length=20, choices=Role.choices, default=Role.CUSTOMER)
    is_temporary_password = models.BooleanField(
        "Geçici şifre kullanıyor", default=True,
        help_text=t_lazy("model.aciksa_kullanici_sifresini_degistirmeden"),
    )
    phone = models.CharField("Telefon", max_length=20, blank=True, validators=[phone_validator])
    # Müşterinin isteğe bağlı adresi (profilden girilir; kargo kaydında «Teslim adresi» otomatik dolar)
    city = models.CharField("İl", max_length=60, blank=True)
    district = models.CharField("İlçe", max_length=60, blank=True)
    address = models.TextField("Açık adres", blank=True)
    # Müşteri üyeliği e-postaya gelen kodla tamamlanır; kod girilene kadar giriş yapılamaz.
    email_verified = models.BooleanField("E-posta doğrulandı", default=True)
    # Bildirim ve e-postalar bu dilde yazılır (kullanıcı dil seçtiğinde / giriş yaptığında güncellenir; boşsa Türkçe).
    language = models.CharField("Dil", max_length=5, blank=True, default="")
    specialization = models.CharField("Uzmanlık alanı", max_length=100, blank=True)
    hired_at = models.DateField("İşe başlama tarihi", null=True, blank=True)
    created_at = models.DateTimeField("Oluşturulma", default=timezone.now, editable=False)

    objects = UserManager()

    class Meta:
        verbose_name = "Kullanıcı"
        verbose_name_plural = "Kullanıcılar"

    def save(self, *args, **kwargs):
        if self.is_superuser:
            self.role = self.Role.ADMIN
        super().save(*args, **kwargs)

    @property
    def is_admin_role(self):
        return self.role == self.Role.ADMIN

    @property
    def is_technician(self):
        return self.role == self.Role.TECHNICIAN

    @property
    def display_name(self):
        return self.get_full_name() or self.username

    @property
    def avatar_letter(self):
        """Profil kartındaki baş harf (Türkçe i/ı doğru büyütülür)."""
        first = (self.display_name or "?")[:1]
        return {"i": "İ", "ı": "I"}.get(first, first.upper())

    def __str__(self):
        return f"{self.display_name} ({self.get_role_display()})"


# --------------------------------------------------------------------------
# Stok
# --------------------------------------------------------------------------
class StockPart(models.Model):
    name = models.CharField("Parça adı", max_length=150)
    code = models.CharField("Parça kodu", max_length=50, unique=True)
    category = models.CharField("Kategori", max_length=80, blank=True)
    quantity = models.PositiveIntegerField("Stok adedi", default=0)
    critical_level = models.PositiveIntegerField("Kritik seviye", default=5)
    unit_price = models.DecimalField(
        "Birim fiyat", max_digits=10, decimal_places=2, default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0.00"))],
    )
    supplier = models.CharField("Tedarikçi", max_length=150, blank=True)
    shelf_location = models.CharField("Raf konumu", max_length=50, blank=True)
    is_active = models.BooleanField("Aktif", default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Stok parçası"
        verbose_name_plural = "Stok parçaları"
        ordering = ["name"]

    @property
    def is_critical(self):
        return self.quantity <= self.critical_level

    def __str__(self):
        return f"{self.code} - {self.name}"


class StockMovement(models.Model):
    class MovementType(models.TextChoices):
        IN = "in", t_lazy("secenek.stockmovement.movementtype.in")
        OUT = "out", t_lazy("secenek.stockmovement.movementtype.out")
        RETURN = "return", t_lazy("secenek.stockmovement.movementtype.return")
        ADJUST = "adjust", t_lazy("secenek.stockmovement.movementtype.adjust")

    part = models.ForeignKey(StockPart, on_delete=models.CASCADE, related_name="movements")
    movement_type = models.CharField("Hareket türü", max_length=10, choices=MovementType.choices)
    quantity = models.IntegerField("Adet", help_text=t_lazy("model.duzeltmelerde_eksi_deger_girilebilir"))
    device = models.ForeignKey("Device", null=True, blank=True, on_delete=models.SET_NULL, related_name="stock_movements")
    note = models.CharField("Not", max_length=255, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Stok hareketi"
        verbose_name_plural = "Stok hareketleri"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.part.code} {self.get_movement_type_display()} {self.quantity}"


# --------------------------------------------------------------------------
# Cihaz kayıtları
# --------------------------------------------------------------------------
class Device(models.Model):
    class DeviceType(models.TextChoices):
        LAPTOP = "laptop", t_lazy("secenek.device.devicetype.laptop")
        DESKTOP = "desktop", t_lazy("secenek.device.devicetype.desktop")
        PHONE = "phone", t_lazy("secenek.device.devicetype.phone")
        TABLET = "tablet", t_lazy("secenek.device.devicetype.tablet")
        PRINTER = "printer", t_lazy("secenek.device.devicetype.printer")
        TV = "tv", t_lazy("secenek.device.devicetype.tv")
        CONSOLE = "console", t_lazy("secenek.device.devicetype.console")
        OTHER = "other", t_lazy("secenek.device.devicetype.other")

    class Status(models.TextChoices):
        PRE_REGISTERED = "pre_registered", t_lazy("secenek.device.status.pre_registered")
        AWAITING_CARGO = "awaiting_cargo", t_lazy("secenek.device.status.awaiting_cargo")
        IN_TRANSIT = "in_transit", t_lazy("secenek.device.status.in_transit")
        RECEIVED = "received", t_lazy("secenek.device.status.received")
        DIAGNOSING = "diagnosing", t_lazy("secenek.device.status.diagnosing")
        WAITING_APPROVAL = "waiting_approval", t_lazy("secenek.device.status.waiting_approval")
        WAITING_PART = "waiting_part", t_lazy("secenek.device.status.waiting_part")
        REPAIRING = "repairing", t_lazy("secenek.device.status.repairing")
        TESTING = "testing", t_lazy("secenek.device.status.testing")
        READY = "ready", t_lazy("secenek.device.status.ready")
        RETURN_SHIPPING = "return_shipping", t_lazy("secenek.device.status.return_shipping")
        DELIVERED = "delivered", t_lazy("secenek.device.status.delivered")
        UNREPAIRABLE = "unrepairable", t_lazy("secenek.device.status.unrepairable")
        CANCELLED = "cancelled", t_lazy("secenek.device.status.cancelled")

    class DeliveryMethod(models.TextChoices):
        SELF = "self", t_lazy("secenek.device.deliverymethod.self")
        CARGO = "cargo", t_lazy("secenek.device.deliverymethod.cargo")

    class Priority(models.TextChoices):
        LOW = "low", t_lazy("secenek.device.priority.low")
        NORMAL = "normal", t_lazy("secenek.device.priority.normal")
        HIGH = "high", t_lazy("secenek.device.priority.high")
        URGENT = "urgent", t_lazy("secenek.device.priority.urgent")

    class FaultCategory(models.TextChoices):
        EKRAN = "ekran", t_lazy("secenek.device.faultcategory.ekran")
        GUC = "guc", t_lazy("secenek.device.faultcategory.guc")
        YAZILIM = "yazilim", t_lazy("secenek.device.faultcategory.yazilim")
        SIVI = "sivi", t_lazy("secenek.device.faultcategory.sivi")
        FIZIKSEL = "fiziksel", t_lazy("secenek.device.faultcategory.fiziksel")
        SES_KAMERA = "ses_kamera", t_lazy("secenek.device.faultcategory.ses_kamera")
        BAGLANTI = "baglanti", t_lazy("secenek.device.faultcategory.baglanti")
        TUS = "tus", t_lazy("secenek.device.faultcategory.tus")
        ISINMA = "isinma", t_lazy("secenek.device.faultcategory.isinma")
        DIGER = "diger", t_lazy("secenek.device.faultcategory.diger")

    tracking_id = models.CharField("Takip no", max_length=20, unique=True, editable=False, blank=True)

    # Müşteri bilgileri (hesabı olmayan müşteriler için de tutulur)
    customer = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="devices", limit_choices_to={"role": "customer"},
    )
    customer_name = models.CharField("Müşteri adı soyadı", max_length=150)
    customer_phone = models.CharField("Müşteri telefonu", max_length=20, blank=True, validators=[phone_validator])
    customer_email = models.EmailField("Müşteri e-postası", blank=True)

    # Cihaz bilgileri
    device_type = models.CharField("Cihaz tipi", max_length=20, choices=DeviceType.choices, default=DeviceType.OTHER)
    brand = models.CharField("Marka", max_length=80)
    model = models.CharField("Model", max_length=120)
    serial_number = models.CharField("Seri no", max_length=100, blank=True)
    accessories = models.CharField("Teslim alınan aksesuarlar", max_length=255, blank=True)
    issue_title = models.CharField("Arıza başlığı", max_length=150, blank=True)
    issue_description = models.TextField("Arıza açıklaması")
    diagnosis_notes = models.TextField("Teknisyen tespit notları", blank=True)

    status = models.CharField("Durum", max_length=20, choices=Status.choices, default=Status.RECEIVED, db_index=True)
    priority = models.CharField("Öncelik", max_length=10, choices=Priority.choices, default=Priority.NORMAL)
    fault_category = models.CharField("Arıza türü", max_length=20, choices=FaultCategory.choices, blank=True, db_index=True)
    fault_category_source = models.CharField("Türü belirleyen", max_length=10, blank=True)  # "ai" ya da "admin"
    technician = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name="assigned_devices", limit_choices_to={"role": "technician"},
        verbose_name="Atanan teknisyen",
    )
    assigned_at = models.DateTimeField("Teknisyene atanma zamanı", null=True, blank=True, editable=False)

    # Maliyet bilgileri
    estimated_cost = models.DecimalField("Tahmini ücret", max_digits=10, decimal_places=2, default=Decimal("0.00"), validators=[MinValueValidator(0)])
    labor_cost = models.DecimalField("İşçilik ücreti", max_digits=10, decimal_places=2, default=Decimal("0.00"), validators=[MinValueValidator(0)])
    parts_cost = models.DecimalField("Parça ücreti", max_digits=10, decimal_places=2, default=Decimal("0.00"), validators=[MinValueValidator(0)])
    is_paid = models.BooleanField("Ödendi", default=False)
    warranty_months = models.PositiveSmallIntegerField("Garanti (ay)", default=0)

    # Teslim yöntemi ve kargo bilgileri (müşteri portalından açılan ön kayıtlar için)
    delivery_method = models.CharField("Teslim yöntemi", max_length=10, choices=DeliveryMethod.choices, default=DeliveryMethod.SELF)
    cargo_company = models.CharField("Kargo firması (müşteri → servis)", max_length=80, blank=True)
    cargo_tracking_code = models.CharField("Kargo takip kodu (müşteri → servis)", max_length=60, blank=True)
    cargo_sent_at = models.DateTimeField("Kargoya verilme zamanı", null=True, blank=True)
    # Müşteri → servis: müşterinin «Kod oluştur» ile ürettiği kargo kodu (kargo şirketine verilirken oluşturulur)
    cargo_code = models.CharField("Kargo kodu (müşteri → servis)", max_length=20, blank=True)
    cargo_code_created_at = models.DateTimeField("Kargo kodu oluşturulma zamanı", null=True, blank=True)
    # Servis → müşteri: teknisyenin «Geri kargo kodu oluştur» ile ürettiği kod
    return_cargo_code = models.CharField("Geri kargo kodu (servis → müşteri)", max_length=20, blank=True)
    return_cargo_code_created_at = models.DateTimeField("Geri kargo kodu oluşturulma zamanı", null=True, blank=True)
    return_received_at = models.DateTimeField("Müşterinin teslim aldığını onayladığı zaman", null=True, blank=True)
    return_cargo_company = models.CharField("Geri kargo firması (servis → müşteri)", max_length=80, blank=True)
    return_cargo_tracking_code = models.CharField("Geri kargo takip kodu (servis → müşteri)", max_length=60, blank=True)
    return_recipient = models.CharField("Geri gönderim alıcısı", max_length=150, blank=True)
    return_phone = models.CharField("Geri gönderim telefonu", max_length=20, blank=True)
    return_city = models.CharField("Geri gönderim ili", max_length=60, blank=True)
    return_district = models.CharField("Geri gönderim ilçesi", max_length=60, blank=True)
    return_address = models.TextField("Geri gönderim açık adresi", blank=True)

    received_at = models.DateTimeField("Kabul tarihi", default=timezone.now)
    estimated_delivery = models.DateField("Tahmini teslim", null=True, blank=True)
    delivered_at = models.DateTimeField("Teslim tarihi", null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Cihaz"
        verbose_name_plural = "Cihazlar"
        ordering = ["-received_at"]

    @property
    def total_cost(self):
        """Onarım tutarı (KDV dahil): işçilik + kullanılan parçalar + teknisyenin girdiği ek ücret kalemleri."""
        extra = sum((c.amount for c in self.charges.all()), Decimal("0.00")) if self.pk else Decimal("0.00")
        return self.labor_cost + self.parts_cost + extra

    @property
    def is_cargo(self):
        return self.delivery_method == self.DeliveryMethod.CARGO

    @property
    def title(self):
        return f"{self.brand} {self.model}".strip()

    @property
    def awaiting_arrival(self):
        """Cihaz henüz servise ulaşmadı (ön kayıt / kargo aşaması)."""
        return self.status in (self.Status.PRE_REGISTERED, self.Status.AWAITING_CARGO, self.Status.IN_TRANSIT)

    @property
    def customer_can_cancel(self):
        """Müşteri kaydı yalnızca cihazı kargoya vermeden / servise teslim etmeden önce iptal edebilir.

        Ön kayıt alındı ya da kargo bekleniyor aşamasındaysa true; kargoya verildiği (kargoda) veya servise
        ulaştığı (teslim alındı ve sonrası) anda false olur.
        """
        return self.status in (self.Status.PRE_REGISTERED, self.Status.AWAITING_CARGO)

    def recalculate_parts_cost(self):
        total = sum((u.line_total for u in self.part_usages.all()), Decimal("0.00"))
        self.parts_cost = total
        self.save(update_fields=["parts_cost", "updated_at"])

    @classmethod
    def _next_tracking_id(cls):
        prefix = f"TS-{timezone.now().year}-"
        last = cls.objects.filter(tracking_id__startswith=prefix).order_by("-tracking_id").first()
        number = int(last.tracking_id.rsplit("-", 1)[1]) + 1 if last else 1001
        return f"{prefix}{number}"

    def clean(self):
        """Yeni iş ataması: pasif ya da şu an izinde olan teknisyene iş atanamaz."""
        super().clean()
        if not self.technician_id:
            return
        previous = Device.objects.filter(pk=self.pk).values_list("technician_id", flat=True).first() if self.pk else None
        if previous == self.technician_id:
            return  # teknisyen değişmedi: mevcut atama etkilenmez
        from .staffing import is_on_leave  # döngüsel içe aktarmayı önlemek için burada
        tech = self.technician
        if not tech.is_active:
            raise ValidationError({"technician": t("model.pasif_teknisyene_yeni_is_atanamaz")})
        if is_on_leave(tech):
            raise ValidationError({"technician": t("model.su_an_izinde_izindeki_teknisyenlere", display_name=tech.display_name)})

    def save(self, *args, **kwargs):
        if not self.tracking_id:
            self.tracking_id = self._next_tracking_id()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.tracking_id} - {self.brand} {self.model}"


class DevicePartUsage(models.Model):
    device = models.ForeignKey(Device, on_delete=models.CASCADE, related_name="part_usages")
    part = models.ForeignKey(StockPart, on_delete=models.PROTECT, related_name="usages")
    quantity = models.PositiveIntegerField("Adet", default=1, validators=[MinValueValidator(1)])
    unit_price = models.DecimalField("Birim fiyat (kullanım anı)", max_digits=10, decimal_places=2, blank=True)
    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Cihazda kullanılan parça"
        verbose_name_plural = "Cihazda kullanılan parçalar"

    @property
    def line_total(self):
        return self.unit_price * self.quantity

    def save(self, *args, **kwargs):
        if self.unit_price is None:
            self.unit_price = self.part.unit_price
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.device.tracking_id}: {self.part.code} x{self.quantity}"


class DeviceCharge(models.Model):
    """Teknisyenin «Teslime hazır» derken girdiği ek ücret kalemi (işçilik ve stok parçaları dışında; ör. temizlik)."""

    device = models.ForeignKey(Device, on_delete=models.CASCADE, related_name="charges")
    label = models.CharField("Açıklama", max_length=120)
    amount = models.DecimalField("Tutar", max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("0.00"))])
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = "Ek ücret kalemi"
        verbose_name_plural = "Ek ücret kalemleri"
        ordering = ["id"]

    def __str__(self):
        return f"{self.device.tracking_id}: {self.label} {self.amount}"


class DeviceNote(models.Model):
    """Teknisyenin cihaz sayfasından yazdığı işlem notu. customer_visible açıksa müşteriye de bildirilir;
    kapalıysa yalnızca servis içi (yönetici + teknisyen) görür."""

    device = models.ForeignKey(Device, on_delete=models.CASCADE, related_name="notes")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    text = models.TextField("Not", max_length=1000)
    customer_visible = models.BooleanField("Müşteri görebilir", default=False)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        verbose_name = "İşlem notu"
        verbose_name_plural = "İşlem notları"
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"{self.device.tracking_id}: {self.text[:40]}"


class DeviceApproval(models.Model):
    """Teknisyenin «Müşteri onayı bekliyor» ile müşteriye ilettiği onay talebi ve müşterinin kararı.
    Bir cihazda birden çok tur olabilir (ör. yeni teklif); aynı anda en fazla bir talep «Bekliyor» durumundadır."""

    class Status(models.TextChoices):
        PENDING = "pending", t_lazy("secenek.deviceapproval.status.pending")
        APPROVED = "approved", t_lazy("secenek.deviceapproval.status.approved")
        REJECTED = "rejected", t_lazy("secenek.deviceapproval.status.rejected")
        CANCELLED = "cancelled", t_lazy("secenek.deviceapproval.status.cancelled")  # müşteri karar vermeden teknisyen durumu değiştirdi

    device = models.ForeignKey(Device, on_delete=models.CASCADE, related_name="approvals")
    message = models.TextField("Müşteriye iletilen açıklama", max_length=1000)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    requested_at = models.DateTimeField("Talep zamanı", default=timezone.now)
    status = models.CharField("Durum", max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    customer_note = models.CharField("Müşteri notu", max_length=500, blank=True)
    decided_at = models.DateTimeField("Karar zamanı", null=True, blank=True)
    decided_via = models.CharField("Karar kanalı", max_length=30, blank=True)

    class Meta:
        verbose_name = "Müşteri onay talebi"
        verbose_name_plural = "Müşteri onay talepleri"
        ordering = ["-requested_at", "-id"]

    @property
    def is_pending(self):
        return self.status == self.Status.PENDING

    def __str__(self):
        return f"{self.device.tracking_id}: {self.get_status_display()}"


class StaleReminder(models.Model):
    """Uzun süre aynı aşamada bekleyen kayıt için gönderilen hatırlatma (core/reminders.py).
    Aynı bekleme için (cihaz + tür + beklemenin başladığı an) yalnızca bir kez gönderilir; kayıt aşama
    değiştirip yeniden takılırsa beklemenin başlangıcı değiştiği için yeni hatırlatma gider."""

    class Kind(models.TextChoices):
        APPROVAL = "approval", "Müşteri onayı bekleniyor"
        PAYMENT = "payment", "Ödeme bekleniyor"
        ARRIVAL = "arrival", "Cihaz servise ulaşmadı"
        SHIPPING = "shipping", "Geri kargoya verilmedi"
        PICKUP = "pickup", "Serviste teslim alınmadı"

    device = models.ForeignKey("Device", on_delete=models.CASCADE, related_name="stale_reminders")
    kind = models.CharField("Tür", max_length=20, choices=Kind.choices)
    since = models.DateTimeField("Beklemenin başladığı an")
    created_at = models.DateTimeField("Gönderim zamanı", default=timezone.now)

    class Meta:
        verbose_name = "Bekleyen kayıt hatırlatması"
        verbose_name_plural = "Bekleyen kayıt hatırlatmaları"
        ordering = ["-created_at", "-id"]
        constraints = [models.UniqueConstraint(fields=["device", "kind", "since"], name="stale_reminder_once")]

    def __str__(self):
        return f"{self.device.tracking_id}: {self.get_kind_display()}"


class DeviceStatusHistory(models.Model):
    device = models.ForeignKey(Device, on_delete=models.CASCADE, related_name="status_history")
    old_status = models.CharField(max_length=20, choices=Device.Status.choices, blank=True)
    new_status = models.CharField(max_length=20, choices=Device.Status.choices)
    note = models.CharField("Not", max_length=255, blank=True)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Durum geçmişi"
        verbose_name_plural = "Durum geçmişi"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.device.tracking_id}: {self.old_status} → {self.new_status}"


# --------------------------------------------------------------------------
# İzinler
# --------------------------------------------------------------------------
class TechnicianLeave(models.Model):
    class LeaveType(models.TextChoices):
        ANNUAL = "annual", t_lazy("secenek.technicianleave.leavetype.annual")
        SICK = "sick", t_lazy("secenek.technicianleave.leavetype.sick")
        EXCUSE = "excuse", t_lazy("secenek.technicianleave.leavetype.excuse")
        UNPAID = "unpaid", t_lazy("secenek.technicianleave.leavetype.unpaid")
        OTHER = "other", t_lazy("secenek.technicianleave.leavetype.other")

    class Status(models.TextChoices):
        PENDING = "pending", t_lazy("secenek.technicianleave.status.pending")
        APPROVED = "approved", t_lazy("secenek.technicianleave.status.approved")
        REJECTED = "rejected", t_lazy("secenek.technicianleave.status.rejected")
        CANCELLED = "cancelled", t_lazy("secenek.technicianleave.status.cancelled")

    technician = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="leaves",
        limit_choices_to={"role": "technician"}, verbose_name="Teknisyen",
    )
    leave_type = models.CharField("İzin türü", max_length=10, choices=LeaveType.choices, default=LeaveType.ANNUAL)
    start_date = models.DateField("Başlangıç tarihi")
    end_date = models.DateField("Bitiş tarihi")
    description = models.TextField("Açıklama", blank=True)
    status = models.CharField("Durum", max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    admin_note = models.CharField("Yönetici notu", max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "İzin talebi"
        verbose_name_plural = "İzin talepleri"
        ordering = ["-created_at"]

    def clean(self):
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValidationError({"end_date": t("model.bitis_tarihi_baslangic_tarihinden_once")})

    @property
    def duration_days(self):
        return (self.end_date - self.start_date).days + 1

    def __str__(self):
        return f"{self.technician.display_name}: {self.start_date} - {self.end_date}"


# --------------------------------------------------------------------------
# İşlem geçmişi
# --------------------------------------------------------------------------
class AuditLog(models.Model):
    class Action(models.TextChoices):
        LOGIN = "login", t_lazy("secenek.auditlog.action.login")
        LOGIN_FAILED = "login_failed", t_lazy("secenek.auditlog.action.login_failed")
        LOGOUT = "logout", t_lazy("secenek.auditlog.action.logout")
        CREATE = "create", t_lazy("secenek.auditlog.action.create")
        UPDATE = "update", t_lazy("secenek.auditlog.action.update")
        DELETE = "delete", t_lazy("secenek.auditlog.action.delete")
        PASSWORD_CHANGE = "password_change", t_lazy("secenek.auditlog.action.password_change")
        CREDENTIALS_SENT = "credentials_sent", t_lazy("secenek.auditlog.action.credentials_sent")
        STATUS_CHANGE = "status_change", t_lazy("secenek.auditlog.action.status_change")
        STOCK_CHANGE = "stock_change", t_lazy("secenek.auditlog.action.stock_change")
        LEAVE = "leave", t_lazy("secenek.auditlog.action.leave")
        OTHER = "other", t_lazy("secenek.auditlog.action.other")

    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="audit_logs")
    username_snapshot = models.CharField("Kullanıcı adı", max_length=150, blank=True)
    action = models.CharField("İşlem", max_length=20, choices=Action.choices, default=Action.OTHER, db_index=True)
    target_type = models.CharField("Hedef türü", max_length=50, blank=True)
    target_id = models.CharField("Hedef ID", max_length=50, blank=True)
    description = models.TextField("Açıklama", blank=True)
    ip_address = models.GenericIPAddressField("IP adresi", null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "İşlem kaydı"
        verbose_name_plural = "İşlem kayıtları"
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if self.user and not self.username_snapshot:
            self.username_snapshot = self.user.username
        super().save(*args, **kwargs)

    def __str__(self):
        return f"[{self.created_at:%d.%m.%Y %H:%M}] {self.username_snapshot} - {self.get_action_display()}"


# --------------------------------------------------------------------------
# Müşteri şifre sıfırlama kodu
# --------------------------------------------------------------------------
class PasswordResetCode(models.Model):
    """E-postayla gönderilen 6 haneli, tek kullanımlık ve süreli şifre sıfırlama kodu.
    Kodun kendisi saklanmaz; yalnızca imzalı özeti (HMAC) tutulur."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reset_codes")
    code_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField("Hatalı deneme", default=0)
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Şifre sıfırlama kodu"
        verbose_name_plural = "Şifre sıfırlama kodları"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.user_id} @ {self.created_at:%d.%m.%Y %H:%M}"


class EmailVerificationCode(models.Model):
    """Üyelik sırasında e-postaya gönderilen 6 haneli, tek kullanımlık ve süreli doğrulama kodu.
    Kodun kendisi saklanmaz; yalnızca imzalı özeti (HMAC) tutulur."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="verification_codes")
    code_hash = models.CharField(max_length=64)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField("Hatalı deneme", default=0)
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "E-posta doğrulama kodu"
        verbose_name_plural = "E-posta doğrulama kodları"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.user_id} @ {self.created_at:%d.%m.%Y %H:%M}"


# --------------------------------------------------------------------------
# Cihaz kaydına eklenen fotoğraf / video
# --------------------------------------------------------------------------
def _attachment_path(instance, filename):
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "bin"
    return f"device_attachments/{timezone.now():%Y/%m}/{instance.device_id}-{uuid.uuid4().hex[:12]}.{ext}"


class DeviceAttachment(models.Model):
    class Kind(models.TextChoices):
        PHOTO = "photo", t_lazy("secenek.deviceattachment.kind.photo")
        VIDEO = "video", t_lazy("secenek.deviceattachment.kind.video")

    device = models.ForeignKey(Device, on_delete=models.CASCADE, related_name="attachments")
    file = models.FileField("Dosya", upload_to=_attachment_path)
    original_name = models.CharField("Dosya adı", max_length=255)
    kind = models.CharField("Tür", max_length=10, choices=Kind.choices)
    size = models.PositiveBigIntegerField("Boyut (bayt)", default=0)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Cihaz eki"
        verbose_name_plural = "Cihaz ekleri"
        ordering = ["uploaded_at", "id"]

    @property
    def extension(self):
        return self.original_name.rsplit(".", 1)[-1].upper() if "." in self.original_name else ""

    @property
    def size_label(self):
        mb = self.size / (1024 * 1024)
        return f"{mb:.1f} MB".replace(".", ",") if mb >= 0.1 else f"{max(self.size // 1024, 1)} KB"

    def __str__(self):
        return f"{self.device.tracking_id}: {self.original_name}"


# --------------------------------------------------------------------------
# Teknisyen parça talepleri (admin bildirim panelinden onaylanır / reddedilir)
# --------------------------------------------------------------------------
class PartRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", t_lazy("secenek.partrequest.status.pending")
        APPROVED = "approved", t_lazy("secenek.partrequest.status.approved")
        REJECTED = "rejected", t_lazy("secenek.partrequest.status.rejected")

    technician = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="part_requests",
        limit_choices_to={"role": "technician"}, verbose_name="Teknisyen",
    )
    device = models.ForeignKey(Device, on_delete=models.CASCADE, related_name="part_requests", verbose_name="Cihaz")
    part = models.ForeignKey(StockPart, on_delete=models.CASCADE, related_name="requests", verbose_name="Parça")
    quantity = models.PositiveIntegerField("Adet", default=1, validators=[MinValueValidator(1)])
    status = models.CharField("Durum", max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Parça talebi"
        verbose_name_plural = "Parça talepleri"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.technician.display_name}: {self.part.code} x{self.quantity} ({self.device.tracking_id})"


class PaymentAttempt(models.Model):
    """Müşterinin online ödeme denemesi (SİMÜLASYON; gerçek tahsilat yok).
    Kart numarası ve CVV SAKLANMAZ: yalnızca son 4 hane ve kart türü tutulur. Doğrulama kodunun yalnızca özeti tutulur."""

    class Status(models.TextChoices):
        PENDING = "pending", t_lazy("secenek.paymentattempt.status.pending")
        SUCCEEDED = "succeeded", t_lazy("secenek.paymentattempt.status.succeeded")
        FAILED = "failed", t_lazy("secenek.paymentattempt.status.failed")
        CANCELLED = "cancelled", t_lazy("secenek.paymentattempt.status.cancelled")

    device = models.ForeignKey(Device, on_delete=models.CASCADE, related_name="payment_attempts")
    customer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="payment_attempts")
    amount = models.DecimalField("Tutar", max_digits=10, decimal_places=2)
    holder_name = models.CharField("Kart sahibi", max_length=100)
    card_last4 = models.CharField("Kartın son 4 hanesi", max_length=4)
    card_brand = models.CharField("Kart türü", max_length=20, blank=True)
    billing_name = models.CharField("Fatura adı", max_length=150)
    billing_phone = models.CharField("Fatura telefonu", max_length=20)
    billing_address = models.CharField("Fatura adresi", max_length=300)
    simulate_decline = models.BooleanField(default=False)
    otp_hash = models.CharField(max_length=64, blank=True)
    otp_expires_at = models.DateTimeField(null=True, blank=True)
    otp_sent_at = models.DateTimeField(null=True, blank=True)
    otp_sends = models.PositiveSmallIntegerField(default=0)
    otp_attempts = models.PositiveSmallIntegerField(default=0)
    status = models.CharField("Durum", max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    failure_reason = models.CharField("Başarısızlık nedeni", max_length=200, blank=True)
    reference = models.CharField("İşlem no", max_length=30, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Ödeme denemesi"
        verbose_name_plural = "Ödeme denemeleri"
        ordering = ["-created_at", "-id"]

    @property
    def masked_card(self):
        return f"•••• •••• •••• {self.card_last4}"

    def __str__(self):
        return f"{self.device.tracking_id} · {self.get_status_display()} · **** {self.card_last4}"


class ManualPayment(models.Model):
    """Serviste elden alınan ödeme (nakit / POS / havale). Yönetici «Ödeme alındı» ile tutarı girer.

    Tutar onarım tutarından farklı olabilir (indirim, pazarlık); raporlardaki gelir bu tutardır. Bir cihaz için en fazla
    bir kayıt olur (ödeme alınınca cihaz «Ödendi» olur); yanlış girilirse yönetici kaydı geri alabilir."""

    class Method(models.TextChoices):
        CASH = "cash", t_lazy("secenek.manualpayment.method.cash")
        CARD = "card", t_lazy("secenek.manualpayment.method.card")
        TRANSFER = "transfer", t_lazy("secenek.manualpayment.method.transfer")

    device = models.ForeignKey(Device, on_delete=models.CASCADE, related_name="manual_payments")
    amount = models.DecimalField("Tutar", max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    method = models.CharField("Ödeme yöntemi", max_length=10, choices=Method.choices, default=Method.CASH)
    note = models.CharField("Not", max_length=200, blank=True)
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+",
                                    verbose_name="Ödemeyi alan")
    received_at = models.DateTimeField("Ödeme zamanı", default=timezone.now, db_index=True)

    class Meta:
        verbose_name = "Elden ödeme"
        verbose_name_plural = "Elden ödemeler"
        ordering = ["-received_at", "-id"]

    def __str__(self):
        return f"{self.device.tracking_id} · {self.amount} ₺ · {self.get_method_display()}"


class StockRequest(models.Model):
    """Teknisyenin Stok Depo sayfasından açtığı serbest parça talebi (depoda olmayan ya da tedarik edilmesi
    istenen parça). Bir cihaza / depo parçasına bağlı değildir; onaylanması depoya stok girişi yapmaz."""

    class Status(models.TextChoices):
        PENDING = "pending", t_lazy("secenek.stockrequest.status.pending")
        APPROVED = "approved", t_lazy("secenek.stockrequest.status.approved")
        REJECTED = "rejected", t_lazy("secenek.stockrequest.status.rejected")

    technician = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="stock_requests",
                                   limit_choices_to={"role": "technician"}, verbose_name="Teknisyen")
    part_name = models.CharField("Parça adı", max_length=150)
    quantity = models.PositiveIntegerField("Adet", validators=[MinValueValidator(1)])
    note = models.CharField("Not", max_length=300, blank=True)
    status = models.CharField("Durum", max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        verbose_name = "Stok talebi"
        verbose_name_plural = "Stok talepleri"
        ordering = ["-created_at", "-id"]

    @property
    def code(self):
        return f"PT-{self.pk:03d}" if self.pk else "PT-—"

    def __str__(self):
        return f"{self.code} {self.part_name} x{self.quantity}"


# --------------------------------------------------------------------------
# Uygulama içi + tarayıcı bildirimleri
# --------------------------------------------------------------------------
class Notification(models.Model):
    class Kind(models.TextChoices):
        GENERAL = "general", t_lazy("secenek.notification.kind.general")
        PART_REQUEST = "part_request", t_lazy("secenek.notification.kind.part_request")
        LEAVE = "leave", t_lazy("secenek.notification.kind.leave")
        DELAY = "delay", t_lazy("secenek.notification.kind.delay")
        STATUS = "status", t_lazy("secenek.notification.kind.status")
        NOTE = "note", t_lazy("secenek.notification.kind.note")
        STOCK = "stock", t_lazy("secenek.notification.kind.stock")

    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    title = models.CharField("Başlık", max_length=150)
    body = models.CharField("Metin", max_length=300, blank=True)
    url = models.CharField("Bağlantı", max_length=255, blank=True)
    device = models.ForeignKey(Device, null=True, blank=True, on_delete=models.CASCADE, related_name="notifications")
    kind = models.CharField("Tür", max_length=20, choices=Kind.choices, default=Kind.GENERAL)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    leave = models.ForeignKey(TechnicianLeave, null=True, blank=True, on_delete=models.CASCADE, related_name="notifications")
    part_request = models.ForeignKey(PartRequest, null=True, blank=True, on_delete=models.CASCADE, related_name="notifications")
    stock_request = models.ForeignKey(StockRequest, null=True, blank=True, on_delete=models.CASCADE, related_name="notifications")
    created_at = models.DateTimeField(default=timezone.now, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Bildirim"
        verbose_name_plural = "Bildirimler"
        ordering = ["-id"]
        indexes = [models.Index(fields=["recipient", "read_at"], name="notif_recipient_read_idx")]

    @property
    def is_read(self):
        return self.read_at is not None

    def __str__(self):
        return f"{self.recipient_id}: {self.title}"


class NotificationPreference(models.Model):
    """Adminin «Bildirim tercihleri» anahtarları: kapalı türler zilde, panelde ve tarayıcı bildiriminde görünmez."""

    # Bildirim türü -> bu modeldeki anahtar. Listede olmayan türler (genel, stok) her zaman görünür.
    KIND_FIELDS = {"part_request": "part_requests", "leave": "leaves", "delay": "delays",
                   "status": "statuses", "note": "notes"}

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notification_pref")
    # Adlar «Bildirim tercihleri» ekranında görünür: dil dosyasından (lang/*.json → model.bildirim_tercihi.*)
    part_requests = models.BooleanField(t_lazy("model.bildirim_tercihi.parca_talepleri"), default=True)
    leaves = models.BooleanField(t_lazy("model.bildirim_tercihi.izin_talepleri"), default=True)
    delays = models.BooleanField(t_lazy("model.bildirim_tercihi.gecikme_uyarilari"), default=True)
    statuses = models.BooleanField(t_lazy("model.bildirim_tercihi.durum_guncellemeleri"), default=False)
    notes = models.BooleanField(t_lazy("model.bildirim_tercihi.teknisyen_notlari"), default=True)

    class Meta:
        verbose_name = "Bildirim tercihi"
        verbose_name_plural = "Bildirim tercihleri"

    @classmethod
    def hidden_kinds_for(cls, user):
        pref = cls.objects.filter(user=user).first()
        if pref is None:  # henüz tercih kaydedilmemiş: varsayılanlar (yalnızca durum güncellemeleri kapalı)
            pref = cls(user=user)
        return [kind for kind, field in cls.KIND_FIELDS.items() if not getattr(pref, field)]

    def __str__(self):
        return f"Bildirim tercihleri: {self.user_id}"


# --------------------------------------------------------------------------
# «Bize ulaşın» formu: üye olmayan ziyaretçiler de yazabilir; admin panelden e-postayla cevaplanır
# --------------------------------------------------------------------------
class ContactMessage(models.Model):
    class Subject(models.TextChoices):
        GENERAL = "genel", t_lazy("iletisim.konu.genel")
        DEVICE = "cihaz", t_lazy("iletisim.konu.cihaz")
        PRICE = "fiyat", t_lazy("iletisim.konu.fiyat")
        COMPLAINT = "sikayet", t_lazy("iletisim.konu.sikayet")
        OTHER = "diger", t_lazy("iletisim.konu.diger")

    class Status(models.TextChoices):
        NEW = "new", t_lazy("iletisim.durum.new")
        ANSWERED = "answered", t_lazy("iletisim.durum.answered")
        CLOSED = "closed", t_lazy("iletisim.durum.closed")

    name = models.CharField("Ad soyad", max_length=100)
    email = models.EmailField("E-posta")
    phone = models.CharField("Telefon", max_length=20, blank=True)
    subject = models.CharField("Konu", max_length=20, choices=Subject.choices, default=Subject.GENERAL)
    message = models.TextField("Mesaj")
    # Gönderenin sitede kullandığı dil: cevap şablonları bu dilde hazırlanır
    language = models.CharField("Dil", max_length=5, default="tr")
    # Gönderen giriş yapmış bir müşteriyse ya da e-postası kayıtlı bir müşteriyle eşleşiyorsa (kim olduğunu kanıtlamaz)
    customer = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                 related_name="contact_messages")
    sent_logged_in = models.BooleanField("Giriş yapmış müşteri gönderdi", default=False)
    status = models.CharField("Durum", max_length=10, choices=Status.choices, default=Status.NEW, db_index=True)
    read_at = models.DateTimeField("İlk açılma", null=True, blank=True)
    created_at = models.DateTimeField("Gönderilme", default=timezone.now, db_index=True)

    # --- Hukuki iz (5651 trafik bilgisi + KVKK açık/aydınlatma kaydı) ---
    ip_address = models.GenericIPAddressField("IP adresi", null=True, blank=True)
    ip_port = models.PositiveIntegerField("Kaynak port", null=True, blank=True)
    user_agent = models.CharField("Tarayıcı (User-Agent)", max_length=500, blank=True)
    referer = models.CharField("Geldiği sayfa (Referer)", max_length=500, blank=True)
    accept_language = models.CharField("Tarayıcı dili", max_length=100, blank=True)
    consent_version = models.CharField("Onaylanan aydınlatma metni sürümü", max_length=30, blank=True)
    consent_at = models.DateTimeField("Aydınlatma onayı zamanı", null=True, blank=True)

    class Meta:
        verbose_name = "İletişim mesajı"
        verbose_name_plural = "İletişim mesajları"
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["ip_address", "created_at"], name="contact_ip_created_idx"),
                   models.Index(fields=["email", "created_at"], name="contact_email_created_idx")]

    @property
    def is_customer(self):
        return self.customer_id is not None

    def __str__(self):
        return f"{self.created_at:%d.%m.%Y %H:%M} · {self.name} <{self.email}>"


class ContactReply(models.Model):
    """Admin'in e-postayla gönderdiği cevap: kim, ne zaman, hangi IP'den, hangi metni gönderdi (hukuki iz)."""
    message = models.ForeignKey(ContactMessage, on_delete=models.CASCADE, related_name="replies")
    admin = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    admin_name = models.CharField("Cevaplayan", max_length=150, blank=True)
    template_key = models.CharField("Kullanılan şablon", max_length=40, blank=True)
    subject = models.CharField("E-posta konusu", max_length=200)
    body = models.TextField("Gönderilen metin")
    sent_to = models.EmailField("Gönderildiği adres")
    sent_at = models.DateTimeField("Gönderilme", default=timezone.now)
    ip_address = models.GenericIPAddressField("Admin IP adresi", null=True, blank=True)

    class Meta:
        verbose_name = "İletişim cevabı"
        verbose_name_plural = "İletişim cevapları"
        ordering = ["sent_at", "id"]

    def __str__(self):
        return f"{self.sent_at:%d.%m.%Y %H:%M} · {self.admin_name} → {self.sent_to}"
