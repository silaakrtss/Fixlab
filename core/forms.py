import re
from decimal import Decimal, InvalidOperation

from django import forms
from django.conf import settings
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm
from django.contrib.auth.signals import user_login_failed
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db.models import Q

from django.utils import timezone

from . import accounts
from .i18n import aktif_dil, t, t_lazy
from .models import ContactMessage, StockPart, TechnicianLeave, User, phone_validator
from .phone import PHONE_ERROR, PhoneField, normalize_phone


def clean_person_name(value, label):
    """Ad / soyad alanı: yalnızca harf (Türkçe harfler dahil) ve kelimeler arası boşluk kabul edilir.
    Rakam, sembol, nokta, tire vb. reddedilir; art arda boşluklar teke indirilir."""
    value = " ".join((value or "").split())
    if value and not all(ch.isalpha() or ch == " " for ch in value):
        raise ValidationError(t("form.yalnizca_harflerden_olusmalidir_rakam_ve", label=label))
    return value


class DirectoryAwareLoginMixin:
    """LDAP sunucusuna ulaşılamadığında «şifre hatalı» yerine gerçek nedeni gösterir."""

    def get_invalid_login_error(self):
        if getattr(self.request, "directory_unavailable", False):
            return ValidationError(t("ortak.hata_dizin_yok"), code="directory_unavailable")
        return super().get_invalid_login_error()


class LoginThrottleMixin:
    """Kaba kuvvet denemelerine karşı: son LOGIN_THROTTLE_MINUTES dakikada aynı hesaba LOGIN_MAX_FAILED_PER_ACCOUNT
    ya da aynı IP adresinden LOGIN_MAX_FAILED_PER_IP başarısız giriş varsa şifre hiç denenmeden reddedilir.
    Sayım, zaten tutulan «Başarısız giriş denemesi» işlem kayıtlarından yapılır (ek tablo gerekmez)."""

    def _login_throttled(self):
        from datetime import timedelta

        from .models import AuditLog
        from .utils import get_client_ip
        since = timezone.now() - timedelta(minutes=settings.LOGIN_THROTTLE_MINUTES)
        failed = AuditLog.objects.filter(action=AuditLog.Action.LOGIN_FAILED, created_at__gte=since)
        username = (self.cleaned_data.get("username") or "").strip()
        if username and failed.filter(username_snapshot__iexact=username[:150]).count() >= settings.LOGIN_MAX_FAILED_PER_ACCOUNT:
            return True
        ip = get_client_ip(self.request)
        return bool(ip) and failed.filter(ip_address=ip).count() >= settings.LOGIN_MAX_FAILED_PER_IP

    def clean(self):
        if self._login_throttled():
            raise ValidationError(t("ortak.hata_cok_fazla_deneme", dk=settings.LOGIN_THROTTLE_MINUTES), code="throttled")
        return super().clean()


class LoginForm(LoginThrottleMixin, DirectoryAwareLoginMixin, AuthenticationForm):
    """Personel girişi: e-posta + şifre. Kullanıcı adıyla giriş yalnızca ilk (varsayılan) admin içindir."""

    username = forms.CharField(
        label=t_lazy("ortak.eposta"),
        widget=forms.TextInput(attrs={"autofocus": True, "autocomplete": "username",
                                      "placeholder": t_lazy("ortak.eposta"), "required": True}),
    )
    password = forms.CharField(
        label=t_lazy("ortak.sifre"), strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password", "placeholder": t_lazy("ortak.sifre"),
                                          "required": True}),
    )
    error_messages = {
        "invalid_login": t_lazy("ortak.hata_giris_bilgileri"),
        "inactive": t_lazy("giris.hata_pasif"),
        "not_staff": t_lazy("giris.hata_musteri_hesabi"),
    }

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if user.role == User.Role.CUSTOMER:
            # Şifre doğru olsa bile müşteri hesabı personel ekranından oturum açamaz.
            raise ValidationError(self.error_messages["not_staff"], code="not_staff")

    def clean_username(self):
        """E-posta girildiyse hesabın kullanıcı adına çevrilir; böylece LDAP açık/kapalı her iki modda da çalışır.

        Hesap Django'da bulunamazsa değer olduğu gibi bırakılır (LDAP kaydı doğrudan e-postayla da aranır).
        Kullanıcı adıyla giriş yalnızca ilk (varsayılan) admin için açıktır; diğer herkes e-posta kullanır."""
        value = (self.cleaned_data.get("username") or "").strip()
        self._identifier_allowed = "@" in value or value.lower() == settings.DEFAULT_ADMIN_USERNAME.lower()
        if "@" in value:
            found = User.objects.filter(email__iexact=value).values_list("username", flat=True).first()
            if found:
                return found
        return value

    def clean(self):
        if getattr(self, "_identifier_allowed", True) is False:
            # E-posta olmayan (ve ilk admin dışında) bir kullanıcı adı: şifre denenmeden reddedilir.
            user_login_failed.send(sender=__name__, credentials={"username": self.cleaned_data.get("username", "")},
                                   request=self.request)
            raise self.get_invalid_login_error()
        return super().clean()


class StaffCreateForm(forms.ModelForm):
    """Admin panelinden admin veya teknisyen oluşturma.
    Kullanıcı adı ve geçici şifre sistem tarafından üretilir ve e-postayla gönderilir."""

    role = forms.ChoiceField(
        label=t_lazy("form.rol"),
        choices=[(User.Role.TECHNICIAN, t_lazy("form.teknisyen")), (User.Role.ADMIN, t_lazy("form.admin"))],
        initial=User.Role.TECHNICIAN,
        help_text=t_lazy("form.admin_tum_yonetim_yetkisine_sahiptir"),
    )
    field_order = ["first_name", "last_name", "phone", "email", "specialization", "role"]

    class Meta:
        model = User
        fields = ["role", "first_name", "last_name", "email", "phone", "specialization"]
        labels = {"first_name": "Ad", "last_name": "Soyad", "email": "E-posta", "phone": "Telefon",
                  "specialization": t_lazy("form.uzmanlik_alani")}
        widgets = {
            "first_name": forms.TextInput(attrs={"maxlength": 60, "autocomplete": "off", "data-name-only": "1",
                                                 "placeholder": t_lazy("form.orn_ayse")}),
            "last_name": forms.TextInput(attrs={"maxlength": 60, "autocomplete": "off", "data-name-only": "1",
                                                "placeholder": t_lazy("form.orn_demir")}),
            "email": forms.EmailInput(attrs={"placeholder": t_lazy("form.orn_kisi_sirket_com")}),
            "phone": forms.TextInput(attrs={"placeholder": "05XX XXX XX XX", "inputmode": "tel",
                                            "pattern": r"\+?[0-9\s\-()]{10,20}", "maxlength": 20}),
            "specialization": forms.TextInput(attrs={"placeholder": t_lazy("form.orn_anakart_onarimi"), "maxlength": 100}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in ("first_name", "last_name", "email"):
            self.fields[name].required = True
            self.fields[name].widget.attrs["required"] = True
        self.fields["phone"].required = False

    def clean_first_name(self):
        return clean_person_name(self.cleaned_data["first_name"], "Ad")

    def clean_last_name(self):
        return clean_person_name(self.cleaned_data["last_name"], "Soyad")

    def clean_phone(self):
        phone = (self.cleaned_data.get("phone") or "").strip()
        if not phone:
            return ""
        formatted = normalize_phone(phone)
        if formatted is None:
            raise ValidationError(PHONE_ERROR, code="invalid")
        return formatted

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError(t("form.bu_e_posta_adresiyle_kayitli"))
        return email

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("role") == User.Role.ADMIN:
            cleaned["specialization"] = ""  # uzmanlık yalnızca teknisyen için
        return cleaned


class LeaveForm(forms.Form):
    """Admin: teknisyene izin ver / mevcut izni düzenle."""

    leave_type = forms.ChoiceField(label=t_lazy("form.izin_turu"), choices=TechnicianLeave.LeaveType.choices,
                                   initial=TechnicianLeave.LeaveType.ANNUAL)
    start_date = forms.DateField(label=t_lazy("form.baslangic_tarihi"), input_formats=["%Y-%m-%d"],
                                 widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
                                 error_messages={"required": t_lazy("form.baslangic_tarihini_secin"), "invalid": t_lazy("form.gecerli_bir_tarih_girin")})
    end_date = forms.DateField(label=t_lazy("form.bitis_tarihi"), input_formats=["%Y-%m-%d"],
                               widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
                               error_messages={"required": t_lazy("form.bitis_tarihini_secin"), "invalid": t_lazy("form.gecerli_bir_tarih_girin")})
    description = forms.CharField(label=t_lazy("form.aciklama"), required=False, max_length=500,
                                  widget=forms.Textarea(attrs={"rows": 3, "maxlength": 500,
                                                               "placeholder": t_lazy("form.orn_yillik_izin_plani")}))
    # İsteğe bağlı: teknisyenin açık işlerini izinle birlikte başka bir teknisyene aktar
    transfer_jobs = forms.BooleanField(label=t_lazy("form.acik_isleri_aktar"), required=False)
    transfer_to = forms.ChoiceField(label=t_lazy("form.aktarilacak_teknisyen"), required=False, choices=[])

    def __init__(self, *args, technician=None, exclude_pk=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.technician = technician
        self.exclude_pk = exclude_pk
        self.transfer_targets = []
        if technician is not None:
            from .staffing import transfer_candidates
            self.transfer_targets = transfer_candidates(technician)
        self.fields["transfer_to"].choices = [("", t("form.teknisyen_secin"))] + [
            (str(r["tech"].pk), t("form.acik_is", ad=r['tech'].display_name, is_sayisi=r['open_jobs'])) for r in self.transfer_targets]

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get("start_date"), cleaned.get("end_date")
        if start and end:
            if end < start:
                self.add_error("end_date", t("form.bitis_tarihi_baslangic_tarihinden_once"))
            elif end < timezone.localdate():
                self.add_error("end_date", t("form.gecmis_tarihli_izin_eklenemez"))
            elif self.technician is not None:
                from .staffing import find_overlap
                clash = find_overlap(self.technician, start, end, exclude_pk=self.exclude_pk)
                if clash:
                    raise ValidationError(t("form.izin_cakisiyor", ad=self.technician.display_name,
                                            baslangic=f"{clash.start_date:%d.%m.%Y}",
                                            bitis=f"{clash.end_date:%d.%m.%Y}"))
        cleaned["transfer_target"] = None
        if cleaned.get("transfer_jobs") and self.technician is not None:
            from .staffing import find_overlap, open_job_count
            if open_job_count(self.technician):
                target = next((r["tech"] for r in self.transfer_targets
                               if str(r["tech"].pk) == cleaned.get("transfer_to")), None)
                if target is None:
                    self.add_error("transfer_to", t("form.acik_islerin_aktarilacagi_teknisyeni_sec"))
                elif start and end and find_overlap(target, start, end):
                    self.add_error("transfer_to", t("form.de_bu_tarihlerde_izinli_baska", display_name=target.display_name))
                else:
                    cleaned["transfer_target"] = target
        return cleaned


class ForcedPasswordChangeForm(PasswordChangeForm):
    """İlk giriş şifre değiştirme: geçici şifre + yeni şifre (Django doğrulayıcılarıyla)."""

    field_order = ["old_password", "new_password1", "new_password2"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["old_password"].label = t("form.gecici_sifre")
        self.fields["new_password1"].label = t("form.yeni_sifre")
        self.fields["new_password2"].label = t("form.yeni_sifre_tekrar")
        self.error_messages = {**self.error_messages,
                               "password_incorrect": t("form.gecici_sifre_hatali_e_postanizdaki"),
                               "password_mismatch": t("form.girilen_sifreler_eslesmiyor")}
        for field in self.fields.values():
            field.widget.attrs["required"] = True
        self.fields["new_password1"].help_text = ""

    def clean_old_password(self):
        """Eski şifre LDAP açıkken dizinde doğrulanır (Django'daki şifre alanı kullanılamazdır)."""
        old_password = self.cleaned_data["old_password"]
        try:
            valid = accounts.verify_password(self.user, old_password)
        except accounts.DirectoryError:
            raise ValidationError(t("form.kimlik_dogrulama_sunucusuna_su_anda"),
                                  code="directory_unavailable")
        if not valid:
            raise ValidationError(self.error_messages["password_incorrect"], code="password_incorrect")
        return old_password

    def save(self, commit=True):
        accounts.apply_password(self.user, self.cleaned_data["new_password1"])
        if commit:
            self.user.save()
        return self.user

    def clean_new_password1(self):
        password = self.cleaned_data.get("new_password1")
        old = self.data.get("old_password", "")
        if password and old and password == old:
            raise ValidationError(t("form.yeni_sifre_gecici_sifreyle_ayni"))
        return password


class CustomerLoginForm(LoginThrottleMixin, DirectoryAwareLoginMixin, AuthenticationForm):
    """Müşteri girişi: e-posta + şifre. Müşterinin kullanıcı adı e-posta adresidir."""

    username = forms.CharField(
        label=t_lazy("ortak.eposta"),
        widget=forms.EmailInput(attrs={"autofocus": True, "autocomplete": "email",
                                       "placeholder": t_lazy("musteri_giris.eposta_yer_tutucu"), "required": True}),
    )
    password = forms.CharField(
        label=t_lazy("ortak.sifre"), strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password",
                                          "placeholder": t_lazy("musteri_giris.sifre_yer_tutucu"), "required": True}),
    )
    error_messages = {
        "invalid_login": t_lazy("ortak.hata_giris_bilgileri"),
        "inactive": t_lazy("musteri_giris.hata_pasif"),
        "not_customer": t_lazy("musteri_giris.hata_personel_hesabi"),
        "unverified": t_lazy("musteri_giris.hata_dogrulanmamis"),
    }

    def clean_username(self):
        return self.cleaned_data["username"].strip().lower()

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if user.role != User.Role.CUSTOMER:
            raise ValidationError(self.error_messages["not_customer"], code="not_customer")
        if not user.email_verified:
            # Şifre doğru olsa bile üyelik, e-postadaki kod girilene kadar tamamlanmış sayılmaz.
            raise ValidationError(self.error_messages["unverified"], code="unverified")


def stale_unverified_customer(email):
    """Aynı e-postayla başlatılmış ama hiç doğrulanmamış (ve hiç cihaz kaydı olmayan) müşteri hesabı.
    Böyle bir hesap, e-postanın gerçek sahibi yeniden üye olmak istediğinde yenisiyle değiştirilir."""
    return (User.objects.filter(role=User.Role.CUSTOMER, email_verified=False)
            .filter(Q(email__iexact=email) | Q(username__iexact=email))
            .exclude(devices__isnull=False).first())


class CustomerRegisterForm(forms.Form):
    first_name = forms.CharField(label=t_lazy("form.ad"), max_length=60, error_messages={"required": t_lazy("form.adinizi_girin")})
    last_name = forms.CharField(label=t_lazy("form.soyad"), max_length=60, error_messages={"required": t_lazy("form.soyadinizi_girin")})
    email = forms.EmailField(label=t_lazy("form.e_posta"), error_messages={"required": t_lazy("form.e_posta_adresinizi_girin"),
                                                              "invalid": t_lazy("form.gecerli_bir_e_posta_adresi")})
    phone = PhoneField(label=t_lazy("form.telefon"), required=False)
    password1 = forms.CharField(label=t_lazy("form.sifre"), strip=False, error_messages={"required": t_lazy("form.bir_sifre_belirleyin")})
    password2 = forms.CharField(label=t_lazy("form.sifre_tekrar"), strip=False,
                                error_messages={"required": t_lazy("form.sifrenizi_tekrar_girin")})
    accept_terms = forms.BooleanField(
        label=t_lazy("form.kullanim_sartlari"),
        error_messages={"required": t_lazy("form.uye_olmak_icin_kullanim_sartlari")},
    )

    def clean_first_name(self):
        return clean_person_name(self.cleaned_data["first_name"], "Ad")

    def clean_last_name(self):
        return clean_person_name(self.cleaned_data["last_name"], "Soyad")

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if stale_unverified_customer(email) is not None:
            return email  # doğrulanmamış eski deneme: kayıt sırasında yenisiyle değiştirilir
        if User.objects.filter(email__iexact=email).exists() or User.objects.filter(username__iexact=email).exists():
            raise ValidationError(t("form.bu_e_posta_adresiyle_kayitli_2"))
        if accounts.ldap_enabled():
            try:
                if accounts.get_directory().find(email) is not None:
                    raise ValidationError(t("form.bu_e_posta_adresiyle_kayitli_2"))
            except accounts.DirectoryError:
                pass  # dizine ulaşılamıyorsa kayıt sırasında anlaşılır bir hata gösterilir
        return email

    def clean_password1(self):
        password = self.cleaned_data.get("password1", "")
        if len(password) < 12:
            raise ValidationError(t("form.sifre_en_az_12_karakter"))
        return password

    def clean(self):
        cleaned = super().clean()
        p1, p2 = cleaned.get("password1"), cleaned.get("password2")
        if p1 and p2 and p1 != p2:
            self.add_error("password2", t("form.girilen_sifreler_eslesmiyor"))
        elif p1 and "password1" not in self.errors:
            candidate = User(username=cleaned.get("email", ""), email=cleaned.get("email", ""),
                             first_name=cleaned.get("first_name", ""), last_name=cleaned.get("last_name", ""))
            try:
                validate_password(p1, candidate)
            except ValidationError as exc:
                self.add_error("password1", exc)
        return cleaned

    def save(self):
        data = self.cleaned_data
        email = User.objects.normalize_email(data["email"])
        stale = stale_unverified_customer(email)
        if stale is not None:
            accounts.delete_account(stale)  # LDAP açıkken dizin kaydı da silinir
            stale.delete()
        # Üyelik, e-postaya gelen kod girilene kadar tamamlanmaz (email_verified=False → giriş yapılamaz).
        customer = User(username=email, email=email, first_name=data["first_name"], last_name=data["last_name"],
                        phone=data["phone"].strip(), role=User.Role.CUSTOMER, is_temporary_password=False,
                        email_verified=False, language=aktif_dil())   # doğrulama kodu e-postası da bu dilde
        return accounts.create_account(customer, data["password1"])  # LDAP açıkken şifre dizine yazılır


class CustomerProfileForm(forms.Form):
    """Müşteri profili: ad, soyad, telefon ve adres düzenlenir. Adres alanları zorunlu değildir.
    E-posta giriş kimliği olduğu için buradan değiştirilemez."""

    first_name = forms.CharField(label=t_lazy("form.ad"), max_length=60, error_messages={"required": t_lazy("form.adinizi_girin")})
    last_name = forms.CharField(label=t_lazy("form.soyad"), max_length=60, error_messages={"required": t_lazy("form.soyadinizi_girin")})
    phone = PhoneField(label=t_lazy("form.telefon"), required=False)
    city = forms.CharField(label=t_lazy("form.il"), max_length=60, required=False)
    district = forms.CharField(label=t_lazy("form.ilce"), max_length=60, required=False)
    address = forms.CharField(label=t_lazy("form.acik_adres"), max_length=500, required=False, widget=forms.Textarea)

    def clean_first_name(self):
        return clean_person_name(self.cleaned_data["first_name"], "Ad")

    def clean_last_name(self):
        return clean_person_name(self.cleaned_data["last_name"], "Soyad")

    def clean_city(self):
        return " ".join((self.cleaned_data.get("city") or "").split())

    def clean_district(self):
        return " ".join((self.cleaned_data.get("district") or "").split())

    def clean_address(self):
        return (self.cleaned_data.get("address") or "").strip()

    def apply_to(self, user):
        for name in ("first_name", "last_name", "phone", "city", "district", "address"):
            setattr(user, name, self.cleaned_data[name])
        return user


class ForgotForm(forms.Form):
    """Şifre sıfırlama 1. adım: hesaba kayıtlı e-posta (müşteri ve personel akışında ortak)."""

    email = forms.EmailField(label=t_lazy("form.e_posta_adresi"), error_messages={
        "required": t_lazy("form.e_posta_adresinizi_girin"), "invalid": t_lazy("form.gecerli_bir_e_posta_adresi")})

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()


CustomerForgotForm = ForgotForm  # eski ad


class ResetCodeForm(forms.Form):
    """Şifre sıfırlama 2. adım: yalnızca 6 haneli kod. Doğruluğu view içinde (hesap bilgisiyle) denetlenir."""

    code = forms.RegexField(regex=r"^\d{6}$", label=t_lazy("form.6_haneli_e_posta_kodu"), error_messages={
        "required": t_lazy("form.6_haneli_kodu_girin"), "invalid": t_lazy("form.kod_6_haneli_bir_sayi")})

    def clean_code(self):
        return self.cleaned_data["code"].strip()


class ResetPasswordForm(forms.Form):
    """Şifre sıfırlama 3. adım: kod doğrulandıktan sonra yeni şifre."""

    password1 = forms.CharField(label=t_lazy("form.yeni_sifre"), strip=False, error_messages={"required": t_lazy("form.yeni_sifrenizi_girin")})
    password2 = forms.CharField(label=t_lazy("form.yeni_sifre_tekrar_2"), strip=False,
                                error_messages={"required": t_lazy("form.yeni_sifrenizi_tekrar_girin")})

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    def clean_password1(self):
        password = self.cleaned_data.get("password1", "")
        if len(password) < 12:
            raise ValidationError(t("form.sifre_en_az_12_karakter"))
        return password

    def clean(self):
        cleaned = super().clean()
        p1, p2 = cleaned.get("password1"), cleaned.get("password2")
        if p1 and p2 and p1 != p2:
            self.add_error("password2", t("form.girilen_sifreler_eslesmiyor"))
        elif p1 and "password1" not in self.errors and self.user is not None:
            try:
                validate_password(p1, self.user)
            except ValidationError as exc:
                self.add_error("password1", exc)
        return cleaned


# --------------------------------------------------------------------------
# Müşteri portalı: cihaz ön kaydı
# --------------------------------------------------------------------------
from django.conf import settings  # noqa: E402

from .models import Device, DeviceAttachment  # noqa: E402

BRAND_CHOICES = [(b, b) for b in ("ASUS", "Acer", "Apple", "Casper", "Dell", "HP", "Huawei", "Lenovo",
                                  "Monster", "MSI", "Samsung", "Xiaomi")] + [("__other__", t_lazy("form.diger"))]
CARGO_COMPANIES = ["Yurtiçi Kargo", "Aras Kargo", "MNG Kargo", "PTT Kargo", "Sürat Kargo", "UPS", "HepsiJet", "Diğer"]
PHOTO_EXT = {"jpg", "jpeg", "png"}
VIDEO_EXT = {"mp4", "mov"}


def classify_upload(upload):
    """Dosya uzantısına göre 'photo' / 'video' döndürür; desteklenmiyorsa None."""
    ext = upload.name.rsplit(".", 1)[-1].lower() if "." in upload.name else ""
    if ext in PHOTO_EXT:
        return DeviceAttachment.Kind.PHOTO
    if ext in VIDEO_EXT:
        return DeviceAttachment.Kind.VIDEO
    return None


class DeviceRegistrationForm(forms.Form):
    device_type = forms.ChoiceField(label=t_lazy("form.cihaz_turu"), choices=Device.DeviceType.choices,
                                    initial=Device.DeviceType.LAPTOP,
                                    error_messages={"required": t_lazy("form.cihaz_turunu_secin")})
    brand = forms.ChoiceField(label=t_lazy("form.marka"), choices=[("", t_lazy("form.marka_secin"))] + BRAND_CHOICES,
                              error_messages={"required": t_lazy("form.markayi_secin")})
    brand_other = forms.CharField(label=t_lazy("form.marka_adi"), max_length=80, required=False)
    model = forms.CharField(label=t_lazy("form.model"), max_length=120, error_messages={"required": t_lazy("form.cihaz_modelini_girin")})
    serial_number = forms.CharField(label=t_lazy("form.seri_numarasi"), max_length=100, required=False)

    issue_title = forms.CharField(label=t_lazy("form.ariza_basligi"), max_length=150,
                                  error_messages={"required": t_lazy("form.ariza_basligini_girin")})
    issue_description = forms.CharField(label=t_lazy("form.ayrintili_ariza_aciklamasi"), widget=forms.Textarea,
                                        error_messages={"required": t_lazy("form.arizayi_ayrintili_aciklayin")})

    delivery_method = forms.ChoiceField(label=t_lazy("form.teslim_yontemi"), choices=Device.DeliveryMethod.choices,
                                        initial=Device.DeliveryMethod.SELF, widget=forms.RadioSelect,
                                        error_messages={"required": t_lazy("form.teslim_yontemini_secin")})
    contact_phone = PhoneField(label=t_lazy("form.iletisim_telefonu"), required=False)

    return_recipient = forms.CharField(label=t_lazy("form.alici"), max_length=150, required=False)
    return_phone = PhoneField(label=t_lazy("form.telefon"), required=False)
    return_city = forms.CharField(label=t_lazy("form.il"), max_length=60, required=False)
    return_district = forms.CharField(label=t_lazy("form.ilce"), max_length=60, required=False)
    return_address = forms.CharField(label=t_lazy("form.acik_adres"), required=False, widget=forms.Textarea)

    def clean_brand_other(self):
        return self.cleaned_data["brand_other"].strip()

    def clean_return_recipient(self):
        return clean_person_name(self.cleaned_data.get("return_recipient", ""), t("form.alici_adi"))

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("brand") == "__other__" and not cleaned.get("brand_other"):
            self.add_error("brand_other", t("form.marka_adini_girin"))
        if cleaned.get("delivery_method") == Device.DeliveryMethod.CARGO:
            # Her alan için tam cümle (dillerde kelime sırası farklı olduğundan parçalardan kurulmaz)
            messages = {"return_recipient": t("form.alici_adini_girin"), "return_phone": t("form.alici_telefonunu_girin"),
                        "return_city": t("form.ili_girin"), "return_district": t("form.ilceyi_girin"),
                        "return_address": t("form.acik_adresi_girin")}
            for name, message in messages.items():
                if not (cleaned.get(name) or "").strip():
                    self.add_error(name, message)
        return cleaned

    @staticmethod
    def validate_files(uploads):
        """Yüklenen dosyaların listesini denetler; hata metinlerinin listesini döndürür."""
        errors = []
        if len(uploads) > settings.ATTACHMENT_MAX_FILES:
            errors.append(t("form.en_fazla_dosya_ekleyebilirsiniz", ATTACHMENT_MAX_FILES=settings.ATTACHMENT_MAX_FILES))
        for f in uploads:
            kind = classify_upload(f)
            if kind is None:
                errors.append(t("form.desteklenmiyor_jpg_png_mp4_veya", name=f.name))
                continue
            limit_mb = (settings.ATTACHMENT_MAX_PHOTO_MB if kind == DeviceAttachment.Kind.PHOTO
                        else settings.ATTACHMENT_MAX_VIDEO_MB)
            if f.size > limit_mb * 1024 * 1024:
                errors.append(t("form.cok_buyuk_en_fazla_mb", name=f.name, limit_mb=limit_mb))
        return errors

    def save(self, user, uploads=(), actor=None):
        d = self.cleaned_data
        cargo = d["delivery_method"] == Device.DeliveryMethod.CARGO
        brand = d["brand_other"] if d["brand"] == "__other__" else d["brand"]
        phone = d["contact_phone"].strip() or user.phone or (d["return_phone"].strip() if cargo else "")
        device = Device(
            customer=user, customer_name=user.display_name, customer_phone=phone, customer_email=user.email,
            device_type=d["device_type"], brand=brand, model=d["model"].strip(),
            serial_number=d["serial_number"].strip(),
            issue_title=d["issue_title"].strip(), issue_description=d["issue_description"].strip(),
            delivery_method=d["delivery_method"],
            status=Device.Status.AWAITING_CARGO if cargo else Device.Status.PRE_REGISTERED,
            created_by=user,
        )
        if cargo:
            device.return_recipient = d["return_recipient"].strip()
            device.return_phone = d["return_phone"].strip()
            device.return_city = d["return_city"].strip()
            device.return_district = d["return_district"].strip()
            device.return_address = d["return_address"].strip()
        device._actor = actor or user
        device.save()
        for f in uploads:
            DeviceAttachment.objects.create(device=device, file=f, original_name=f.name[:255],
                                            kind=classify_upload(f), size=f.size)
        return device


class AdminDeviceRegistrationForm(forms.Form):
    """Admin › Cihazlar › Yeni cihaz kaydı: servise getirilen cihazı yönetici müşteri adına kaydeder.

    Kayıt «Teslim alındı» durumunda açılır; teknisyen seçilirse iş doğrudan teknisyenin paneline düşer,
    seçilmezse «Yeni kayıtlar» listesinde atama bekler. Takip kodu otomatik üretilir ve müşteriye e-postalanır.
    """

    customer_name = forms.CharField(label=t_lazy("form.ad_soyad"), max_length=150,
                                    error_messages={"required": t_lazy("form.musterinin_ad_soyadini_girin")})
    customer_phone = PhoneField(label=t_lazy("form.telefon"), error_messages={"required": t_lazy("form.musterinin_telefonunu_girin")})
    customer_email = forms.EmailField(label=t_lazy("form.e_posta"), max_length=254,
                                      error_messages={"required": t_lazy("form.takip_kodunun_gonderilecegi_e_posta"),
                                                      "invalid": t_lazy("form.gecerli_bir_e_posta_adresi")})

    device_type = forms.ChoiceField(label=t_lazy("form.kategori"), choices=Device.DeviceType.choices,
                                    initial=Device.DeviceType.LAPTOP,
                                    error_messages={"required": t_lazy("form.cihaz_kategorisini_secin")})
    brand = forms.CharField(label=t_lazy("form.marka"), max_length=80, error_messages={"required": t_lazy("form.markayi_girin")})
    model = forms.CharField(label=t_lazy("form.model"), max_length=120, error_messages={"required": t_lazy("form.cihaz_modelini_girin")})
    serial_number = forms.CharField(label=t_lazy("form.seri_no"), max_length=100, required=False)
    issue_description = forms.CharField(label=t_lazy("form.musterinin_bildirdigi_ariza"), widget=forms.Textarea,
                                        error_messages={"required": t_lazy("form.musterinin_bildirdigi_arizayi_yazin")})
    technician = forms.CharField(label=t_lazy("form.teknisyen_ata"), required=False)
    technician_note = forms.CharField(label=t_lazy("form.teknisyene_not"), required=False, max_length=200,
                                      error_messages={"max_length": t_lazy("form.not_en_fazla_200_karakter")})

    def clean_customer_name(self):
        value = clean_person_name(self.cleaned_data.get("customer_name", ""), "Ad soyad")
        if not value:
            raise ValidationError(t("form.musterinin_ad_soyadini_girin"))
        return value

    def clean_customer_email(self):
        return self.cleaned_data["customer_email"].strip().lower()

    def clean_brand(self):
        value = " ".join(self.cleaned_data.get("brand", "").split())
        if not value:
            raise ValidationError(t("form.markayi_girin"))
        return value

    def clean_model(self):
        value = " ".join(self.cleaned_data.get("model", "").split())
        if not value:
            raise ValidationError(t("form.cihaz_modelini_girin"))
        return value

    def clean_issue_description(self):
        value = self.cleaned_data.get("issue_description", "").strip()
        if not value:
            raise ValidationError(t("form.musterinin_bildirdigi_arizayi_yazin"))
        return value

    def clean_technician(self):
        """Boş = şimdilik atama yok. Dolu ise yalnızca atanabilir (aktif, izinde olmayan) bir teknisyen olabilir."""
        raw = (self.cleaned_data.get("technician") or "").strip()
        if not raw:
            return None
        from .staffing import assignable_technicians  # döngüsel içe aktarmayı önlemek için burada
        row = next((r for r in assignable_technicians() if str(r["tech"].pk) == raw), None)
        if row is None or not row["available"]:
            raise ValidationError(t("form.secilen_teknisyene_su_an_is"))
        return row["tech"]

    validate_files = staticmethod(DeviceRegistrationForm.validate_files)

    def save(self, admin, uploads=()):
        """Cihaz kaydını oluşturur (takip kodu otomatik). E-posta gönderimini çağıran taraf yapar (_skip_email)."""
        d = self.cleaned_data
        # Aynı e-postayla kayıtlı bir müşteri hesabı varsa kayıt o hesaba bağlanır; müşteri kodu portalında da görür.
        account = User.objects.filter(role=User.Role.CUSTOMER, email__iexact=d["customer_email"]).first()
        device = Device(
            customer=account, customer_name=d["customer_name"], customer_phone=d["customer_phone"],
            customer_email=d["customer_email"], device_type=d["device_type"], brand=d["brand"], model=d["model"],
            serial_number=d["serial_number"].strip(), issue_description=d["issue_description"],
            delivery_method=Device.DeliveryMethod.SELF, status=Device.Status.RECEIVED, created_by=admin,
        )
        technician = d.get("technician")
        if technician is not None:
            device.technician = technician
            device._assign_note = (d.get("technician_note") or "").strip()  # teknisyenin bildirimine ve işlem kaydına eklenir
            device.clean()  # pasif / izinli teknisyen denetimi (Device.clean)
        else:
            device._no_auto_assign = True  # yönetici «Şimdilik atama yapma» dedi: otomatik atama yapılmaz
        device._actor = admin
        device._skip_email = True
        device._history_note = f"Kayıt yönetici tarafından servis kabulünde oluşturuldu ({admin.display_name})"
        device.save()
        for f in uploads:
            DeviceAttachment.objects.create(device=device, file=f, original_name=f.name[:255],
                                            kind=classify_upload(f), size=f.size)
        return device


class CargoSentForm(forms.Form):
    """Müşterinin «Kargoya verdim» bildirimi."""

    cargo_company = forms.ChoiceField(label=t_lazy("form.kargo_firmasi"), choices=[(c, c) for c in CARGO_COMPANIES],
                                      error_messages={"required": t_lazy("form.kargo_firmasini_secin")})
    cargo_tracking_code = forms.CharField(label=t_lazy("form.kargo_takip_numarasi"), max_length=60,
                                          error_messages={"required": t_lazy("form.kargo_takip_numarasini_girin")})

    def clean_cargo_tracking_code(self):
        return self.cleaned_data["cargo_tracking_code"].strip()


# --------------------------------------------------------------------------
# Admin › Stok Depo
# --------------------------------------------------------------------------
def parse_tr_money(raw):
    """«1.450,50», «1450,5», «1450.50», «180 ₺» gibi girişleri Decimal'e çevirir. Geçersizse ValueError."""
    text = re.sub(r"[₺\s]|TL", "", (raw or "").strip(), flags=re.I)
    if not text:
        return Decimal("0.00")
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", text):  # 1.450 -> binlik ayracı
        text = text.replace(".", "")
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise ValueError(text)
    if value < 0 or value >= Decimal("100000000") or value.as_tuple().exponent < -2:
        raise ValueError(text)
    return value.quantize(Decimal("0.01"))


class StockPartForm(forms.Form):
    """Yeni parça ve parça düzenleme formu (aynı sayfa)."""
    code = forms.CharField(label=t_lazy("form.stok_kodu"), max_length=50,
                           widget=forms.TextInput(attrs={"placeholder": t_lazy("form.orn_usb_c_skt"), "autocomplete": "off"}),
                           error_messages={"required": t_lazy("form.stok_kodu_zorunlu")})
    name = forms.CharField(label=t_lazy("form.parca_adi"), max_length=150,
                           widget=forms.TextInput(attrs={"placeholder": t_lazy("form.orn_usb_c_sarj_soketi"), "autocomplete": "off"}),
                           error_messages={"required": t_lazy("form.parca_adi_zorunlu")})
    quantity = forms.IntegerField(label=t_lazy("form.baslangic_adedi"), required=False, min_value=0, max_value=1000000,
                                  widget=forms.NumberInput(attrs={"placeholder": "0", "min": "0"}),
                                  error_messages={"invalid": t_lazy("form.gecerli_bir_adet_girin"), "min_value": t_lazy("form.adet_eksi_olamaz")})
    critical_level = forms.IntegerField(label=t_lazy("form.minimum_stok_seviyesi"), required=False, min_value=0, max_value=1000000,
                                        widget=forms.NumberInput(attrs={"placeholder": "1", "min": "0"}),
                                        error_messages={"invalid": t_lazy("form.gecerli_bir_seviye_girin"), "min_value": t_lazy("form.seviye_eksi_olamaz")})
    unit_price = forms.CharField(label=t_lazy("form.birim_fiyat"), required=False, max_length=20,
                                 widget=forms.TextInput(attrs={"placeholder": "0,00 ₺", "inputmode": "decimal", "autocomplete": "off"}))

    def __init__(self, *args, instance=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance = instance
        if instance is not None:
            self.fields["quantity"].label = "Mevcut adet"
            if not self.is_bound:
                self.initial = {"code": instance.code, "name": instance.name, "quantity": instance.quantity,
                                "critical_level": instance.critical_level,
                                "unit_price": f"{instance.unit_price:.2f}".replace(".", ",")}

    def clean_code(self):
        code = self.cleaned_data["code"].strip().upper()
        if not code:
            raise ValidationError(t("form.stok_kodu_zorunlu"))
        clash = StockPart.objects.filter(code__iexact=code)
        if self.instance is not None:
            clash = clash.exclude(pk=self.instance.pk)
        other = clash.first()
        if other:
            raise ValidationError(t("form.bu_stok_kodu_arsivlenmis_bir") if not other.is_active
                                  else t("form.bu_stok_koduyla_kayitli_bir"))
        return code

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if not name:
            raise ValidationError(t("form.parca_adi_zorunlu"))
        return name

    def clean_quantity(self):
        value = self.cleaned_data.get("quantity")
        if value is None:
            if self.instance is not None:
                raise ValidationError(t("form.mevcut_adedi_girin"))
            return 0
        return value

    def clean_critical_level(self):
        value = self.cleaned_data.get("critical_level")
        return 1 if value is None else value

    def clean_unit_price(self):
        try:
            return parse_tr_money(self.cleaned_data.get("unit_price"))
        except ValueError:
            raise ValidationError(t("form.gecerli_bir_fiyat_girin_orn"))


class StockEntryForm(forms.Form):
    """Parça detay sayfasındaki «Stok girişi» kutusu."""
    quantity = forms.IntegerField(label=t_lazy("form.adet"), min_value=1, max_value=1000000,
                                  widget=forms.NumberInput(attrs={"placeholder": "10", "min": "1"}),
                                  error_messages={"required": t_lazy("form.giris_adedini_yazin"), "invalid": t_lazy("form.gecerli_bir_adet_girin"),
                                                  "min_value": t_lazy("form.adet_en_az_1_olmali")})
    note = forms.CharField(label=t_lazy("form.not_istege_bagli"), required=False, max_length=255,
                           widget=forms.TextInput(attrs={"placeholder": t_lazy("form.tedarikci_siparisi")}))


class StockRequestForm(forms.Form):
    """Teknisyen › Stok Depo › Yeni parça talebi."""

    part_name = forms.CharField(label=t_lazy("form.parca_adi"), max_length=150,
                                widget=forms.TextInput(attrs={"placeholder": t_lazy("form.talep_edeceginiz_parcayi_yazin"), "maxlength": 150}),
                                error_messages={"required": t_lazy("form.talep_edeceginiz_parcanin_adini_yazin")})
    quantity = forms.IntegerField(label=t_lazy("form.talep_edilen_miktar_adet"), min_value=1, max_value=999,
                                  widget=forms.NumberInput(attrs={"placeholder": t_lazy("form.adet_girin"), "min": 1, "max": 999,
                                                                  "inputmode": "numeric"}),
                                  error_messages={"required": t_lazy("form.talep_edilen_adedi_girin"),
                                                  "invalid": t_lazy("form.adet_tam_sayi_olmalidir"),
                                                  "min_value": t_lazy("form.en_az_1_adet_talep"),
                                                  "max_value": t_lazy("form.tek_talepte_en_fazla_999")})
    note = forms.CharField(label=t_lazy("form.not"), required=False, max_length=300,
                           widget=forms.Textarea(attrs={"rows": 3, "maxlength": 300,
                                                        "placeholder": t_lazy("form.ihtiyacinizla_ilgili_kisa_bir_aciklama")}))

    def clean_part_name(self):
        name = " ".join(self.cleaned_data["part_name"].split())
        if len(name) < 2:
            raise ValidationError(t("form.parca_adi_en_az_2"))
        return name

    def clean_note(self):
        return " ".join((self.cleaned_data.get("note") or "").split())


class ProfilePasswordForm(ForcedPasswordChangeForm):
    """Profil › Şifreyi değiştir: mevcut (kalıcı) şifre + yeni şifre. Doğrulama ve kayıt LDAP uyumludur."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["old_password"].label = t("form.eski_sifre")
        self.error_messages = {**self.error_messages, "password_incorrect": t("form.eski_sifre_hatali")}
        for name in ("old_password", "new_password1", "new_password2"):
            self.fields[name].widget.attrs["placeholder"] = "••••••••"

    def clean_new_password1(self):
        password = self.cleaned_data.get("new_password1")
        old = self.data.get("old_password", "")
        if password and old and password == old:
            raise ValidationError(t("form.yeni_sifre_eski_sifreyle_ayni"))
        return password


class LeaveRequestForm(LeaveForm):
    """Teknisyen › Profil › İzin talebi: yönetici onayına gider (Onay bekliyor)."""

    phone = forms.CharField(label=t_lazy("form.telefon"), required=False, max_length=20,
                            widget=forms.TextInput(attrs={"placeholder": "05XX XXX XX XX", "inputmode": "tel", "maxlength": 20}),
                            help_text=t_lazy("form.izin_suresince_ulasilabileceginiz_numara"))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["leave_type"].label = t("form.izin_turu")
        self.fields["description"].widget.attrs["placeholder"] = t("form.istege_bagli")
        self.fields["start_date"].error_messages["required"] = t("form.takvimden_baslangic_ve_bitis_tarihini")
        self.fields["end_date"].error_messages["required"] = t("form.takvimden_bitis_tarihini_secin")

    def clean_phone(self):
        phone = (self.cleaned_data.get("phone") or "").strip()
        if not phone:
            return ""
        formatted = normalize_phone(phone)
        if formatted is None:
            raise ValidationError(PHONE_ERROR, code="invalid")
        return formatted


class _NoEchoTextInput(forms.TextInput):
    """Hatalı gönderimde değeri sayfaya geri yazmaz (kart numarası yanıtta tekrar görünmesin)."""

    def format_value(self, value):
        return None


class PaymentForm(forms.Form):
    """Online ödeme (simülasyon) › Kart + fatura bilgileri. Kart numarası / CVV hiçbir yerde saklanmaz."""

    holder_name = forms.CharField(label=t_lazy("form.kart_uzerindeki_ad_soyad"), max_length=100,
                                  widget=forms.TextInput(attrs={"autocomplete": "cc-name", "placeholder": t_lazy("form.ayse_yilmaz")}),
                                  error_messages={"required": t_lazy("form.kart_uzerindeki_adi_yazin")})
    card_number = forms.CharField(label=t_lazy("form.kart_numarasi"), max_length=23,
                                  widget=_NoEchoTextInput(attrs={"autocomplete": "cc-number", "inputmode": "numeric",
                                                                "placeholder": "•••• •••• •••• ••••"}),
                                  error_messages={"required": t_lazy("form.kart_numarasini_yazin")})
    expiry = forms.CharField(label=t_lazy("form.son_kullanma_tarihi"), max_length=7,
                             widget=forms.TextInput(attrs={"autocomplete": "cc-exp", "inputmode": "numeric", "placeholder": t_lazy("form.aa_yy")}),
                             error_messages={"required": t_lazy("form.son_kullanma_tarihini_yazin")})
    cvv = forms.CharField(label=t_lazy("form.cvv"), max_length=4,
                          widget=forms.PasswordInput(attrs={"autocomplete": "cc-csc", "inputmode": "numeric", "placeholder": "•••"}),
                          error_messages={"required": t_lazy("form.cvv_kodunu_yazin")})
    billing_name = forms.CharField(label=t_lazy("form.ad_soyad"), max_length=150, error_messages={"required": t_lazy("form.fatura_icin_ad_soyad_yazin")})
    billing_phone = forms.CharField(label=t_lazy("form.telefon"), max_length=20,
                                    widget=forms.TextInput(attrs={"inputmode": "tel", "placeholder": "05XX XXX XX XX"}),
                                    error_messages={"required": t_lazy("form.telefon_numarasini_yazin")})
    billing_address = forms.CharField(label=t_lazy("form.fatura_adresi"), max_length=300,
                                      widget=forms.Textarea(attrs={"rows": 2, "maxlength": 300}),
                                      error_messages={"required": t_lazy("form.fatura_adresini_yazin")})
    accept = forms.BooleanField(error_messages={"required": t_lazy("form.devam_etmek_icin_servis_ve")})

    def clean_holder_name(self):
        return clean_person_name(self.cleaned_data["holder_name"], t("form.kart_uzerindeki_ad")).upper()

    def clean_card_number(self):
        from .payments import luhn_ok
        digits = "".join(ch for ch in self.cleaned_data["card_number"] if ch.isdigit())
        if not 13 <= len(digits) <= 19 or not luhn_ok(digits):
            raise ValidationError(t("form.gecerli_bir_kart_numarasi_girin"))
        return digits

    def clean_expiry(self):
        raw = "".join(ch for ch in self.cleaned_data["expiry"] if ch.isdigit())
        if len(raw) != 4 or not 1 <= int(raw[:2]) <= 12:
            raise ValidationError(t("form.son_kullanma_tarihini_aa_yy"))
        month, year = int(raw[:2]), 2000 + int(raw[2:])
        today = timezone.localdate()
        if (year, month) < (today.year, today.month):
            raise ValidationError(t("form.kartinizin_son_kullanma_tarihi_gecmis"))
        return f"{month:02d}/{year % 100:02d}"

    def clean_cvv(self):
        cvv = self.cleaned_data["cvv"].strip()
        if not (cvv.isdigit() and len(cvv) in (3, 4)):
            raise ValidationError(t("form.cvv_3_ya_da_4"))
        return cvv

    def clean_billing_name(self):
        return clean_person_name(self.cleaned_data["billing_name"], "Ad soyad")

    def clean_billing_phone(self):
        formatted = normalize_phone(self.cleaned_data["billing_phone"])
        if formatted is None:
            raise ValidationError(PHONE_ERROR, code="invalid")
        return formatted

    def clean_billing_address(self):
        address = " ".join(self.cleaned_data["billing_address"].split())
        if len(address) < 10:
            raise ValidationError(t("form.fatura_adresini_eksiksiz_yazin"))
        return address


class ContactForm(forms.Form):
    """«Bize ulaşın»: üye olmadan da gönderilebilir. E-posta zorunlu (cevap e-postayla gider), telefon isteğe bağlı."""
    name = forms.CharField(label=t_lazy("iletisim.form.ad"), max_length=100)
    email = forms.EmailField(label=t_lazy("iletisim.form.eposta"), max_length=254)
    phone = PhoneField(label=t_lazy("iletisim.form.telefon"), required=False)
    subject = forms.ChoiceField(label=t_lazy("iletisim.form.konu"), choices=ContactMessage.Subject.choices)
    message = forms.CharField(label=t_lazy("iletisim.form.mesaj"), min_length=10, max_length=3000,
                              widget=forms.Textarea)
    consent = forms.BooleanField(label=t_lazy("iletisim.form.onay"),
                                 error_messages={"required": t_lazy("iletisim.form.onay_zorunlu")})
    # Bal küpü: insanlar görmez (CSS ile gizli); dolduran bot sayılır, mesaj kaydedilmez
    website = forms.CharField(required=False, max_length=200)

    def clean_name(self):
        name = clean_person_name(self.cleaned_data["name"], t("iletisim.form.ad"))
        if len(name) < 2:
            raise ValidationError(t("iletisim.form.ad_kisa"))
        return name

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()

    def clean_message(self):
        return self.cleaned_data["message"].strip()

    @property
    def is_bot(self):
        return bool(self.cleaned_data.get("website"))
