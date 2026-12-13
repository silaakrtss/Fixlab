import datetime
import mimetypes
from datetime import timedelta
from functools import wraps

from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.conf import settings
from django.contrib.auth.views import LoginView, LogoutView
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, F, Max, Q, Sum
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render, resolve_url
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import number_format
from django.views.decorators.http import require_GET, require_POST

from . import accounts
from . import ai
from .approvals import create_stock_request, decide_leave, decide_part_request, decide_stock_request
from .forms import LeaveRequestForm, PaymentForm, ProfilePasswordForm, StockRequestForm
from . import payments
from . import reports
from .templatetags.fixlab_tags import money as money_text
from .models import PaymentAttempt
from .forms import (AdminDeviceRegistrationForm, CargoSentForm, ContactForm, CustomerLoginForm, CustomerProfileForm, CustomerRegisterForm, DeviceRegistrationForm,
                    ForcedPasswordChangeForm, ForgotForm, LeaveForm, LoginForm, ResetCodeForm, ResetPasswordForm,
                    StaffCreateForm, StockEntryForm, StockPartForm, CARGO_COMPANIES)
from . import cargo as cargo_flow
from . import contact as contact_flow
from .cargo import CargoError, PIPELINE_TARGETS
from .context_processors import new_devices_filter
from .i18n import M, aktif_dil, ay_kisa, t, t_lazy, tum_dillerde
from .models import (AuditLog, ContactMessage, Device, DeviceAttachment, Notification, NotificationPreference, PartRequest,
                     StockMovement, StockPart, StockRequest, TechnicianLeave, User)
from .notifications import notify_admins, visible_notifications
from .phone import pretty_phone
from .staffing import (DONE_STATUSES, OPEN_STATUSES, assign_block_reason, assign_device, assignable_technicians, cancel_leave, grant_leave, leave_calendar,
                       open_job_count, technician_rows, transfer_open_jobs, turkish_sort_key, update_leave)
from .staffing import delete_or_archive as delete_or_archive_staff
from .stock import StockError, add_stock, adjust_stock, delete_or_archive
from .timeline import build_stages, phase_of, status_note, status_tone
from .services import (RESET_COOLDOWN_SECONDS, check_reset_code, check_verification_code, consume_reset_codes,
                       consume_verification_codes, issue_reset_code, issue_verification_code, provision_user,
                       reset_credentials)
from .utils import get_client_ip, link_guest_devices, log_action, mask_email, send_device_registered_email


def role_home_url(user):
    return {
        User.Role.ADMIN: "core:admin_dashboard",
        User.Role.TECHNICIAN: "core:technician_dashboard",
    }.get(user.role, "core:customer_home")


def role_required(*roles):
    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if request.user.role not in roles:
                raise PermissionDenied
            return view(request, *args, **kwargs)
        if tuple(roles) == (User.Role.CUSTOMER,):
            # Yalnızca müşteri sayfaları: giriş yapılmamışsa müşteri giriş ekranına (girişten sonra aynı sayfaya döner).
            return login_required(wrapper, login_url="core:customer_login")
        return login_required(wrapper)
    return decorator


# --- Dil seçimi (TR / EN) ----------------------------------------------------
def dil_degistir(request, kod):
    """Seçilen dili çereze yazar ve kullanıcıyı bulunduğu sayfaya geri gönderir (?next=...)."""
    from django.http import Http404
    from django.utils.http import url_has_allowed_host_and_scheme

    from . import i18n

    if not i18n.gecerli_dil(kod):
        raise Http404
    hedef = request.GET.get("next") or request.META.get("HTTP_REFERER") or ""
    if not url_has_allowed_host_and_scheme(hedef, allowed_hosts={request.get_host()},
                                           require_https=request.is_secure()):
        hedef = resolve_url("core:home")
    response = redirect(hedef)
    if request.user.is_authenticated:
        # Bildirim ve e-postalar da bu dilde yazılsın diye seçim hesapta saklanır.
        User.objects.filter(pk=request.user.pk).update(language=i18n.gecerli_dil(kod))
    response.set_cookie(i18n.CEREZ, i18n.gecerli_dil(kod), max_age=365 * 24 * 60 * 60, samesite="Lax",
                        secure=request.is_secure())
    return response


# --- Giriş / çıkış / yönlendirme -------------------------------------------
class FixlabLoginView(LoginView):
    template_name = "core/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True


class CustomerLoginView(LoginView):
    template_name = "core/customer_login.html"
    authentication_form = CustomerLoginForm
    redirect_authenticated_user = True

    def form_invalid(self, form):
        # Şifresi doğru ama e-postasını henüz doğrulamamış müşteri: yeni kod gönderilip doğrulama sayfasına alınır.
        if any(e.code == "unverified" for e in form.non_field_errors().as_data()):
            email = (form.cleaned_data.get("username") or "").strip().lower()
            user = _signup_user(email)
            if user is not None:
                self.request.session[SIGNUP_EMAIL] = user.email
                _send_signup_code(self.request, user)
                messages.info(self.request, t("musteri_giris.dogrulama_kodu_gonderildi"))
                return redirect("core:customer_verify")
        return super().form_invalid(form)


class FixlabLogoutView(LogoutView):
    """Müşteri çıkışında müşteri giriş ekranına, personel çıkışında personel girişine döner."""

    def dispatch(self, request, *args, **kwargs):
        user = request.user
        self._was_customer = user.is_authenticated and user.role == User.Role.CUSTOMER
        return super().dispatch(request, *args, **kwargs)

    def get_default_redirect_url(self):
        if getattr(self, "_was_customer", False):
            return resolve_url("core:customer_login")
        return super().get_default_redirect_url()


# --- Üyelik e-posta doğrulaması: üye ol -> e-postaya 6 haneli kod -> kod girilince üyelik tamamlanır ------
SIGNUP_EMAIL = "signup_email"
SIGNUP_SENT_AT = "signup_sent_at"


def _signup_user(email):
    """E-postası henüz doğrulanmamış müşteri hesabı (yoksa None)."""
    if not email:
        return None
    return User.objects.filter(email__iexact=email, role=User.Role.CUSTOMER, email_verified=False,
                               is_active=True).first()


def _send_signup_code(request, user, force=False):
    """Doğrulama kodunu yollar; arka arkaya istekleri bekleme süresiyle sınırlar. Dönüş: sent|failed|limit|wait."""
    now = timezone.now().timestamp()
    if not force and now - request.session.get(SIGNUP_SENT_AT, 0) < RESET_COOLDOWN_SECONDS:
        return "wait"
    request.session[SIGNUP_SENT_AT] = now
    return issue_verification_code(user, request=request)


def customer_register(request):
    if request.user.is_authenticated:
        return redirect("core:home")
    form = CustomerRegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            customer = form.save()
        except accounts.DirectoryConflict:
            form.add_error("email", t("ekran.bu_e_posta_adresiyle_kayitli"))
        except accounts.DirectoryError:
            form.add_error(None, DIRECTORY_DOWN)
        else:
            log_action(AuditLog.Action.CREATE, user=customer, request=request, target=customer,
                       description=f"Müşteri hesabı oluşturuldu (e-posta doğrulaması bekliyor): {customer.email}")
            request.session[SIGNUP_EMAIL] = customer.email
            result = _send_signup_code(request, customer, force=True)
            if result == "sent":
                messages.success(request, t("ekran.dogrulama_kodu_e_posta_adresinize"))
            else:
                messages.warning(request, t("ekran.hesabiniz_olusturuldu_ancak_dogrulama_ko"))
            return redirect("core:customer_verify")
    return render(request, "core/customer_register.html", {"form": form})


def customer_verify(request):
    """Üyelik adımı 2: e-postaya gelen 6 haneli kodu doğrula; doğruysa üyelik tamamlanır."""
    if request.user.is_authenticated:
        return redirect("core:home")
    email = request.session.get(SIGNUP_EMAIL)
    if not email:
        return redirect("core:customer_register")
    user = _signup_user(email)
    if user is None:  # zaten doğrulanmış (ya da hesap yok)
        request.session.pop(SIGNUP_EMAIL, None)
        return redirect("core:customer_login")
    form = ResetCodeForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if check_verification_code(user, form.cleaned_data["code"]) is None:
            form.add_error("code", t("ekran.kod_hatali_veya_suresi_dolmus"))
        else:
            user.email_verified = True
            user.save(update_fields=["email_verified"])
            consume_verification_codes(user)
            link_guest_devices(user, request=request)   # serviste hesapsız açılmış kayıtları hesaba bağla
            request.session.pop(SIGNUP_EMAIL, None)
            request.session.pop(SIGNUP_SENT_AT, None)
            log_action(AuditLog.Action.UPDATE, user=user, request=request, target=user,
                       description=f"Müşteri e-postasını doğruladı, üyelik tamamlandı: {user.email}")
            messages.success(request, t("ekran.e_posta_adresiniz_dogrulandi_uyeliginiz"))
            return redirect("core:customer_login")
    return render(request, "core/customer_verify.html", {
        "form": form, "masked_email": mask_email(email),
        "resend_url": reverse("core:customer_verify_resend"), "register_url": reverse("core:customer_register"),
        "login_url": reverse("core:customer_login"),
    })


@require_POST
def customer_verify_resend(request):
    email = request.session.get(SIGNUP_EMAIL)
    user = _signup_user(email)
    if user is None:
        return redirect("core:customer_register" if not email else "core:customer_login")
    result = _send_signup_code(request, user)
    if result == "sent":
        messages.info(request, t("ekran.yeni_dogrulama_kodu_e_posta"))
    elif result == "wait":
        messages.warning(request, RESET_WAIT)
    elif result == "limit":
        messages.warning(request, t("ekran.cok_fazla_kod_istediniz_lutfen"))
    else:
        messages.warning(request, t("ekran.kod_su_anda_gonderilemedi_lutfen"))
    return redirect("core:customer_verify")


# --- Şifre sıfırlama (müşteri + personel): e-posta -> 6 haneli kod -> yeni şifre ------
# Üç ayrı adım, üç ayrı sayfa: 1) e-posta  2) kod doğrulama  3) yeni şifre.
# Yeni şifre sayfasına yalnızca kodu doğrulamış oturum girebilir.
DIRECTORY_DOWN = t_lazy("ekran.kimlik_dogrulama_sunucusuna_su_anda")
RESET_INFO = t_lazy("ekran.bu_e_posta_adresine_bagli")
RESET_WAIT = t_lazy("ekran.yeni_kod_istemeden_once_lutfen")


class ResetFlow:
    """Bir hesap grubunun (müşteri / personel) sıfırlama akışı: hangi roller, hangi adresler, hangi sayfalar."""

    def __init__(self, prefix, roles, urls, templates, scope_label, login_label, audit_text):
        self.roles = roles
        self.urls = urls              # forgot / code / password / resend / login  (URL adları)
        self.templates = templates    # forgot / code / password
        self.scope_label = scope_label
        self.login_label = login_label
        self.audit_text = audit_text
        self.k_email = f"{prefix}_email"
        self.k_sent = f"{prefix}_sent_at"
        self.k_ok = f"{prefix}_verified"   # kodu doğrulanmış PasswordResetCode kaydının numarası

    def find(self, email):
        return User.objects.filter(email__iexact=email, role__in=self.roles, is_active=True).first()

    def clear(self, request):
        for key in (self.k_email, self.k_sent, self.k_ok):
            request.session.pop(key, None)

    def send_code_if_allowed(self, request, email):
        """Hesap varsa kod yollar. Hesabın var olup olmadığı dışarıya belli edilmez.
        Dönüş: bekleme süresi dolmadıysa False."""
        now = timezone.now().timestamp()
        sent_at = request.session.get(self.k_sent, {})  # {e-posta: zaman}
        if now - sent_at.get(email, 0) < RESET_COOLDOWN_SECONDS:
            return False
        sent_at = {k: v for k, v in sent_at.items() if now - v < RESET_COOLDOWN_SECONDS}
        sent_at[email] = now
        request.session[self.k_sent] = sent_at
        request.session.pop(self.k_ok, None)  # yeni kod istendi: önceki doğrulama geçersiz
        user = self.find(email)
        if user:
            issue_reset_code(user, request=request)
        return True

    def verified_record(self, request, user):
        """Oturumda doğrulanmış ve hâlâ geçerli (kullanılmamış, süresi dolmamış) kod kaydı; yoksa None."""
        record_id = request.session.get(self.k_ok)
        if not record_id or user is None:
            return None
        return user.reset_codes.filter(pk=record_id, used_at__isnull=True, expires_at__gt=timezone.now()).first()


CUSTOMER_RESET = ResetFlow(
    prefix="reset", roles=(User.Role.CUSTOMER,),
    urls={"forgot": "core:customer_forgot", "code": "core:customer_reset_code",
          "password": "core:customer_reset_password", "resend": "core:customer_resend_code",
          "login": "core:customer_login"},
    templates={"forgot": "core/customer_forgot.html", "code": "core/customer_reset.html",
               "password": "core/customer_new_password.html"},
    scope_label=t_lazy("ekran.musteri_hesabi"), login_label=t_lazy("ekran.musteri_girisine_don"),
    audit_text="Müşteri şifresi e-posta kodu ile yenilendi")

STAFF_RESET = ResetFlow(
    prefix="staff_reset", roles=(User.Role.ADMIN, User.Role.TECHNICIAN),
    urls={"forgot": "core:staff_forgot", "code": "core:staff_reset_code",
          "password": "core:staff_reset_password", "resend": "core:staff_resend_code",
          "login": "core:login"},
    templates={"forgot": "core/staff_forgot.html", "code": "core/staff_reset_code.html",
               "password": "core/staff_new_password.html"},
    scope_label=t_lazy("ekran.personel_hesabi"), login_label=t_lazy("ekran.personel_girisine_don"),
    audit_text="Personel şifresi e-posta kodu ile yenilendi")


def _reset_context(flow, **extra):
    return {"scope_label": flow.scope_label, "login_label": flow.login_label,
            "forgot_url": reverse(flow.urls["forgot"]), "resend_url": reverse(flow.urls["resend"]),
            "login_url": reverse(flow.urls["login"]), **extra}


def _reset_forgot(request, flow):
    """1. adım: e-posta adresi -> kod gönder."""
    if request.user.is_authenticated:
        return redirect("core:home")
    form = ForgotForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        email = form.cleaned_data["email"]
        request.session.pop(flow.k_ok, None)
        request.session[flow.k_email] = email
        if flow.send_code_if_allowed(request, email):
            messages.info(request, RESET_INFO)
        else:
            messages.warning(request, RESET_WAIT)
        return redirect(flow.urls["code"])
    return render(request, flow.templates["forgot"], _reset_context(flow, form=form))


def _reset_code(request, flow):
    """2. adım: yalnızca 6 haneli kodu doğrula. Doğruysa yeni şifre sayfasına geç."""
    if request.user.is_authenticated:
        return redirect("core:home")
    email = request.session.get(flow.k_email)
    if not email:
        return redirect(flow.urls["forgot"])
    user = flow.find(email)
    form = ResetCodeForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        record = check_reset_code(user, form.cleaned_data["code"]) if user else None
        if record is None:
            form.add_error("code", t("ekran.kod_hatali_veya_suresi_dolmus"))
        else:
            request.session[flow.k_ok] = record.pk
            return redirect(flow.urls["password"])
    return render(request, flow.templates["code"], _reset_context(flow, form=form, masked_email=mask_email(email)))


def _reset_password(request, flow):
    """3. adım: kod doğrulandıysa yeni şifre belirlet."""
    if request.user.is_authenticated:
        return redirect("core:home")
    email = request.session.get(flow.k_email)
    if not email:
        return redirect(flow.urls["forgot"])
    user = flow.find(email)
    if flow.verified_record(request, user) is None:
        request.session.pop(flow.k_ok, None)
        messages.warning(request, t("ekran.once_e_postaniza_gelen_dogrulama"))
        return redirect(flow.urls["code"])
    form = ResetPasswordForm(request.POST or None, user=user)
    if request.method == "POST" and form.is_valid():
        try:
            accounts.apply_password(user, form.cleaned_data["password1"])  # LDAP açıkken şifre dizine yazılır
        except accounts.DirectoryError:
            form.add_error(None, DIRECTORY_DOWN)
            return render(request, flow.templates["password"], _reset_context(flow, form=form, masked_email=mask_email(email)))
        user.is_temporary_password = False  # kendi belirlediği şifre kalıcıdır
        user.save(update_fields=["password", "is_temporary_password"])
        consume_reset_codes(user)
        flow.clear(request)
        log_action(AuditLog.Action.PASSWORD_CHANGE, user=user, request=request, target=user,
                   description=flow.audit_text)
        messages.success(request, t("ekran.sifreniz_yenilendi_yeni_sifrenizle_giris"))
        return redirect(flow.urls["login"])
    return render(request, flow.templates["password"], _reset_context(flow, form=form, masked_email=mask_email(email)))


@require_POST
def _reset_resend(request, flow):
    email = request.session.get(flow.k_email)
    if not email:
        return redirect(flow.urls["forgot"])
    if flow.send_code_if_allowed(request, email):
        messages.info(request, RESET_INFO)
    else:
        messages.warning(request, RESET_WAIT)
    return redirect(flow.urls["code"])


def customer_forgot(request):
    return _reset_forgot(request, CUSTOMER_RESET)


def customer_reset_code(request):
    return _reset_code(request, CUSTOMER_RESET)


def customer_reset_password(request):
    return _reset_password(request, CUSTOMER_RESET)


def customer_resend_code(request):
    return _reset_resend(request, CUSTOMER_RESET)


def staff_forgot(request):
    return _reset_forgot(request, STAFF_RESET)


def staff_reset_code(request):
    return _reset_code(request, STAFF_RESET)


def staff_reset_password(request):
    return _reset_password(request, STAFF_RESET)


def staff_resend_code(request):
    return _reset_resend(request, STAFF_RESET)


ABOUT_VIDEO = "core/videos/hakkimizda.mp4"
ABOUT_POSTER = "core/videos/hakkimizda.jpg"


def _about_video_context():
    """«Hakkımızda» videosu: dosya static klasörüne konduysa gösterilir, yoksa alan hiç çıkmaz."""
    from django.contrib.staticfiles import finders
    if not finders.find(ABOUT_VIDEO):
        return {"about_video": ""}
    return {"about_video": ABOUT_VIDEO, "about_poster": ABOUT_POSTER if finders.find(ABOUT_POSTER) else ""}


def landing(request):
    """Açılış (tanıtım) sayfası: logoya tıklanınca giriş yapmış olsun olmasın herkese gösterilir.
    Slayt düğmeleri müşteri sayfalarına gider; giriş yapmış personel bunun yerine kendi paneline yönlenir."""
    staff_visitor = request.user.is_authenticated and request.user.role != User.Role.CUSTOMER
    return render(request, "core/landing.html", {"staff_visitor": staff_visitor, **_about_video_context()})


def home(request):
    """Giriş yapmış kullanıcı rol sayfasına gider; ziyaretçiye açılış (tanıtım) sayfası gösterilir."""
    if request.user.is_authenticated:
        return redirect(role_home_url(request.user))
    return render(request, "core/landing.html", _about_video_context())


@login_required
def force_password_change(request):
    user = request.user
    if not user.is_temporary_password:
        return redirect(role_home_url(user))

    form = ForcedPasswordChangeForm(user, request.POST or None)
    saved = False
    if request.method == "POST" and form.is_valid():
        try:
            user = form.save(commit=False)  # LDAP açıkken yeni şifre dizine yazılır
            saved = True
        except accounts.DirectoryError:
            form.add_error(None, DIRECTORY_DOWN)
    if saved:
        user.is_temporary_password = False
        user.save(update_fields=["password", "is_temporary_password"])
        update_session_auth_hash(request, user)  # oturum açık kalsın
        log_action(AuditLog.Action.PASSWORD_CHANGE, user=user, request=request, target=user,
                   description="Geçici şifre kalıcı şifreyle değiştirildi")
        messages.success(request, t("ekran.sifreniz_guncellendi_fixlab_e_hos"))
        return redirect(role_home_url(user))
    return render(request, "core/force_password_change.html", {"form": form})


# --- Panel ekranları -------------------------------------------------------
def _ago(moment):
    """Kısa, okunur geçen süre: '35 dakika önce', '2 saat önce', '1 gün önce'."""
    seconds = int((timezone.now() - moment).total_seconds())
    if seconds < 60:
        return t("ekran.az_once")
    minutes = seconds // 60
    if minutes < 60:
        return t("ekran.dakika_once", minutes=minutes)
    hours = minutes // 60
    if hours < 24:
        return t("ekran.saat_once", hours=hours)
    days = hours // 24
    if days < 30:
        return t("ekran.gun_once", days=days)
    return timezone.localtime(moment).strftime("%d.%m.%Y")


@role_required(User.Role.ADMIN)
def admin_dashboard(request):
    status_counts = dict(Device.objects.values_list("status").annotate(c=Count("id")))
    open_statuses = OPEN_STATUSES
    critical_all = [p for p in StockPart.objects.filter(is_active=True) if p.is_critical]
    now = timezone.localtime()
    recent_logs = list(AuditLog.objects.select_related("user")[:8])
    for log in recent_logs:
        log.ago = _ago(log.created_at)
    context = {
        "technician_count": User.objects.filter(role=User.Role.TECHNICIAN, is_active=True).count(),
        "open_device_count": Device.objects.filter(status__in=open_statuses).count(),
        "ready_count": status_counts.get(Device.Status.READY, 0),
        "critical_parts": critical_all[:6],
        "pending_leave_count": TechnicianLeave.objects.filter(status=TechnicianLeave.Status.PENDING).count(),
        "recent_logs": recent_logs,
        # Dashboard tasarımındaki özet kartları ve «Son kayıtlar» tablosu
        "month_device_count": Device.objects.filter(received_at__year=now.year, received_at__month=now.month).count(),
        "repairing_count": status_counts.get(Device.Status.REPAIRING, 0) + status_counts.get(Device.Status.DIAGNOSING, 0),
        "critical_count": len(critical_all),
        "recent_devices": Device.objects.select_related("technician").order_by("-received_at")[:5],
    }
    return render(request, "core/admin_dashboard.html", context)


# --- Raporlar ---------------------------------------------------------------------
def _days_label(value):
    """3.24 -> «3,2» (Türkçe) / «3.2» (İngilizce); ölçüm yoksa None."""
    if value is None:
        return None
    text = f"{value:.1f}"
    return text.replace(".", ",") if aktif_dil() == "tr" else text


@role_required(User.Role.ADMIN)
def admin_reports(request):
    """Raporlar: aylık gelir ve tamamlanan iş, onarım süresi, arıza türü dağılımı, teknisyen performansı (core/reports.py)."""
    report = reports.build_report(request.GET.get("donem"))
    summary = report["summary"]
    summary["avg_label"] = _days_label(summary["avg_days"])
    summary["median_label"] = _days_label(summary["median_days"])
    for row in report["technicians"]:
        row["avg_label"] = _days_label(row["avg_days"])
    ticks = lambda top: [top, top / 2, 0]  # noqa: E731  (eksen: üst, orta, sıfır)
    return render(request, "core/admin_reports.html", {
        "report": report, "summary": summary,
        "periods": [(p, t(f"admin.raporlar.donem.{p}")) for p in reports.PERIODS],
        "revenue_ticks": ticks(report["revenue_top"]), "completed_ticks": [report["completed_top"], report["completed_top"] // 2, 0],
        "export_kinds": [(k, t(f"admin.raporlar.indir.{k}")) for k in reports.EXPORT_KINDS],
        "start_label": timezone.localtime(report["start"]).strftime("%d.%m.%Y"),
        "end_label": timezone.localtime(report["end"]).strftime("%d.%m.%Y"),
    })


@role_required(User.Role.ADMIN)
@require_GET
def admin_reports_export(request, kind):
    """Raporun bir bölümünü Excel'in açabileceği CSV olarak indirir (aynı dönem süzgeci)."""
    if kind not in reports.EXPORT_KINDS:
        raise Http404
    report = reports.build_report(request.GET.get("donem"))
    log_action(AuditLog.Action.OTHER, user=request.user, request=request,
               description=f"Rapor dışa aktarıldı: {kind} ({report['period']})")
    stamp = timezone.localtime().strftime("%Y-%m-%d")
    response = HttpResponse(reports.export_csv(report, kind), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="fixlab_rapor_{kind}_{report["period"]}_{stamp}.csv"'
    return response




@role_required(User.Role.ADMIN)
def admin_new_devices(request):
    """Cihazlar › Yeni kayıtlar: müşterilerin oluşturduğu, teknisyen atanmayı bekleyen servis kayıtları."""
    base = Device.objects.filter(new_devices_filter())
    total_new = base.count()
    query = request.GET.get("q", "").strip()[:100]
    dtype = request.GET.get("type", "")
    if dtype not in Device.DeviceType.values:
        dtype = ""
    sort = "old" if request.GET.get("sort") == "old" else "new"
    qs = base
    if query:
        qs = qs.filter(Q(tracking_id__icontains=query) | Q(customer_name__icontains=query) | Q(brand__icontains=query)
                       | Q(model__icontains=query) | Q(issue_title__icontains=query)
                       | Q(issue_description__icontains=query))
    if dtype:
        qs = qs.filter(device_type=dtype)
    devices = list(qs.order_by("received_at", "id") if sort == "old" else qs.order_by("-received_at", "-id"))
    for device in devices:
        local = timezone.localtime(device.received_at)
        device.registered_label = f"{local.day} {ay_kisa(local.month)} {local.year} · {local:%H:%M}"
        device.waiting_assignment = device.status == Device.Status.RECEIVED
    return render(request, "core/admin_new_devices.html", {
        "devices": devices, "shown_count": len(devices), "total_new": total_new, "q": query, "dtype": dtype,
        "sort": sort, "type_choices": Device.DeviceType.choices, "filtered": bool(query or dtype),
    })


# --- Cihazlar › Yeni kayıtlar › Detay ve ata ---------------------------------------
# «Durum — hangi aşamada?» çubuğu: aşama numaraları timeline.PHASE ile aynıdır (1..7).
DETAIL_PHASES = [(1, t_lazy("ekran.kayit_alindi")), (2, "Kargoda · Servise geliyor"), (3, t_lazy("ekran.servis_kabulu")), (4, t_lazy("ekran.inceleme_onarim")),
                 (5, t_lazy("ekran.odeme")), (6, t_lazy("ekran.kargoda_musteriye_gidiyor")), (7, "Teslim edildi")]
STAGE_HINTS = {
    Device.Status.PRE_REGISTERED: t_lazy("ekran.musterinin_cihazi_servise_teslim_etmesi"),
    Device.Status.AWAITING_CARGO: t_lazy("ekran.musterinin_cihazi_kargoya_vermesi_beklen"),
    Device.Status.IN_TRANSIT: t_lazy("ekran.cihaz_servise_dogru_yolda"),
    Device.Status.RECEIVED: t_lazy("ekran.cihaz_servise_ulasti"),
}


def _short_date(moment):
    local = timezone.localtime(moment)
    return f"{local.day} {ay_kisa(local.month)} {local.year}"


def _long_date(moment):
    local = timezone.localtime(moment)
    return f"{_short_date(moment)}, {local:%H:%M}"


def _stage_bar(device):
    """(adımlar, mevcut aşama etiketi, bilgi cümlesi). Kargosuz (elden teslim) kayıtlarda kargo adımları gösterilmez."""
    phase = phase_of(device.status) or 1
    visible = [(p, label) for p, label in DETAIL_PHASES if device.is_cargo or p not in (2, 6)]
    steps, current_label = [], DETAIL_PHASES[0][1]
    for number, (p, label) in enumerate(visible, start=1):
        state = "done" if p < phase else "current" if p == phase else "todo"
        if state == "current":
            current_label = label
        steps.append({"number": number, "label": label, "state": state})
    tech = device.technician
    tail = (t("ekran.kayit_teknisyenine_atandi", display_name=tech.display_name) if tech
            else t("ekran.kayit_teknisyen_atanmayi_bekliyor_atama"))
    return steps, current_label, t("ekran.mevcut_asama", current_label=current_label, get=STAGE_HINTS.get(device.status, ''), tail=tail)


def _device_history(device):
    """İşlem geçmişi: kayıt oluşturma, durum değişiklikleri ve atamalar (eskiden yeniye)."""
    events = _history_events(device)
    return [{"text": text, "when": _long_date(moment).replace(",", "")} for moment, text in events]


def _history_events(device):
    """(zaman, metin) olayları, eskiden yeniye."""
    status_labels = dict(Device.Status.choices)
    events = []
    for h in device.status_history.order_by("created_at", "id"):
        if not h.old_status:
            by_customer = bool(device.customer_id and h.changed_by_id == device.customer_id)
            events.append((h.created_at, t("ekran.musteri_cihaz_kaydi_olusturdu") if by_customer else (h.note or t("ekran.kayit_olusturuldu"))))
            if by_customer:
                events.append((h.created_at, t("ekran.kayit_yeni_kayitlar_listesine_dustu")))
        else:
            text = t("ekran.durum_degisti", get=status_labels.get(h.old_status, h.old_status), get2=status_labels.get(h.new_status, h.new_status))
            events.append((h.created_at, text + (f" ({h.note})" if h.note else "")))
    for log in AuditLog.objects.filter(target_type="Device", target_id=str(device.pk), action=AuditLog.Action.UPDATE):
        events.append((log.created_at, log.description))
    if not events:
        events.append((device.received_at, t("ekran.kayit_olusturuldu")))
    events.sort(key=lambda e: e[0])
    return events


def _technician_history(device):
    """Teknisyen cihaz sayfası «İşlem geçmişi»: durum değişiklikleri + işlem notları + parça kullanımları (yeniden eskiye).
    Notlarda «İç not» / «Müşteriye açık» etiketi bulunur."""
    rows = [{"moment": m, "text": t, "tag": ""} for m, t in _history_events(device)]
    for note in device.notes.select_related("author"):
        rows.append({"moment": note.created_at, "text": note.text, "by": note.author.display_name if note.author_id else "",
                     "tag": "public" if note.customer_visible else "internal"})
    for ap in device.approvals.exclude(decided_at=None):
        if ap.status == ap.Status.CANCELLED:
            text = t("ekran.onay_talebi_yanitlanmadan_gecersiz_oldu")
        else:
            text = (t("ekran.musteri_onarimi_onayladi") if ap.status == ap.Status.APPROVED
                    else t("ekran.musteri_onarimi_onaylamadi"))
            if ap.customer_note:
                text += t("ekran.musteri_notu_ek", not_metni=ap.customer_note)
        rows.append({"moment": ap.decided_at, "text": text,
                     "tag": {"approved": "ok", "rejected": "no"}.get(ap.status, "")})
    for usage in device.part_usages.select_related("part", "added_by"):
        rows.append({"moment": usage.added_at, "tag": "part",
                     "text": t("ekran.depodan_parca_kullanildi_adet", name=usage.part.name, quantity=usage.quantity)})
    rows.sort(key=lambda r: r["moment"], reverse=True)
    for row in rows:
        row["when"] = _long_date(row["moment"]).replace(",", "")
    return rows


def _previous_devices(device):
    qs = Device.objects.exclude(pk=device.pk)
    if device.customer_id:
        qs = qs.filter(customer_id=device.customer_id)
    elif device.customer_email:
        qs = qs.filter(customer_email__iexact=device.customer_email)
    else:
        return []
    rows = list(qs.order_by("-received_at")[:3])
    for row in rows:
        local = timezone.localtime(row.received_at)
        row.when_label = f"{ay_kisa(local.month)} {local.year}"
        row.tone = status_tone(row.status)
    return rows


@role_required(User.Role.ADMIN)
def admin_new_device_detail(request, pk):
    """Yeni kayıt ayrıntısı + «Teknisyene ata». Yalnızca «Yeni kayıtlar» listesindeki kayıtlar açılır."""
    return _device_detail_page(request, pk, all_devices=False)


@role_required(User.Role.ADMIN)
def admin_device_detail(request, pk):
    """Cihazlar › Tüm cihazlar › Detay: her cihazın ayrıntısı (atama kartı yalnızca kapanmamış kayıtlarda görünür)."""
    return _device_detail_page(request, pk, all_devices=True)


def _device_detail_page(request, pk, all_devices):
    """«Yeni kayıtlar» ve «Tüm cihazlar» detay sayfalarının ortak gövdesi (aynı şablon)."""
    base_qs = Device.objects.all() if all_devices else Device.objects.filter(new_devices_filter())
    queryset = base_qs.select_related("technician", "customer")
    device = get_object_or_404(queryset, pk=pk)
    technicians = assignable_technicians()
    if all_devices:
        detail_name, back_name, back_label, page_label = (
            "core:admin_device_detail", "core:admin_device_list", t("ekran.tum_cihazlara_don"), t("ekran.cihaz_detayi"))
    else:
        detail_name, back_name, back_label, page_label = (
            "core:admin_new_device_detail", "core:admin_new_devices", t("ekran.yeni_kayitlara_don"), t("ekran.yeni_kayit"))
    assign_reason = assign_block_reason(device)       # boş değilse atama şu an yapılamaz
    assign_closed = device.status in DONE_STATUSES    # kapanmış kayıtta atama kartı hiç gösterilmez
    can_assign = not assign_reason
    note = ""
    selected_id = None

    if request.method == "POST" and request.POST.get("action") == "receive":
        # Elden teslim: admin cihazın teslim alındığı bilgisini girer.
        try:
            cargo_flow.admin_receive_in_person(device, request.user, request.POST.get("delivered_by", ""),
                                               request.POST.get("receive_note", ""), request=request)
        except CargoError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, t("ekran.cihazi_elden_teslim_alindi_olarak", tracking_id=device.tracking_id))
        if all_devices:
            return redirect(detail_name, pk=device.pk)
        return redirect("core:admin_new_device_detail", pk=device.pk) \
            if Device.objects.filter(new_devices_filter(), pk=device.pk).exists() else redirect("core:admin_new_devices")

    if request.method == "POST" and request.POST.get("action") == "hand_over":
        # Elden teslim: müşteri onarılan cihazı servisten aldı.
        try:
            cargo_flow.admin_hand_over(device, request.user, request.POST.get("received_by", ""), request=request)
        except CargoError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, t("ekran.cihaz_musteriye_teslim_edildi", tracking_id=device.tracking_id))
        return redirect(detail_name, pk=device.pk) if all_devices or Device.objects.filter(
            new_devices_filter(), pk=device.pk).exists() else redirect("core:admin_device_detail", pk=device.pk)

    if request.method == "POST" and request.POST.get("action") in ("manual_payment", "manual_payment_cancel"):
        # Elden ödeme: «Ödeme alındı» (tutar + yöntem) ya da yanlış girilen kaydı geri alma
        try:
            if request.POST["action"] == "manual_payment":
                payment = payments.record_manual_payment(
                    device, request.user, request.POST.get("amount", ""), request.POST.get("method", ""),
                    request.POST.get("payment_note", ""), request=request)
                messages.success(request, t("odeme.elden.kaydedildi", tutar=f"{money_text(payment.amount)} ₺"))
            else:
                raw = request.POST.get("payment", "")
                payment = device.manual_payments.filter(pk=int(raw)).first() if raw.isdigit() and len(raw) < 10 else None
                if payment is None:
                    raise payments.PaymentError(t("odeme.elden.hata_kayit_yok"))
                payments.cancel_manual_payment(payment, request.user, request=request)
                messages.success(request, t("odeme.elden.geri_alindi"))
        except payments.PaymentError as exc:
            messages.error(request, str(exc))
        return redirect(detail_name, pk=device.pk)

    if request.method == "POST" and not can_assign:
        messages.error(request, assign_reason)
        return redirect(detail_name, pk=device.pk)

    if request.method == "POST":
        raw_id = request.POST.get("technician", "")
        note = request.POST.get("note", "").strip()[:200]
        technician = (User.objects.filter(pk=int(raw_id), role=User.Role.TECHNICIAN).first()
                      if raw_id.isdigit() and len(raw_id) < 10 else None)
        if technician is None:
            messages.error(request, t("ekran.lutfen_kaydi_atayacaginiz_teknisyeni_sec"))
        else:
            try:
                assign_device(device, technician, request.user, request, note=note)
            except ValidationError as exc:
                messages.error(request, " ".join(exc.messages))
                device = get_object_or_404(queryset, pk=pk)  # başarısız atama bellekteki kaydı bozmasın
            else:
                messages.success(request, t("ekran.kaydi_teknisyenine_atandi", tracking_id=device.tracking_id, display_name=technician.display_name))
                return redirect(detail_name, pk=device.pk) if all_devices else redirect("core:admin_new_devices")

    if selected_id is None:
        keep = device.technician_id if any(r["tech"].pk == device.technician_id and r["available"] for r in technicians) else None
        selected_id = keep or next((r["tech"].pk for r in technicians if r["is_default"]), None)
    selected = next((r for r in technicians if r["tech"].pk == selected_id), None)

    steps, stage_label, stage_note = _stage_bar(device)
    attachments = list(device.attachments.all())
    cargo_address = ""
    if device.is_cargo and device.return_address:
        place = " / ".join(x for x in (device.return_district, device.return_city) if x)
        cargo_address = ", ".join(x for x in (device.return_address, place) if x)
    warranty = f"{device.warranty_months} ay garantili" if device.warranty_months else "Belirtilmedi"
    cost = (f"{number_format(device.estimated_cost, decimal_pos=0, use_l10n=True)} ₺"
            if device.estimated_cost and device.estimated_cost > 0 else "Belirlenmedi")
    return render(request, "core/admin_new_device_detail.html", {
        "device": device, "registered_long": _long_date(device.received_at), "registered_short": _short_date(device.received_at),
        "steps": steps, "stage_label": stage_label, "stage_note": stage_note, "history": _device_history(device),
        "previous_devices": _previous_devices(device), "attachments": attachments,
        "customer_no": t("admin.cihaz_detay.musteri_no_bicimi", no=f"{device.customer_id:04d}") if device.customer_id else "—",
        "cargo_address": cargo_address, "warranty_label": warranty, "cost_label": cost,
        "delivery_label": t("ekran.kargo_ile_gonderim") if device.is_cargo else t("ekran.elden_teslim"),
        "technicians": technicians, "available_count": sum(1 for r in technicians if r["available"]),
        "selected_id": selected_id, "selected_name": selected["tech"].display_name if selected else "",
        "note": note, "already_assigned": bool(device.technician_id),
        "can_receive_in_person": (not device.is_cargo) and device.status == Device.Status.PRE_REGISTERED,
        "can_hand_over": (not device.is_cargo) and device.status in payments.PAYABLE_STATUSES,
        "hand_over_blocked": payments.needs_payment(device),
        "back_url": reverse(back_name), "back_label": back_label, "page_label": page_label, "can_assign": can_assign,
        "assign_reason": assign_reason, "assign_closed": assign_closed,
        **_payment_card_context(device),
    })


def _payment_card_context(device):
    """Cihaz detayındaki «Ödeme» kartı: elden ödeme formu, alınmış elden ödeme ya da online ödeme bilgisi."""
    from .models import ManualPayment
    if device.status == Device.Status.CANCELLED or device.awaiting_arrival:
        return {"show_payment_card": False}
    manual = device.manual_payments.select_related("received_by").first()
    online = device.payment_attempts.filter(status=PaymentAttempt.Status.SUCCEEDED).order_by("-completed_at").first()
    payable = payments.payable_amount(device)
    return {
        "show_payment_card": True,
        "manual_payment": manual, "online_payment": online,
        "manual_undo": device.status not in payments.MANUAL_UNDO_LOCKED,
        "manual_paid_at": _short_date(manual.received_at) if manual else "",
        "online_paid_at": _short_date(online.completed_at or online.created_at) if online else "",
        "payable_label": f"{money_text(payable)} ₺" if payable > 0 else "",
        "payable_input": f"{payable:.2f}".replace(".", ",") if payable > 0 else "",
        "payment_block": payments.manual_payment_block_reason(device),
        "payment_methods": ManualPayment.Method.choices,
    }


# --- Cihazlar › Tüm cihazlar ------------------------------------------------------
LIST_PAGE_SIZE = 10
# Liste rozetleri: durum -> (kısa etiket, renk sınıfı). Etiketler modeldeki durum adlarıyla aynıdır, yalnızca
# «Teslime hazır» listede tasarımdaki gibi «Hazır» yazar.
_S = Device.Status
LIST_STATUS_PILLS = {
    _S.PRE_REGISTERED: (None, "grey"), _S.AWAITING_CARGO: (None, "grey"), _S.IN_TRANSIT: (None, "grey"),
    _S.RECEIVED: (None, "grey"), _S.RETURN_SHIPPING: (None, "grey"),
    _S.DIAGNOSING: (None, "blue"), _S.TESTING: (None, "blue"),
    _S.WAITING_APPROVAL: (None, "amber"), _S.WAITING_PART: (None, "orange"), _S.REPAIRING: (None, "amber"),
    _S.READY: (t_lazy("ekran.hazir"), "green"), _S.DELIVERED: (None, "green"),
    _S.UNREPAIRABLE: (None, "red"), _S.CANCELLED: (None, "red"),
}


def _list_date(moment):
    """«28 Eyl» (bu yıl) ya da «28 Eyl 2025» (önceki yıllar)."""
    local = timezone.localtime(moment)
    text = f"{local.day} {ay_kisa(local.month)}"
    return text if local.year == timezone.localdate().year else f"{text} {local.year}"


def _page_numbers(page_obj):
    """Sayfa numaraları: az sayfada hepsi, çoksa geçerli sayfanın çevresi (None = «…»)."""
    total, current = page_obj.paginator.num_pages, page_obj.number
    if total <= 7:
        return list(range(1, total + 1))
    wanted = sorted({1, total} | set(range(max(1, current - 1), min(total, current + 1) + 1)))
    out, last = [], 0
    for n in wanted:
        if n - last > 1:
            out.append(None)
        out.append(n)
        last = n
    return out


@role_required(User.Role.ADMIN)
def admin_device_list(request):
    """Cihazlar › Tüm cihazlar: tüm servis kayıtları; arama, durum ve teknisyen süzgeci, sayfalama."""
    query = request.GET.get("q", "").strip()[:100]
    status = request.GET.get("status", "")
    if status not in Device.Status.values:
        status = ""
    technicians = sorted(User.objects.filter(role=User.Role.TECHNICIAN),
                         key=lambda t: turkish_sort_key(t.display_name))
    tech = request.GET.get("tech", "")
    if tech != "none" and tech not in {str(t.pk) for t in technicians}:
        tech = ""

    qs = Device.objects.select_related("technician")
    for word in query.split()[:5]:  # «Dell Latitude» gibi çok sözcüklü aramada her sözcük bir alanda geçmeli
        qs = qs.filter(Q(tracking_id__icontains=word) | Q(customer_name__icontains=word) | Q(brand__icontains=word)
                       | Q(model__icontains=word) | Q(serial_number__icontains=word) | Q(issue_title__icontains=word))
    if status:
        qs = qs.filter(status=status)
    if tech == "none":
        qs = qs.filter(technician__isnull=True)
    elif tech:
        qs = qs.filter(technician_id=int(tech))

    page_obj = Paginator(qs.order_by("-received_at", "-id"), LIST_PAGE_SIZE).get_page(request.GET.get("page"))
    rows = list(page_obj.object_list)
    for device in rows:
        label, tone = LIST_STATUS_PILLS.get(device.status, (None, "grey"))
        device.pill_label = label or device.get_status_display()
        device.pill_tone = tone
        device.date_label = _list_date(device.received_at)
    keep = request.GET.copy()
    keep.pop("page", None)
    return render(request, "core/admin_device_list.html", {
        "devices": rows, "page_obj": page_obj, "page_numbers": _page_numbers(page_obj), "total": page_obj.paginator.count,
        "q": query, "status": status, "tech": tech, "status_choices": Device.Status.choices, "technicians": technicians,
        "filtered": bool(query or status or tech), "keep_query": keep.urlencode(),
    })


# --- Cihazlar › Kargolanacaklar ---------------------------------------------------
# signals.device_saved bu başlıkla yönetici + teknisyene bildirim gönderir (alıcının dilinde; arama her dilde yapılır)
PAYMENT_NOTICE_TITLE = M("bildirim.odeme.baslik")


def _money(amount):
    return f"{number_format(amount, decimal_pos=0, use_l10n=True)} ₺"


def _device_amount(device):
    """Ödeme tutarı: işçilik + parça; yoksa tahmini ücret (onarılamayan cihazda tahmini ücret sayılmaz); yoksa None."""
    if device.total_cost and device.total_cost > 0:
        return device.total_cost
    if device.estimated_cost and device.estimated_cost > 0 and device.status != Device.Status.UNREPAIRABLE:
        return device.estimated_cost
    return None


def _cargo_place(device):
    district = device.return_district or (device.customer.district if device.customer_id else "")
    city = device.return_city or (device.customer.city if device.customer_id else "")
    return " / ".join(x for x in (district, city) if x)


@role_required(User.Role.ADMIN)
def admin_cargo_devices(request):
    """Cihazlar › Kargolanacaklar: onarımı bitmiş (teslime hazır) ya da onarılamamış, kargoyla geri gönderilecek cihazlar.

    Ödemesi alınanlar (ve ücretsiz iadeler) kargo kuyruğundadır; ödemesi beklenenler «Ödeme bekleyen cihazlar» kartında
    listelenir ve ödeme alınana kadar kargolanamaz. Gönderimi cihazın sorumlu teknisyeni yapar."""
    base = (Device.objects.filter(status__in=payments.PAYABLE_STATUSES, delivery_method=Device.DeliveryMethod.CARGO)
            .select_related("technician", "customer"))
    waiting = [d for d in base.prefetch_related("charges").order_by("-updated_at", "-id") if payments.needs_payment(d)]
    paid_qs = base.exclude(pk__in=[d.pk for d in waiting])
    unpaid = waiting

    tech_ids = set(paid_qs.exclude(technician__isnull=True).values_list("technician_id", flat=True))
    technicians = sorted(User.objects.filter(pk__in=tech_ids), key=lambda t: turkish_sort_key(t.display_name))
    query = request.GET.get("q", "").strip()[:100]
    tech = request.GET.get("tech", "")
    if tech != "none" and tech not in {str(t.pk) for t in technicians}:
        tech = ""

    qs = paid_qs
    for word in query.split()[:5]:
        qs = qs.filter(Q(tracking_id__icontains=word) | Q(customer_name__icontains=word) | Q(brand__icontains=word)
                       | Q(model__icontains=word) | Q(serial_number__icontains=word))
    if tech == "none":
        qs = qs.filter(technician__isnull=True)
    elif tech:
        qs = qs.filter(technician_id=int(tech))

    rows = list(qs.order_by("-updated_at", "-id"))
    for device in (*rows, *unpaid):
        amount = _device_amount(device)
        device.amount_label = _money(amount) if amount else ""
        device.place_label = _cargo_place(device)
        shipping = " · ".join(x for x in (device.return_cargo_company, device.return_cargo_tracking_code) if x)
        device.shipping_label = shipping or t("ekran.kargo_bilgisi_bekleniyor")

    # Üst şerit: son 3 gün içinde ödemesi alınan, hâlâ kuyruktaki en son cihaz.
    notice = None
    payment_note = (Notification.objects.filter(title__in=tum_dillerde(PAYMENT_NOTICE_TITLE), device__in=paid_qs,
                                                created_at__gte=timezone.now() - timedelta(days=3))
                    .select_related("device", "device__technician").order_by("-created_at").first())
    if payment_note:
        device = payment_note.device
        amount = _device_amount(device)
        notice = {
            "device": device, "amount": _money(amount) if amount else "", "ago": _ago(payment_note.created_at),
            "tech_notified": bool(device.technician_id and Notification.objects.filter(
                title__in=tum_dillerde(PAYMENT_NOTICE_TITLE), device=device, recipient_id=device.technician_id).exists()),
        }

    return render(request, "core/admin_cargo_devices.html", {
        "devices": rows, "paid_total": paid_qs.count(), "unpaid_devices": unpaid,
        "responsible_count": len(tech_ids), "technicians": technicians, "q": query, "tech": tech,
        "filtered": bool(query or tech), "notice": notice,
        "shipping_entered": paid_qs.exclude(return_cargo_tracking_code="").count(),
    })


# --- Cihazlar › Yeni cihaz kaydı (admin servis kabulü) ------------------------------
@role_required(User.Role.ADMIN)
def admin_device_create(request):
    """Yönetici, servise getirilen cihazı müşteri adına kaydeder. Takip kodu otomatik üretilir ve müşteriye e-postalanır."""
    technicians = assignable_technicians()
    default_id = next((r["tech"].pk for r in technicians if r["is_default"]), None)
    file_errors = []
    selected_id = default_id  # açılışta en az işi olan; arıza yazılınca AI önerisi seçilir (admin_ai_suggest)
    if request.method == "POST":
        form = AdminDeviceRegistrationForm(request.POST)
        uploads = request.FILES.getlist("attachments")
        file_errors = AdminDeviceRegistrationForm.validate_files(uploads)
        raw = request.POST.get("technician", "")
        selected_id = int(raw) if raw.isdigit() and len(raw) < 10 else None  # «atama yapma» seçiliyse boş kalır
        if form.is_valid() and not file_errors:
            # Liste hâlâ varsayılan (yalnızca iş yüküne göre) seçimdeyse — AI önerisi tarayıcıda gelmeden kaydedildi
            # ya da JS çalışmadı — uzmanlık seçimini burada yap. Yönetici elle seçtiyse dokunulmaz.
            chosen = form.cleaned_data.get("technician")
            if (settings.AI_ENABLED and chosen is not None and chosen.pk == default_id
                    and request.POST.get("tech_source", "default") == "default"):
                form.cleaned_data["technician"] = _ai_suggested_technician(form.cleaned_data) or chosen
            try:
                with transaction.atomic():
                    device = form.save(request.user, uploads)
            except ValidationError as exc:
                form.add_error("technician", " ".join(exc.messages))
            else:
                log_action(AuditLog.Action.CREATE, user=request.user, request=request, target=device,
                           description=f"Yönetici cihaz kaydı oluşturdu: {device.tracking_id}")
                # Takip kodu e-postası kayıt işlendikten sonra gönderilir; sonuç başarı sayfasında dürüstçe gösterilir.
                sent = send_device_registered_email(device)
                request.session["admin_device_mail"] = {"pk": device.pk, "sent": bool(sent)}
                return redirect("core:admin_device_created", pk=device.pk)
    else:
        form = AdminDeviceRegistrationForm(initial={"device_type": Device.DeviceType.LAPTOP})
    return render(request, "core/admin_device_create.html", {
        "form": form, "file_errors": file_errors, "technicians": technicians, "selected_id": selected_id,
        "ai_enabled": settings.AI_ENABLED,
        "available_count": sum(1 for r in technicians if r["available"]),
        "max_files": settings.ATTACHMENT_MAX_FILES,
        "max_photo_mb": settings.ATTACHMENT_MAX_PHOTO_MB, "max_video_mb": settings.ATTACHMENT_MAX_VIDEO_MB,
        "type_choices": Device.DeviceType.choices,
    })


def _ai_suggested_technician(data):
    """Servis kabulü kaydı anında: arızaya uygun uzmanlıktaki en az işi olan teknisyen (AI yanıt vermezse None)."""
    from . import auto_assign
    adaylar = [r for r in assignable_technicians() if r["available"]]
    if not adaylar:
        return None
    cihaz = f"{Device.DeviceType(data['device_type']).label} · {data['brand']} {data['model']}"
    bilinen = [data.get("customer_name"), data.get("customer_phone"), data.get("customer_email")]
    secilen, _, _, sonuc = auto_assign.sec(data["issue_description"], cihaz, adaylar, bilinen, zaman_asimi=25)
    return secilen["tech"] if sonuc is not None else None


@require_POST
@role_required(User.Role.ADMIN)
def admin_ai_suggest(request):
    """Servis kabulü formu: yazılan arızaya göre AI uygun uzmanlığı seçer; o uzmanlıkta açık işi en az olan
    teknisyen önerilir (listede seçili gelir). Yönetici listeden başka birini seçebilir."""
    from . import auto_assign
    aciklama = request.POST.get("aciklama", "").strip()[:1500]
    adaylar = [r for r in assignable_technicians() if r["available"]]
    if not adaylar or len(aciklama) < 8:
        return JsonResponse({"ok": False})
    cihaz = " · ".join(x for x in (request.POST.get("tur", "").strip()[:40],
                                     f"{request.POST.get('marka', '')[:60]} {request.POST.get('model', '')[:80]}".strip()) if x)
    bilinen = [request.POST.get(k, "").strip()[:150] for k in ("ad", "telefon", "eposta")]
    secilen, uzmanlik, gerekce, sonuc = auto_assign.sec(aciklama, cihaz, adaylar, bilinen)
    if sonuc is None:
        return JsonResponse({"ok": False, "hata": t("ekran.yapay_zeka_su_an_yanit")})
    return JsonResponse({"ok": True, "id": secilen["tech"].pk, "ad": secilen["tech"].display_name,
                         "uzmanlik": uzmanlik, "is": secilen["open_jobs"], "gerekce": gerekce,
                         "ariza_turu": Device.FaultCategory(sonuc["ariza_turu"]).label if sonuc.get("ariza_turu") else ""})


@role_required(User.Role.ADMIN)
def admin_device_created(request, pk):
    """«Kayıt oluşturuldu» ekranı: takip kodu + e-posta bilgisi."""
    device = get_object_or_404(Device.objects.select_related("technician"), pk=pk)
    info = request.session.get("admin_device_mail") or {}
    mail_sent = info.get("sent") if info.get("pk") == device.pk else None  # None: bu oturumda bilinmiyor
    return render(request, "core/admin_device_created.html", {"device": device, "mail_sent": mail_sent})


@role_required(User.Role.TECHNICIAN)
def technician_dashboard(request):
    return render(request, "core/technician_dashboard.html", _technician_dashboard_context(request.user))


def _technician_dashboard_context(tech):
    """«Cihazlarım» verileri. Teknisyenin kendi paneli ve yöneticinin «Personel olarak görüntüle» modu ortak kullanır."""
    mine = Device.objects.filter(technician=tech)
    done = DONE_STATUSES
    now = timezone.now()
    # En son atanan iş en üstte; atanma zamanı olmayan eski kayıtlar kayıt tarihine göre sonra gelir.
    cards = list(mine.order_by(F("assigned_at").desc(nulls_last=True), "-received_at")[:30])
    for card in cards:
        local = timezone.localtime(card.received_at)
        card.card_date = f"{local.day} {ay_kisa(local.month)}"
        # not_started: atanmış ama henüz işleme başlanmamış («Yeni atama»); is_new: son 3 günde atanmış (vurgulu kart)
        card.not_started = card.status == Device.Status.RECEIVED
        card.is_new = bool(card.assigned_at and now - card.assigned_at < timedelta(days=3) and card.not_started)
        card.assigned_ago = _ago(card.assigned_at) if card.assigned_at and card.not_started else ""
        card.group = ("new active" if card.not_started else "done" if card.status in ("ready", "delivered")
                      else "other" if card.status in ("cancelled", "unrepairable") else "active")
    latest_new = next((c for c in cards if c.is_new), None)
    new_notice = None
    if latest_new:
        note = (Notification.objects.filter(recipient=tech, device=latest_new,
                                            title__in=tum_dillerde(M("bildirim.atama.baslik")))
                .order_by("-id").values_list("body", flat=True).first() or "")
        issue = latest_new.issue_title or " ".join(latest_new.issue_description.split())
        new_notice = {"device": latest_new, "issue": issue[:120] + ("…" if len(issue) > 120 else ""),
                      # bildirim gövdesi «etiket — Not: …» (İngilizcede «— Note: …»): yöneticinin notu ayıklanır
                      "note": next((note.split(a, 1)[1].strip() for a in tum_dillerde(M("bildirim.ortak.not_tire", not_=""))
                                    if a in note), "")}
    context = {
        "active_devices": mine.exclude(status__in=done).order_by("-priority", "received_at")[:10],
        "active_count": mine.exclude(status__in=done).count(),
        "ready_count": mine.filter(status=Device.Status.READY).count(),
        "pending_leaves": tech.leaves.filter(status=TechnicianLeave.Status.PENDING).count(),
        # Görünüm için ek veriler (mevcut anahtarlar değişmedi)
        "repairing_count": mine.filter(status=Device.Status.REPAIRING).count(),
        "waiting_part_count": mine.filter(status=Device.Status.WAITING_PART).count(),
        "diagnosing_count": mine.filter(status=Device.Status.DIAGNOSING).count(),
        "new_count": mine.filter(status=Device.Status.RECEIVED).count(),
        "device_cards": cards, "new_notice": new_notice,
    }
    return context


def _decorate_device(device):
    """Şablonda kolay kullanım için cihaz nesnesine görünüm alanları ekler."""
    device.tone = status_tone(device.status)
    device.note = status_note(device)
    device.show_cargo_code = device.is_cargo and device.awaiting_arrival
    device.is_new = (timezone.now() - device.received_at) < timedelta(days=7)
    return device


_NEW_STATUSES = (Device.Status.PRE_REGISTERED, Device.Status.AWAITING_CARGO, Device.Status.IN_TRANSIT)


@role_required(User.Role.CUSTOMER)
def customer_home(request):
    S = Device.Status
    mine = Device.objects.filter(customer=request.user)
    order = ("-received_at", "-id")
    # «Yeni servis kaydınız»: servise henüz ulaşmamış kayıtlar. «Mevcut servis kayıtlarınız»: serviste işlem gören kayıtlar.
    new_qs = mine.filter(status__in=_NEW_STATUSES).order_by(*order)
    current_qs = mine.exclude(status__in=_NEW_STATUSES + (S.DELIVERED, S.CANCELLED)).order_by(*order)
    context = {
        "total_count": mine.exclude(status=S.CANCELLED).count(),
        "diagnosing_count": mine.filter(status=S.DIAGNOSING).count(),
        "ready_count": mine.filter(status=S.READY).count(),
        "new_devices": [_decorate_device(d) for d in new_qs[:3]],
        "current_devices": [_decorate_device(d) for d in current_qs[:3]],
        "current_total": current_qs.count(),
        "has_devices": mine.exists(),
    }
    return render(request, "core/customer_home.html", context)


@role_required(User.Role.CUSTOMER)
def customer_devices(request):
    """Müşterinin tüm servis kayıtları; üst çubuktaki arama (takip kodu, marka, model, arıza) buraya düşer."""
    query = (request.GET.get("q") or "").strip()[:80]
    mine = Device.objects.filter(customer=request.user).order_by("-received_at", "-id")
    if query:
        mine = mine.filter(Q(tracking_id__icontains=query) | Q(brand__icontains=query) | Q(model__icontains=query)
                           | Q(issue_title__icontains=query) | Q(issue_description__icontains=query))
    return render(request, "core/customer_devices.html", {
        "devices": [_decorate_device(d) for d in mine[:100]], "query": query,
    })


# --- Müşteri › Online ödeme (simülasyon) ------------------------------------------------
def _payment_context(device, step, **extra):
    amount = payments.payable_amount(device)
    ready_at = (device.status_history.filter(new_status=Device.Status.READY).order_by("-created_at")
                .values_list("created_at", flat=True).first())
    last_note = device.notes.filter(customer_visible=True).order_by("-created_at").first()
    context = {"device": device, "step": step, "amount": amount, "lines": payments.amount_lines(device),
               "vat": payments.vat_share(amount), "ready_at": ready_at, "last_note": last_note}
    context.update(extra)
    return context


@role_required(User.Role.CUSTOMER)
def customer_payment(request, tracking_id):
    """Adım 1 · Kart ve fatura bilgileri."""
    device = _own_device(request, tracking_id)
    reason = payments.payment_block_reason(device)
    if reason:
        messages.info(request, reason)
        return redirect(f"{resolve_url('core:customer_device_lookup')}?kod={device.tracking_id}")
    user = request.user
    form = PaymentForm(request.POST or None, initial={
        "holder_name": user.display_name.upper(), "billing_name": user.display_name,
        "billing_phone": pretty_phone(device.return_phone or user.phone),
        "billing_address": ", ".join(x for x in (device.return_address,
                                                " / ".join(y for y in (device.return_district, device.return_city) if y)) if x)})
    if request.method == "POST" and form.is_valid():
        try:
            attempt, sent = payments.start_payment(device, user, form.cleaned_data, request=request)
        except payments.PaymentError as exc:
            messages.error(request, str(exc))
        else:
            if not sent:
                messages.warning(request, t("ekran.dogrulama_kodu_e_postasi_gonderilemedi"))
            return redirect("core:customer_payment_verify", pk=attempt.pk)
    return render(request, "core/payment_card.html", _payment_context(device, 1, form=form))


def _own_attempt(request, pk):
    return get_object_or_404(PaymentAttempt.objects.select_related("device"), pk=pk, customer=request.user)


@role_required(User.Role.CUSTOMER)
def customer_payment_verify(request, pk):
    """Adım 2 · 3D Secure benzeri doğrulama: e-postaya gelen 6 haneli kod."""
    attempt = _own_attempt(request, pk)
    if attempt.status != PaymentAttempt.Status.PENDING:
        return redirect("core:customer_payment_result", pk=attempt.pk)
    error = ""
    if request.method == "POST":
        action = request.POST.get("action", "verify")
        try:
            if action == "cancel":
                payments.cancel(attempt)
                messages.info(request, t("ekran.odeme_islemi_iptal_edildi_tahsilat"))
                return redirect("core:customer_payment", tracking_id=attempt.device.tracking_id)
            if action == "resend":
                sent = payments.resend_code(attempt)
                messages.success(request, t("ekran.yeni_dogrulama_kodu_e_posta") if sent
                                 else t("ekran.kod_e_postasi_gonderilemedi_biraz"))
                return redirect("core:customer_payment_verify", pk=attempt.pk)
            result, message = payments.verify(attempt, request.POST.get("code", ""), request=request)
        except payments.PaymentError as exc:
            messages.error(request, str(exc))
            return redirect("core:customer_payment_verify", pk=attempt.pk)
        if result == "wrong":
            error = message
            attempt.refresh_from_db()
        else:
            return redirect("core:customer_payment_result", pk=attempt.pk)
    remaining = max(0, int((attempt.otp_expires_at - timezone.now()).total_seconds())) if attempt.otp_expires_at else 0
    return render(request, "core/payment_verify.html", _payment_context(
        attempt.device, 2, attempt=attempt, error=error, remaining=remaining,
        masked_email=payments.masked_email(request.user), otp_minutes=payments.OTP_MINUTES,
        sends_left=payments.OTP_MAX_SENDS - attempt.otp_sends))


@role_required(User.Role.CUSTOMER)
def customer_payment_result(request, pk):
    """Adım 3 · Ödeme sonucu (başarılı / başarısız)."""
    attempt = _own_attempt(request, pk)
    if attempt.status == PaymentAttempt.Status.PENDING:
        return redirect("core:customer_payment_verify", pk=attempt.pk)
    attempt.device.refresh_from_db()
    return render(request, "core/payment_result.html", _payment_context(attempt.device, 3, attempt=attempt))


@role_required(User.Role.CUSTOMER)
def customer_payment_receipt(request, pk):
    """«Ödeme belgesini görüntüle»: yalnızca başarılı ödemenin yazdırılabilir belgesi (dekont e-postasıyla aynı bilgiler)."""
    attempt = get_object_or_404(PaymentAttempt.objects.select_related("device"), pk=pk, customer=request.user,
                                status=PaymentAttempt.Status.SUCCEEDED)
    return render(request, "core/payment_receipt.html", _payment_context(attempt.device, 3, attempt=attempt))


@role_required(User.Role.CUSTOMER)
def customer_help(request):
    return render(request, "core/customer_help.html")


def _vcard_escape(value):
    return str(value or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", " ")


@login_required
@require_GET
def support_vcard(request):
    """Destek hattını kişi kartı (vCard) olarak indirir; telefonda açılınca «Kişilere ekle» ekranı numara dolu gelir."""
    from .context_processors import tel_href
    phone = tel_href(settings.SUPPORT_PHONE)
    if not phone:
        raise Http404
    name = _vcard_escape(settings.COMPANY_NAME)
    lines = ["BEGIN:VCARD", "VERSION:3.0", f"FN:{name} Destek", f"N:;{name} Destek;;;", f"ORG:{name}",
             f"TEL;TYPE=WORK,VOICE:{phone}"]
    if settings.KVKK_EMAIL:
        lines.append(f"EMAIL;TYPE=WORK:{_vcard_escape(settings.KVKK_EMAIL)}")
    if getattr(settings, "SERVICE_HOURS", ""):
        lines.append(t("ekran.note_calisma_saatleri", vcard_escape=_vcard_escape(settings.SERVICE_HOURS)))
    lines.append("END:VCARD")
    response = HttpResponse("\r\n".join(lines) + "\r\n", content_type="text/vcard; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="fixlab-destek.vcf"'
    return response


def _profile_initial(user):
    return {"first_name": user.first_name, "last_name": user.last_name, "phone": pretty_phone(user.phone),
            "city": user.city, "district": user.district, "address": user.address}


@role_required(User.Role.CUSTOMER)
def customer_profile(request):
    S = Device.Status
    mine = Device.objects.filter(customer=request.user)
    form = CustomerProfileForm(request.POST or None, initial=_profile_initial(request.user))
    if request.method == "POST" and form.is_valid():
        user = User.objects.get(pk=request.user.pk)  # taze kopya: dizin hatasında oturumdaki kullanıcı değişmez
        form.apply_to(user)
        try:
            accounts.update_account(user)  # ad / telefon LDAP'a da yansır (LDAP kapalıysa bir şey yapmaz)
        except accounts.DirectoryError:
            form.add_error(None, DIRECTORY_DOWN)
        else:
            user.save(update_fields=["first_name", "last_name", "phone", "city", "district", "address"])
            log_action(AuditLog.Action.UPDATE, user=user, request=request, target=user,
                       description=f"Müşteri profil bilgilerini güncelledi: {user.email}")
            messages.success(request, t("ekran.profil_bilgileriniz_guncellendi"))
            return redirect("core:customer_profile")
    user = request.user
    return render(request, "core/customer_profile.html", {
        "form": form, "profile_user": user,
        "member_since": user.created_at or user.date_joined,
        "total_count": mine.exclude(status=S.CANCELLED).count(),
        "active_count": mine.exclude(status__in=(S.DELIVERED, S.CANCELLED, S.UNREPAIRABLE)).count(),
        "delivered_count": mine.filter(status=S.DELIVERED).count(),
    })


@role_required(User.Role.CUSTOMER)
def customer_device_create(request):
    # «Kargoyla göndereceğim» seçilince açılan teslim adresi, profildeki adresle önceden dolu gelir.
    profile = request.user
    form = DeviceRegistrationForm(request.POST or None, initial={
        "return_recipient": profile.display_name, "return_phone": pretty_phone(profile.phone),
        "return_city": profile.city, "return_district": profile.district, "return_address": profile.address})
    file_errors = []
    if request.method == "POST":
        uploads = request.FILES.getlist("attachments")
        file_errors = DeviceRegistrationForm.validate_files(uploads)
        if form.is_valid() and not file_errors:
            with transaction.atomic():
                device = form.save(request.user, uploads)
            ai.arka_planda_tur_belirle(device.pk)
            log_action(AuditLog.Action.CREATE, user=request.user, request=request, target=device,
                       description=f"Müşteri cihaz ön kaydı oluşturdu: {device.tracking_id}")
            return redirect("core:customer_device_created", tracking_id=device.tracking_id)
    return render(request, "core/customer_device_create.html", {
        "form": form, "file_errors": file_errors,
        "max_files": settings.ATTACHMENT_MAX_FILES,
        "max_photo_mb": settings.ATTACHMENT_MAX_PHOTO_MB, "max_video_mb": settings.ATTACHMENT_MAX_VIDEO_MB,
    })


@require_POST
@role_required(User.Role.CUSTOMER)
def customer_ai_analyze(request):
    """Müşteri arıza açıklamasını yazınca: başlık önerisi + basit çözüm önerileri (fotoğraflar dahil)."""
    aciklama = request.POST.get("aciklama", "").strip()
    if len(aciklama) < 15:
        return JsonResponse({"ok": False, "hata": t("ekran.oneri_icin_arizayi_biraz_daha")})
    resimler = _ai_resimleri(request)
    veri = ai.ariza_analiz(aciklama, request.POST.get("tur", ""), request.POST.get("marka_model", ""),
                           resimler, ai.kullanici_bilgileri(request.user), dil=aktif_dil())
    if not veri:
        return JsonResponse({"ok": False, "hata": t("ekran.yapay_zeka_su_an_yanit_2")})
    return JsonResponse({"ok": True, **veri})


def _ai_resimleri(request):
    """Müşterinin seçtiği fotoğrafları (en fazla 3) küçültüp EXIF'siz base64'e çevirir."""
    resimler = []
    for f in request.FILES.getlist("resimler")[:3]:
        if f.content_type in ("image/jpeg", "image/png") and f.size <= 8 * 1024 * 1024:
            try:
                resimler.append(ai.resim_base64(f))
            except Exception:
                pass
    return resimler


@require_POST
@role_required(User.Role.CUSTOMER)
def customer_ai_chat(request):
    """Cihaz kaydı sayfasındaki arıza asistanı sohbeti: açıklama + fotoğraflar + konuşma geçmişi."""
    import json
    try:
        gecmis = json.loads(request.POST.get("mesajlar", "[]"))
    except ValueError:
        gecmis = []
    if not isinstance(gecmis, list):
        gecmis = []
    gecmis = [{"role": m.get("role"), "content": str(m.get("content", ""))[:1000]}
              for m in gecmis[-12:] if isinstance(m, dict) and m.get("role") in ("user", "assistant")]
    if not gecmis or gecmis[-1]["role"] != "user" or not gecmis[-1]["content"].strip():
        return JsonResponse({"ok": False, "hata": t("ekran.lutfen_bir_mesaj_yazin")})
    resimler = _ai_resimleri(request)
    aciklama = request.POST.get("aciklama", "").strip()[:1500]
    if request.POST.get("sayfa") == "ana":
        baglam = ("Müşteri portal ana sayfasından yazıyor; henüz servis kaydı yok. Amaç, mümkünse sorunu"
                  " kayıt oluşturmadan basit adımlarla çözmek. Cihaz türü/modeli sohbette geçmediyse kısaca sor.")
    else:
        # Kayıt formunda girilmiş cihaz bilgileri: yapay zekâ bunları bilsin, müşteriye tekrar sormasın
        alanlar = [("Cihaz türü", request.POST.get("tur", "").strip()),
                   ("Marka", request.POST.get("marka", "").strip()),
                   ("Model", request.POST.get("model", "").strip())]
        dolu = [f"{ad}: {deger[:80]}" for ad, deger in alanlar if deger and deger != "Diğer"]
        bos = [ad.lower() for ad, deger in alanlar if not deger or deger == "Diğer"]
        baglam = "Müşteri servis kaydı oluşturma sayfasında. "
        if dolu:
            baglam += ("Müşterinin formda ZATEN girdiği cihaz bilgileri: " + ", ".join(dolu) +
                       ". Bu bilgileri müşteriye tekrar SORMA; cevabını doğrudan bu cihaza göre ver.")
        if bos:
            baglam += (f" Formda henüz girilmemiş: {', '.join(bos)}. Doğru öneri için gerekiyorsa bunları müşteriye"
                       " kısaca sor ve formdaki «Cihaz bilgileri» bölümüne de yazabileceğini söyle.")
        baglam += f" Formdaki arıza açıklaması: {aciklama or '(henüz yazılmadı)'}."
    if resimler:
        baglam += f" Müşteri {len(resimler)} fotoğraf yükledi; son mesajla birlikte görüyorsun."
    baglam += (" Önerdiğin adımları denediğini ve sorunun sürdüğünü söylerse yeni adım sayma; sohbetin altındaki"
               " «Hâlâ düzelmedi, servis kaydı oluştur» butonuyla kayıt oluşturmasını öner.")
    cevap = ai.asistan_cevap(gecmis, "müşteri", baglam, ai.kullanici_bilgileri(request.user), resimler,
                             dil=aktif_dil())
    if not cevap:
        return JsonResponse({"ok": False, "hata": t("ekran.yapay_zeka_su_an_yanit_3")})
    return JsonResponse({"ok": True, "cevap": cevap.strip()})


def _own_device(request, tracking_id):
    return get_object_or_404(Device, tracking_id=tracking_id, customer=request.user)


@role_required(User.Role.CUSTOMER)
def customer_device_created(request, tracking_id):
    device = _own_device(request, tracking_id)
    return render(request, "core/customer_device_created.html", {
        "device": device, "attachments": device.attachments.all(),
    })


@require_POST
@role_required(User.Role.CUSTOMER)
def customer_device_cancel(request, tracking_id):
    """Müşteri, cihazı kargoya vermeden / servise teslim etmeden kaydını iptal eder.

    İptal edilen kayıt «Yeni kayıtlar» listesinden kendiliğinden düşer (new_devices_filter iptali kapsamaz)
    ve müşteri ekranında «İptal edildi» olarak görünür.
    """
    back = f"{resolve_url('core:customer_device_lookup')}?kod={tracking_id}"
    with transaction.atomic():
        # Aynı anda gelen kargo / teslim işlemiyle yarışmamak için kayıt kilitlenip durum yeniden denetlenir.
        device = get_object_or_404(Device.objects.select_for_update(), tracking_id=tracking_id, customer=request.user)
        if device.status == Device.Status.CANCELLED:
            messages.info(request, t("ekran.bu_kayit_zaten_iptal_edilmis"))
            return redirect(back)
        if not device.customer_can_cancel:
            messages.error(request, t("ekran.cihaz_kargoya_verildigi_veya_servise"))
            return redirect(back)
        device.status = Device.Status.CANCELLED
        device._actor = request.user
        device._history_note = "Müşteri kaydı iptal etti"
        device.save()
    log_action(AuditLog.Action.STATUS_CHANGE, user=request.user, request=request, target=device,
               description=f"Müşteri cihaz kaydını iptal etti: {device.tracking_id}")
    messages.success(request, t("ekran.numarali_kaydiniz_iptal_edildi", tracking_id=device.tracking_id))
    return redirect(back)


@role_required(User.Role.CUSTOMER)
def customer_device_lookup(request):
    code = request.GET.get("kod", "").strip()
    context = {"code": code, "searched": bool(code), "device": None}
    if code:
        # Yalnızca kendi hesabına ait kayıtlar aranır; başkasının kodu «bulunamadı» ile aynı yanıtı verir.
        device = Device.objects.filter(customer=request.user, tracking_id__iexact=code).first()
        if device:
            _decorate_device(device)
            timeline = build_stages(device)
            context.update({
                "device": device, "timeline": timeline,
                "attachments": device.attachments.all(), "history": device.status_history.all()[:12],
            })
            context.update(_customer_record_details(device, timeline))
    return render(request, "core/customer_device_lookup.html", context)


def _customer_record_details(device, timeline):
    """Müşteri «kayıt detayları» ekranı için özetler. Yalnızca müşteriye açık bilgiler kullanılır:
    iç notlar ve teknisyen/yönetici ayrıntıları gösterilmez."""
    S = Device.Status
    stages = timeline["stages"]
    when = {s["phase"]: s["when"] for s in stages if s["when"]}
    fmt = lambda m: timezone.localtime(m).strftime("%d.%m.%Y, %H:%M") if m else ""
    public_notes = list(device.notes.filter(customer_visible=True).order_by("created_at", "id"))

    # Kargo / teslim özeti
    status = device.status
    arrived = when.get(3)
    if status in (S.PRE_REGISTERED, S.AWAITING_CARGO):
        cargo = (t("ekran.kargo_bekleniyor") if device.is_cargo else t("ekran.teslim_bekleniyor"),
                 t("ekran.cihazinizi_kargoya_verdiginizde_surec_ba") if device.is_cargo
                 else t("ekran.cihazinizi_takip_kodunuzla_servise_getir"))
    elif status == S.IN_TRANSIT:
        cargo = ("Kargoda · Servise geliyor", t("ekran.cihaziniz_servise_dogru_yolda"))
    elif status == S.RETURN_SHIPPING:
        cargo = (t("ekran.size_gonderildi"), t("ekran.cihaziniz_ile_adresinize_gonderildi", firma=device.return_cargo_company or t("ekran.kargo_firmasi_bilinmiyor")))
    elif status == S.DELIVERED:
        cargo = ("Teslim edildi", t("ekran.cihaz_itibariyla_size_teslim_edildi", fmt=fmt(device.return_received_at or device.delivered_at or device.updated_at)))
    elif status == S.CANCELLED:
        cargo = (t("ekran.iptal_edildi"), t("ekran.bu_kayit_icin_gonderim_yapilmayacak"))
    else:
        cargo = (t("ekran.servise_ulasti"), t("ekran.cihaz_itibariyla_servise_teslim_edildi", fmt=fmt(arrived)) if arrived
                 else t("ekran.cihaziniz_serviste"))

    # Teknik değerlendirme özeti: müşteriyle paylaşılan son not, yoksa duruma göre kısa bilgi
    last_note = public_notes[-1] if public_notes else None
    if last_note:
        tech = (t("ekran.teknisyen_notu_paylasildi"), last_note.text)
    elif status in (S.PRE_REGISTERED, S.AWAITING_CARGO, S.IN_TRANSIT, S.RECEIVED):
        tech = (t("ekran.henuz_baslamadi"), t("ekran.cihaz_servise_ulasip_inceleme_basladigin"))
    elif status in (S.DIAGNOSING, S.WAITING_APPROVAL):
        tech = (t("ekran.inceleme_suruyor"), t("ekran.teknisyenimiz_arizanin_nedenini_belirliy"))
    elif status == S.UNREPAIRABLE:
        tech = (t("ekran.onarilamadi"), t("ekran.ayrinti_icin_servisle_iletisime_gecin"))
    else:
        tech = (t("ekran.degerlendirme_tamamlandi"), t("ekran.onarim_plani_belirlendi"))

    # Ücret ve ödeme
    # Kesin tutar, teknisyen «Teslime hazır» deyip ücreti girdiğinde (ya da ödeme alındıysa) müşteriye görünür;
    # onarım sürerken kullanılan parçalar tek başına «kesin tutar» sayılmaz.
    priced = status in (S.READY, S.RETURN_SHIPPING, S.DELIVERED) or device.is_paid
    exact = device.total_cost if priced and device.total_cost and device.total_cost > 0 else None
    if device.is_paid:
        payment = (t("ekran.odendi"), t("ekran.odemeniz_alindi_odeme_dokumu_e"))
    elif status == S.WAITING_APPROVAL:
        payment = (t("ekran.onayiniz_bekleniyor"), t("ekran.onarim_icin_onayiniz_bekleniyor_asagidak"))
    elif exact:
        payment = (t("ekran.odeme_bekleniyor"), t("ekran.onarim_tutari_belirlendi_odeme_alindigin"))
    else:
        payment = ("Beklemede", t("ekran.kesin_tutar_ve_onay_talebi"))

    # İşlem geçmişi: ulaşılan aşamalar + müşteriye açık notlar (eskiden yeniye) + sıradaki aşama
    events = [{"when": s["when"], "title": s["title"], "text": s["desc"]} for s in stages if s["when"]]
    events += [{"when": n.created_at, "title": t("ekran.servis_notu"), "text": n.text} for n in public_notes]
    events.sort(key=lambda e: e["when"])
    upcoming = next((s for s in stages if s["state"] == "todo"), None)

    return {
        "summary_cargo": cargo, "summary_tech": tech, "summary_payment": payment,
        "public_events": events, "next_stage": upcoming,
        "part_usages": list(device.part_usages.select_related("part").order_by("added_at")),
        "exact_cost": exact, "approval_pending": status == S.WAITING_APPROVAL,
        "approval": device.approvals.first() if status == S.WAITING_APPROVAL else None,
        "arrived_at": arrived, "delivered_at": device.return_received_at or device.delivered_at,
        "last_note": last_note,
        "can_pay": not payments.payment_block_reason(device),
        "cost_lines": payments.amount_lines(device) if exact else [],
    }


@role_required(User.Role.CUSTOMER)
def customer_cargo(request, tracking_id):
    device = _own_device(request, tracking_id)
    if not device.is_cargo:
        messages.info(request, t("ekran.bu_kayit_icin_kargo_sureci"))
        return redirect(f"{resolve_url('core:customer_device_lookup')}?kod={device.tracking_id}")
    can_report = device.status in (Device.Status.AWAITING_CARGO, Device.Status.IN_TRANSIT)
    form = CargoSentForm(request.POST or None, initial={"cargo_company": device.cargo_company,
                                                        "cargo_tracking_code": device.cargo_tracking_code})
    if request.method == "POST":
        if not can_report:
            raise PermissionDenied
        if form.is_valid():
            device.cargo_company = form.cleaned_data["cargo_company"]
            device.cargo_tracking_code = form.cleaned_data["cargo_tracking_code"]
            if device.status == Device.Status.AWAITING_CARGO:
                device.status = Device.Status.IN_TRANSIT
                device.cargo_sent_at = timezone.now()
            device._actor = request.user
            device._history_note = "Müşteri cihazı kargoya verdi"
            device.save()
            log_action(AuditLog.Action.UPDATE, user=request.user, request=request, target=device,
                       description=f"Kargo bilgisi girildi: {device.tracking_id} ({device.cargo_company})")
            messages.success(request, t("ekran.kargo_bilginiz_kaydedildi_cihaz_servise"))
            return redirect("core:customer_cargo", tracking_id=device.tracking_id)
    _decorate_device(device)
    S = Device.Status
    return render(request, "core/customer_cargo.html", {
        "device": device, "timeline": build_stages(device), "form": form, "can_report": can_report,
        "can_create_code": device.status == S.AWAITING_CARGO,                      # «Kod oluştur»
        "can_dispute": device.status == S.IN_TRANSIT and bool(device.cargo_code),   # «Kod oluştu, teslim sağlanmadı»
        "can_confirm_receipt": device.status == S.RETURN_SHIPPING,                  # «Ürünü teslim aldım»
    })


def _cargo_action(request, tracking_id, action, success):
    """Müşteri kargo işlemleri (kod oluştur / teslim sağlanmadı / teslim aldım) için ortak POST akışı."""
    device = _own_device(request, tracking_id)
    try:
        action(device, request.user, request=request)
    except CargoError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, success)
    return redirect("core:customer_cargo", tracking_id=device.tracking_id)


@require_POST
@role_required(User.Role.CUSTOMER)
def customer_cargo_code(request, tracking_id):
    return _cargo_action(request, tracking_id, cargo_flow.create_customer_cargo_code,
                         t("ekran.kargo_kodunuz_olusturuldu_kodu_kargo"))


@require_POST
@role_required(User.Role.CUSTOMER)
def customer_cargo_handover_failed(request, tracking_id):
    return _cargo_action(request, tracking_id, cargo_flow.report_handover_failed,
                         t("ekran.teslimin_yapilmadigini_servis_ekibine_bi"))


@require_POST
@role_required(User.Role.CUSTOMER)
def customer_receipt_confirm(request, tracking_id):
    device = _own_device(request, tracking_id)
    try:
        cargo_flow.confirm_delivery(device, request.user, request=request, via="uygulama")
    except CargoError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, t("ekran.tesekkurler_urunu_teslim_aldiginizi_serv"))
    return redirect("core:customer_cargo", tracking_id=device.tracking_id)


@require_POST
@role_required(User.Role.CUSTOMER)
def customer_approval_decide(request, tracking_id):
    """Müşteri kayıt detayındaki onay kartı: «Onaylıyorum» / «Onaylamıyorum» (+ isteğe bağlı not)."""
    device = _own_device(request, tracking_id)
    approval = device.approvals.filter(status="pending").first()
    decision = request.POST.get("decision")
    if approval is None or decision not in ("approve", "reject"):
        messages.error(request, t("ekran.bu_kayit_icin_yanit_bekleyen"))
    else:
        try:
            cargo_flow.decide_customer_approval(approval, decision == "approve", request.POST.get("note", ""),
                                                actor=request.user, via="uygulama", request=request)
        except CargoError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, t("ekran.onayiniz_servise_iletildi_onarima_devam") if decision == "approve"
                             else t("ekran.karariniz_servise_iletildi_onarim_yapilm"))
    return redirect(reverse("core:customer_device_lookup") + f"?kod={device.tracking_id}#onay")


def approval_decide(request, token):
    """E-postadaki «Onayla / Reddet» bağlantısı: oturum gerektirmez. Bağlantıyı açmak işlem yapmaz (e-posta
    tarayıcıları bağlantıları otomatik açabilir); karar sayfadaki düğmeye basılınca kaydedilir."""
    approval = cargo_flow.approval_from_token(token)
    if approval is None:
        raise Http404
    state, error = ("pending" if approval.is_pending else approval.status), ""
    if request.method == "POST" and approval.is_pending and request.POST.get("decision") in ("approve", "reject"):
        try:
            approval = cargo_flow.decide_customer_approval(
                approval, request.POST["decision"] == "approve", request.POST.get("note", ""),
                actor=approval.device.customer, via="e-posta bağlantısı", request=request)
            state = approval.status
        except CargoError as exc:
            error = str(exc)
    if state == "pending" and approval.device.status != Device.Status.WAITING_APPROVAL:
        state = "cancelled"
    device = approval.device
    return render(request, "core/approval_decide.html", {
        "approval": approval, "device": device, "state": state, "error": error,
        "label": f"{device.brand} {device.model}".strip(), "login_url": reverse("core:customer_login"),
    })


def receipt_confirm(request, token):
    """E-postadaki «Ürünü teslim aldım» bağlantısı. Bağlantıyı açmak tek başına işlem yapmaz (e-posta tarayıcıları
    bağlantıları otomatik açabilir); teslim, sayfadaki düğmeye basılınca onaylanır. Oturum açmak gerekmez."""
    device = cargo_flow.device_from_receipt_token(token)
    if device is None:
        raise Http404
    state = "ready"
    if request.method == "POST" and device.status == Device.Status.RETURN_SHIPPING:
        try:
            cargo_flow.confirm_delivery(device, None, request=request, via="e-posta bağlantısı")
            state = "confirmed"
        except CargoError:
            state = "unavailable"
        device.refresh_from_db()
    elif device.status == Device.Status.DELIVERED:
        state = "done"
    elif device.status != Device.Status.RETURN_SHIPPING:
        state = "unavailable"
    return render(request, "core/receipt_confirm.html", {
        "device": device, "state": state, "label": f"{device.brand} {device.model}".strip(),
        "login_url": reverse("core:customer_login"),
    })


# --- Teknisyen: cihaz sayfası ve kargo / durum işlemleri ---------------------------------------
def _tech_device(request, tracking_id):
    return get_object_or_404(Device.objects.select_related("customer"), tracking_id=tracking_id, technician=request.user)


@role_required(User.Role.TECHNICIAN)
def technician_device(request, tracking_id):
    device = _tech_device(request, tracking_id)
    return render(request, "core/technician_device.html", _technician_device_context(device))


TECH_AI_MAX_IMAGES = 6  # Kaggle'daki model için istek başına en fazla görüntü (kayıt fotoğrafı + yüklenen + video karesi)


@require_POST
@role_required(User.Role.TECHNICIAN)
def technician_ai_chat(request, tracking_id):
    """Teknisyen AI Çözüm Asistanı: cihaz kaydı bağlamı + sohbet + fotoğraf / video kareleri."""
    import json
    device = _tech_device(request, tracking_id)
    if request.POST.get("action") == "feedback":
        faydali = request.POST.get("value") == "1"
        log_action(AuditLog.Action.OTHER, user=request.user, request=request, target=device,
                   description=f"AI önerisi {'faydalı' if faydali else 'faydalı değil'} olarak işaretlendi: {device.tracking_id}")
        return JsonResponse({"ok": True})
    try:
        gecmis = json.loads(request.POST.get("mesajlar", "[]"))
    except ValueError:
        gecmis = []
    gecmis = [{"role": m.get("role"), "content": str(m.get("content", ""))[:2000]}
              for m in (gecmis if isinstance(gecmis, list) else [])[-12:]
              if isinstance(m, dict) and m.get("role") in ("user", "assistant")]
    if not gecmis or gecmis[-1]["role"] != "user" or not gecmis[-1]["content"].strip():
        return JsonResponse({"ok": False, "hata": t("ekran.lutfen_ariza_belirtisini_yazin")})

    resimler = []
    # 1) Müşterinin kayda eklediği fotoğraflar (teknisyen seçtiyse)
    secili = [int(x) for x in request.POST.getlist("kayit_foto") if x.isdigit()]
    for a in device.attachments.filter(pk__in=secili, kind=DeviceAttachment.Kind.PHOTO)[:TECH_AI_MAX_IMAGES]:
        try:
            with a.file.open("rb") as fh:
                resimler.append(ai.resim_base64(fh))
        except Exception:
            pass
    # 2) Teknisyenin yüklediği fotoğraflar, 3) videolardan tarayıcıda çıkarılan kareler (en sonda)
    for alan in ("resimler", "video_kareleri"):
        for f in request.FILES.getlist(alan):
            if len(resimler) >= TECH_AI_MAX_IMAGES:
                break
            if f.content_type in ("image/jpeg", "image/png", "image/webp") and f.size <= 10 * 1024 * 1024:
                try:
                    resimler.append(ai.resim_base64(f))
                except Exception:
                    pass
    kare = min(len(request.FILES.getlist("video_kareleri")), len(resimler))
    cevap = ai.teknisyen_cevap(device, gecmis, resimler, kare, dil=aktif_dil())
    if not cevap:
        return JsonResponse({"ok": False, "hata": t("ekran.yapay_zeka_su_an_yanit_4")})
    return JsonResponse({"ok": True, "cevap": cevap.strip(), "resim": len(resimler)})


def _technician_device_context(device):
    """Teknisyen cihaz detayı verileri (teknisyen paneli + yöneticinin salt-okunur görüntüleme modu)."""
    S = Device.Status
    labels = dict(Device.Status.choices)
    place = " / ".join(x for x in (device.return_district, device.return_city) if x)
    in_pipeline = device.status in cargo_flow.PIPELINE
    parts = list(StockPart.objects.filter(is_active=True, quantity__gt=0).order_by("name")) if in_pipeline else []
    usages = list(device.part_usages.select_related("part").order_by("-added_at"))
    return {
        "device": device, "history": _technician_history(device),
        # «Durumu güncelle» listesi: onarım aşamaları (mevcut durum işaretli)
        "status_steps": [(v, labels[v]) for v in PIPELINE_TARGETS] if in_pipeline else [],
        "can_note": device.status not in DONE_STATUSES,
        # Ödeme alındıktan sonra parça eklenirse tutar ödenenden farklı olur: parça kullanımı kapanır.
        "can_use_parts": in_pipeline and not device.is_paid, "parts_paid_locked": in_pipeline and device.is_paid,
        "stock_parts": parts, "part_usages": usages,
        "charges": list(device.charges.all()), "fee_locked": device.is_paid,
        "parts_total": device.parts_cost,
        "note_max": cargo_flow.NOTE_MAX,
        "return_address": ", ".join(x for x in (device.return_address, place) if x),
        "awaiting_customer_code": device.is_cargo and device.status == S.AWAITING_CARGO,
        "can_receive": device.is_cargo and device.status == S.IN_TRANSIT,
        "can_start": device.status == S.RECEIVED,
        "can_set_status": device.status in cargo_flow.PIPELINE,
        "status_options": [(v, labels[v]) for v in PIPELINE_TARGETS if v != device.status],
        "can_return": device.is_cargo and device.status == S.READY,
        "returning": device.status == S.RETURN_SHIPPING,
        "cargo_companies": CARGO_COMPANIES,
        "delivery_label": t("ekran.kargo_ile_gonderim") if device.is_cargo else t("ekran.elden_teslim"),
        "attachments": list(device.attachments.all()),
        "ai_enabled": settings.AI_ENABLED,
        # Son onay talebi (bekleyen ya da müşterinin kararı): «Durumu güncelle» kartında gösterilir
        "approval": device.approvals.first() if device.status == S.WAITING_APPROVAL else None,
        "approval_min": cargo_flow.APPROVAL_MIN,
    }


# --- Teknisyen › Geçmiş işlerim ------------------------------------------------------
HISTORY_PAGE_SIZE = 15
HISTORY_PILLS = {Device.Status.DELIVERED: "green", Device.Status.UNREPAIRABLE: "red", Device.Status.CANCELLED: "grey"}


def _completed_at(device):
    """Kaydın kapandığı an: kapanış durumuna son geçiş; yoksa teslim tarihi, o da yoksa son güncelleme."""
    moment = (device.status_history.filter(new_status__in=DONE_STATUSES)
              .order_by("-created_at").values_list("created_at", flat=True).first())
    return moment or device.delivered_at or device.updated_at


def _technician_history_context(request, tech):
    """«Geçmiş işlerim»: teknisyenin kapanmış (teslim edilen, onarılamayan, iptal) kayıtları; arama + sayfalama."""
    query = request.GET.get("q", "").strip()[:100]
    qs = (Device.objects.filter(technician=tech, status__in=DONE_STATUSES)
          .prefetch_related("part_usages__part"))
    for word in query.split()[:5]:
        qs = qs.filter(Q(tracking_id__icontains=word) | Q(brand__icontains=word) | Q(model__icontains=word)
                       | Q(customer_name__icontains=word))
    page_obj = Paginator(qs.order_by("-updated_at", "-id"), HISTORY_PAGE_SIZE).get_page(request.GET.get("page"))
    rows = list(page_obj.object_list)
    for device in rows:
        device.done_label = _list_date(_completed_at(device))
        device.parts_label = ", ".join(f"{u.part.name} x{u.quantity}" for u in device.part_usages.all())
        device.pill_tone = HISTORY_PILLS.get(device.status, "grey")
    return {"devices": rows, "page_obj": page_obj, "q": query, "filtered": bool(query),
            "total": page_obj.paginator.count, "nav_page": "history"}


def _history_device_context(device):
    return {"device": device, "history": _technician_history(device), "nav_page": "history",
            "contact_email": device.customer_email or (device.customer.email if device.customer_id else "")}


@role_required(User.Role.TECHNICIAN)
def technician_history(request):
    return render(request, "core/technician_history.html", _technician_history_context(request, request.user))


@role_required(User.Role.TECHNICIAN)
def technician_history_device(request, tracking_id):
    device = get_object_or_404(Device.objects.select_related("customer"), tracking_id=tracking_id,
                               technician=request.user, status__in=DONE_STATUSES)
    return render(request, "core/technician_history_device.html", _history_device_context(device))


# --- Teknisyen › Kargolanacaklar ----------------------------------------------------
def _ready_at(device):
    """Cihazın «Teslime hazır» (ya da «Onarılamadı») durumuna son geçtiği an (yoksa son güncelleme)."""
    return (device.status_history.filter(new_status__in=payments.PAYABLE_STATUSES).order_by("-created_at")
            .values_list("created_at", flat=True).first() or device.updated_at)


def _technician_cargo_context(request, tech):
    """Teknisyenin kargolanacak cihazları: teslime hazır ya da onarılamamış + kargolu. Ödemesi alınanlar (ve ücretsiz
    iadeler) gönderilebilir, ödemesi beklenenler «Ödeme bekleyen» kartında kilitli durur."""
    base = list(Device.objects.filter(technician=tech, status__in=payments.PAYABLE_STATUSES,
                                      delivery_method=Device.DeliveryMethod.CARGO)
                .select_related("customer").prefetch_related("charges").order_by("updated_at", "id"))
    paid = [d for d in base if not payments.needs_payment(d)]      # «paid»: gönderilebilir (ödendi ya da ücretsiz)
    unpaid = [d for d in base if payments.needs_payment(d)]
    for device in (*paid, *unpaid):
        device.place_label = _cargo_place(device)
        ready = timezone.localtime(_ready_at(device))
        device.ready_label = f"{ready.day} {ay_kisa(ready.month)} {ready.year}"
    wanted = request.GET.get("cihaz", "")
    selected = next((d for d in paid if d.tracking_id == wanted), paid[0] if paid else None)
    today = timezone.localdate()
    shipped_today = Device.objects.filter(technician=tech, return_cargo_code_created_at__date=today).count()
    notice = None
    payment = (Notification.objects.filter(recipient=tech, title__in=tum_dillerde(PAYMENT_NOTICE_TITLE),
                                           device__in=[d.pk for d in paid],
                                           created_at__gte=timezone.now() - timedelta(days=3))
               .select_related("device").order_by("-created_at").first())
    if payment:
        amount = _device_amount(payment.device)
        notice = {"device": payment.device, "amount": _money(amount) if amount else "", "ago": _ago(payment.created_at)}
    return {"paid_devices": paid, "unpaid_devices": unpaid, "selected": selected, "shipped_today": shipped_today,
            "notice": notice, "cargo_companies": CARGO_COMPANIES}


@role_required(User.Role.TECHNICIAN)
def technician_cargo(request):
    return render(request, "core/technician_cargo.html", _technician_cargo_context(request, request.user))


@require_POST
@role_required(User.Role.TECHNICIAN)
def technician_cargo_ship(request, tracking_id):
    """«Kargoya verildi olarak işaretle»: ödemesi alınmış, teslime hazır kargolu cihaz geri kargoya verilir
    (cargo.create_return_cargo_code: durum «Geri kargoda», müşteriye bildirim + «Ürünü teslim aldım» e-postası)."""
    device = _tech_device(request, tracking_id)
    company = request.POST.get("cargo_company", "").strip()
    tracking = request.POST.get("cargo_tracking_code", "").strip()[:60]
    back = reverse("core:technician_cargo") + f"?cihaz={device.tracking_id}#kargo-form"
    try:
        if payments.needs_payment(device):
            raise CargoError(t("ekran.odemesi_alinmamis_cihaz_kargolanamaz"))
        if company not in CARGO_COMPANIES:
            raise CargoError(t("ekran.kargo_firmasini_secin"))
        cargo_flow.create_return_cargo_code(device, request.user, company=company, tracking=tracking, request=request)
    except CargoError as exc:
        messages.error(request, str(exc))
        return redirect(back)
    notify_admins(M("bildirim.kargoya_verildi.baslik"),
                  M("bildirim.geri_kargo.admin", etiket=f"{device.tracking_id} · {device.title}", ad=request.user.display_name,
                    kargo=company + (f" · {tracking}" if tracking else "")),
                  url=reverse("core:admin_device_detail", args=[device.pk]), device=device)
    messages.success(request, t("ekran.kargoya_verildi_musteriye_ve_yoneticiye", tracking_id=device.tracking_id))
    return redirect("core:technician_cargo")


# --- Teknisyen › Profil (şifre değiştir + izin talebi) --------------------------------
@role_required(User.Role.TECHNICIAN)
def technician_profile(request):
    user = request.user
    action = request.POST.get("action", "") if request.method == "POST" else ""
    pw_form = ProfilePasswordForm(user, request.POST if action == "password" else None)
    leave_form = LeaveRequestForm(request.POST if action == "leave" else None, technician=user,
                                  initial={"phone": user.phone})
    if action == "password" and pw_form.is_valid():
        try:
            user = pw_form.save(commit=False)   # LDAP açıkken yeni şifre dizine yazılır
        except accounts.DirectoryError:
            pw_form.add_error(None, DIRECTORY_DOWN)
        else:
            user.save(update_fields=["password"])
            update_session_auth_hash(request, user)   # oturum açık kalsın
            log_action(AuditLog.Action.PASSWORD_CHANGE, user=user, request=request, target=user,
                       description="Şifre profil sayfasından değiştirildi")
            messages.success(request, t("ekran.sifreniz_degistirildi"))
            return redirect("core:technician_profile")
    if action == "leave" and leave_form.is_valid():
        data = leave_form.cleaned_data
        description = data.get("description", "")
        if data.get("phone"):
            # Veritabanına yazılan izin açıklaması: kayıtlı veriler tek dilde (Türkçe) tutulur
            description = (f"{description} " if description else "") + f"(İletişim: {data['phone']})"
        # Onay bekliyor: kayıt sinyali yöneticilere Onayla / Reddet bildirimi gönderir.
        leave = TechnicianLeave.objects.create(technician=user, leave_type=data["leave_type"],
                                               start_date=data["start_date"], end_date=data["end_date"],
                                               description=description[:500], status=TechnicianLeave.Status.PENDING)
        log_action(AuditLog.Action.LEAVE, user=user, request=request, target=leave,
                   description=f"İzin talebi oluşturuldu: {leave.start_date:%d.%m.%Y} – {leave.end_date:%d.%m.%Y}")
        messages.success(request, t("ekran.izin_talebiniz_yoneticiye_iletildi_onayl"))
        return redirect("core:technician_profile")
    return render(request, "core/technician_profile.html", {
        "pw_form": pw_form, "leave_form": leave_form, "action": action,
        "leaves": list(user.leaves.order_by("-created_at", "-id")[:5]),
        "today_iso": timezone.localdate().isoformat(),
    })


# --- Yönetici › Profil (hesap bilgileri + şifre değiştir) -------------------------------
@role_required(User.Role.ADMIN)
def admin_profile(request):
    """Teknisyen profilindeki şifre değiştirme ile aynı form ve kurallar (LDAP uyumlu, oturum açık kalır)."""
    user = request.user
    pw_form = ProfilePasswordForm(user, request.POST or None)
    if request.method == "POST" and pw_form.is_valid():
        try:
            user = pw_form.save(commit=False)   # LDAP açıkken yeni şifre dizine yazılır
        except accounts.DirectoryError:
            pw_form.add_error(None, DIRECTORY_DOWN)
        else:
            user.save(update_fields=["password"])
            update_session_auth_hash(request, user)
            log_action(AuditLog.Action.PASSWORD_CHANGE, user=user, request=request, target=user,
                       description="Şifre profil sayfasından değiştirildi")
            messages.success(request, t("ekran.sifreniz_degistirildi"))
            return redirect("core:admin_profile")
    return render(request, "core/admin_profile.html", {"pw_form": pw_form})


# --- Teknisyen › Stok Depo (salt-okunur depo + parça talebi) --------------------------
STOCK_REQUEST_LIMIT = 10  # «Taleplerim» tablosunda görünen en yeni talep sayısı


def _technician_stock_context(request, tech, form=None):
    query = request.GET.get("q", "").strip()[:100]
    critical_only = request.GET.get("kritik") == "1"
    active = StockPart.objects.filter(is_active=True)
    parts = active.order_by("name")
    for word in query.split()[:5]:
        parts = parts.filter(Q(code__icontains=word) | Q(name__icontains=word))
    if critical_only:
        parts = parts.filter(quantity__lte=F("critical_level"))
    parts = list(parts)
    # «Taleplerim»: ekranda yalnızca en yeni 10 talep; eskiler silinmez, veritabanında kalır.
    mine = StockRequest.objects.filter(technician=tech)
    requests = list(mine.order_by("-created_at", "-id")[:STOCK_REQUEST_LIMIT])
    return {"parts": parts, "q": query, "critical_only": critical_only, "filtered": bool(query or critical_only),
            "part_total": active.count(), "critical_total": active.filter(quantity__lte=F("critical_level")).count(),
            "requests": requests, "request_total": mine.count(), "request_limit": STOCK_REQUEST_LIMIT,
            "pending_total": mine.filter(status="pending").count(),
            "form": form or StockRequestForm(), "person": tech}


@role_required(User.Role.TECHNICIAN)
def technician_stock(request):
    form = StockRequestForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        req = create_stock_request(request.user, form.cleaned_data["part_name"], form.cleaned_data["quantity"],
                                   form.cleaned_data["note"], request=request)
        messages.success(request, t("ekran.talebiniz_yoneticiye_iletildi", code=req.code))
        return redirect("core:technician_stock")
    return render(request, "core/technician_stock.html", _technician_stock_context(request, request.user, form))


# --- Personel Yönetimi › Personel olarak görüntüle (salt-okunur) ---------------------
# Yönetici teknisyenin hesabına GEÇMEZ: oturum yöneticide kalır, bu sayfalar yalnızca yöneticiye açıktır ve
# teknisyenin verisini gösterir. Teknisyen işlem uçları (role_required TECHNICIAN) yöneticiye kapalı olduğu için
# görüntüleme modunda hiçbir değişiklik yapılamaz; şablonlar da işlem düğmelerini göstermez.
def _viewas_target(pk):
    return get_object_or_404(User, pk=pk, role=User.Role.TECHNICIAN)


def _viewas_log(request, person, what):
    log_action(AuditLog.Action.OTHER, user=request.user, request=request, target=person,
               description=f"Personel olarak görüntüleme: {person.display_name} · {what}")


def _viewas_context(request, person, page):
    return {"viewas": person, "viewas_page": page, "nav_role": "viewas",
            "viewas_unread": person.notifications.filter(read_at__isnull=True).count()}


@role_required(User.Role.ADMIN)
def viewas_dashboard(request, pk):
    person = _viewas_target(pk)
    _viewas_log(request, person, "Cihazlarım")
    context = _technician_dashboard_context(person)
    context.update(_viewas_context(request, person, "dashboard"))
    return render(request, "core/technician_dashboard.html", context)


@role_required(User.Role.ADMIN)
def viewas_device(request, pk, tracking_id):
    person = _viewas_target(pk)
    device = get_object_or_404(Device.objects.select_related("customer"), tracking_id=tracking_id, technician=person)
    _viewas_log(request, person, f"cihaz {device.tracking_id}")
    context = _technician_device_context(device)
    context.update(_viewas_context(request, person, "dashboard"))
    return render(request, "core/technician_device.html", context)


@role_required(User.Role.ADMIN)
def viewas_history(request, pk):
    person = _viewas_target(pk)
    _viewas_log(request, person, "Geçmiş işlerim")
    context = _technician_history_context(request, person)
    context.update(_viewas_context(request, person, "history"))
    return render(request, "core/technician_history.html", context)


@role_required(User.Role.ADMIN)
def viewas_history_device(request, pk, tracking_id):
    person = _viewas_target(pk)
    device = get_object_or_404(Device.objects.select_related("customer"), tracking_id=tracking_id,
                               technician=person, status__in=DONE_STATUSES)
    _viewas_log(request, person, f"geçmiş iş {device.tracking_id}")
    context = _history_device_context(device)
    context.update(_viewas_context(request, person, "history"))
    return render(request, "core/technician_history_device.html", context)


@role_required(User.Role.ADMIN)
def viewas_cargo(request, pk):
    person = _viewas_target(pk)
    _viewas_log(request, person, "Kargolanacaklar")
    context = _technician_cargo_context(request, person)
    context.update(_viewas_context(request, person, "cargo"))
    return render(request, "core/technician_cargo.html", context)


@role_required(User.Role.ADMIN)
def viewas_stock(request, pk):
    person = _viewas_target(pk)
    _viewas_log(request, person, "Stok Depo")
    context = _technician_stock_context(request, person)
    context.update(_viewas_context(request, person, "stock"))
    return render(request, "core/technician_stock.html", context)


@role_required(User.Role.ADMIN)
def viewas_notifications(request, pk):
    """Teknisyenin bildirimleri (son 10). Salt-okunur: görüntülemek bildirimleri okundu yapmaz."""
    person = _viewas_target(pk)
    _viewas_log(request, person, "Bildirimlerim")
    context = _technician_notifications_context(person)
    context.update(_viewas_context(request, person, "notifications"))
    return render(request, "core/technician_notifications.html", context)


def _parse_fee(post):
    """Ücret kutusu: işçilik + (açıklama, tutar) ek kalemleri. Boş satırlar atlanır."""
    labor = cargo_flow.parse_money(post.get("labor_cost", ""), t("ekran.iscilik_ucreti"))
    items = []
    for label, raw in zip(post.getlist("charge_label"), post.getlist("charge_amount")):
        label = " ".join((label or "").split())[:120]
        if not label and not (raw or "").strip():
            continue
        if len(label) < 2:
            raise CargoError(t("ekran.her_ek_kalem_icin_bir"))
        amount = cargo_flow.parse_money(raw, t("ekran.tutari", label=label))
        if amount <= 0:
            raise CargoError(t("ekran.icin_tutar_girin", label=label))
        items.append((label, amount))
    return labor, items


@require_POST
@role_required(User.Role.TECHNICIAN)
def technician_device_action(request, tracking_id):
    device = _tech_device(request, tracking_id)
    action = request.POST.get("action", "")
    user = request.user
    try:
        if action == "receive":
            cargo_flow.technician_receive_cargo(device, user, request=request)
            messages.success(request, t("ekran.kargo_teslim_alindi_olarak_isaretlendi"))
        elif action == "start":
            cargo_flow.technician_start_work(device, user, request=request)
            messages.success(request, t("ekran.isleme_baslandi_kayit_inceleniyor_durumu"))
        elif action == "status":
            cargo_flow.technician_set_status(device, user, request.POST.get("status", ""), request=request)
            messages.success(request, t("ekran.durum_guncellendi"))
        elif action == "update":
            # «Durumu güncelle» kartı: durum (değiştiyse) ve/veya işlem notu
            new_status = request.POST.get("status", "")
            note = request.POST.get("note", "").strip()
            visible = request.POST.get("customer_visible") == "on"
            change = bool(new_status) and new_status != device.status
            # «Teslime hazır» seçilince ücret kutusu zorunlu; zaten hazırsa (ödenmemişse) ücret güncellenebilir.
            fee = None
            optional_fee = False
            # Ödemesi alınmış kayıtta ücret kilitlidir: «Teslime hazır» ücret kutusu olmadan seçilir.
            if new_status == Device.Status.READY and not device.is_paid and ("labor_cost" in request.POST or change):
                fee = _parse_fee(request.POST)
            elif new_status == Device.Status.UNREPAIRABLE and change and not device.is_paid and "labor_cost" in request.POST:
                # Onarılamadı: isteğe bağlı inceleme ücreti (boş bırakılırsa cihaz ücretsiz iade edilir).
                fee = _parse_fee(request.POST)
                optional_fee = True
            if not change and not note and fee is None:
                raise CargoError(t("ekran.yeni_bir_durum_secin_ya"))
            if device.status in DONE_STATUSES:
                raise CargoError(t("ekran.kapanmis_kayda_not_eklenemez"))
            # «Müşteri onayı bekliyor»: not zorunlu ve müşteriye iletilir. Müşteri önceki talebi yanıtladıysa aynı
            # aşamada «Müşteriden yeniden onay iste» işaretlenerek yeni talep (ör. yeni teklif) gönderilebilir.
            reapprove = request.POST.get("reapprove") == "on" and device.status == Device.Status.WAITING_APPROVAL
            if new_status == Device.Status.WAITING_APPROVAL and (change or reapprove):
                cargo_flow.request_customer_approval(device, user, note, request=request)
                messages.success(request, t("ekran.musteri_onayi_istendi_aciklamaniz_muster"))
                return redirect("core:technician_device", tracking_id=device.tracking_id)
            with transaction.atomic():
                if fee is not None:
                    cargo_flow.set_repair_charges(device, user, fee[0], fee[1], request=request, allow_zero=optional_fee)
                    device.refresh_from_db()
                if change:
                    cargo_flow.technician_set_status(device, user, new_status, request=request)
                if note:
                    cargo_flow.add_technician_note(device, user, note, customer_visible=visible, request=request)
            fee_total = Device.objects.get(pk=device.pk).total_cost if fee is not None else 0
            done = [t("ekran.durum_guncellendi_2") if change else "",
                    t("ekran.onarim_tutari_olarak_kaydedildi", money=_money(fee_total)) if fee_total > 0 else "",
                    (t("ekran.not_musteriyle_paylasildi") if visible else t("ekran.ic_not_kaydedildi")) if note else ""]
            messages.success(request, ". ".join(x for x in done if x) + ".")
        elif action == "use_part":
            raw_part, raw_qty = request.POST.get("part", ""), request.POST.get("quantity", "")
            part = StockPart.objects.filter(pk=int(raw_part)).first() if raw_part.isdigit() and len(raw_part) < 10 else None
            if part is None:
                raise CargoError(t("ekran.depodan_bir_parca_secin"))
            if not (raw_qty.isdigit() and len(raw_qty) < 4):
                raise CargoError(t("ekran.kullanilacak_adedi_girin"))
            cargo_flow.technician_use_part(device, user, part, int(raw_qty), request=request)
            part.refresh_from_db()
            messages.success(request, t("ekran.icin_adet_kullanim_kaydedildi_depoda", name=part.name, raw_qty=raw_qty, quantity=part.quantity))
        elif action == "return_code":
            # Kargolama yalnızca «Kargolanacaklar» sekmesinden yapılır (orada ödeme kontrolü var).
            raise CargoError(t("ekran.teslime_hazir_cihazlar_kargolanacaklar_s"))
        else:
            raise CargoError(t("ekran.gecersiz_islem"))
    except CargoError as exc:
        messages.error(request, str(exc))
    return redirect("core:technician_device", tracking_id=device.tracking_id)


@login_required
def attachment_file(request, pk):
    """Cihaz fotoğraf/videosunu yalnızca sahibi müşteriye, cihaza atanmış teknisyene ve yöneticiye sunar."""
    attachment = get_object_or_404(DeviceAttachment.objects.select_related("device"), pk=pk)
    user = request.user
    if user.role == User.Role.CUSTOMER and attachment.device.customer_id != user.pk:
        raise Http404
    if user.role == User.Role.TECHNICIAN and attachment.device.technician_id != user.pk:
        raise Http404
    try:
        handle = attachment.file.open("rb")
    except FileNotFoundError:
        raise Http404
    content_type = mimetypes.guess_type(attachment.original_name)[0] or "application/octet-stream"
    response = FileResponse(handle, content_type=content_type)
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Disposition"] = "inline"
    return response


# --- Bildirimler -----------------------------------------------------------------
NOTIFICATION_POPUP_LIMIT = 6  # zil kutusunda görünen son bildirim sayısı
NOTIFICATION_PANEL_LIMIT = 10  # Bildirimler sayfasında görünen son bildirim sayısı (eskiler silinmez, yalnızca gösterilmez)


def _notification_dict(n):
    return {"id": n.id, "title": n.title, "body": n.body, "read": n.is_read,
            "url": reverse("core:notification_open", args=[n.id]),
            "time": timezone.localtime(n.created_at).strftime("%d.%m.%Y %H:%M")}


@login_required
@require_GET
def notifications_feed(request):
    """notify.js bu uç noktayı yoklar: son bildirim no, okunmamış sayısı, yeni ve son bildirimler."""
    try:
        after = int(request.GET.get("after", "0"))
    except ValueError:
        after = 0
    mine = visible_notifications(request.user)
    latest = mine.order_by("-id").values_list("id", flat=True).first() or 0
    new = [_notification_dict(n) for n in mine.filter(id__gt=after).order_by("id")[:10]]
    recent = [_notification_dict(n) for n in mine.order_by("-id")[:NOTIFICATION_POPUP_LIMIT]]
    response = JsonResponse({"latest": latest, "unread": mine.filter(read_at__isnull=True).count(),
                             "new": new, "recent": recent})
    response["Cache-Control"] = "no-store"
    return response


@login_required
def notification_open(request, pk):
    notification = get_object_or_404(Notification, pk=pk, recipient=request.user)
    if notification.read_at is None:
        notification.read_at = timezone.now()
        notification.save(update_fields=["read_at"])
    if request.user.role == User.Role.ADMIN:
        # Admin: zil kutusundan ya da tarayıcı bildiriminden gelen tıklama Django yönetimine değil, Bildirimler paneline gider.
        return redirect("core:notifications_list")
    target = notification.url if notification.url.startswith("/") and not notification.url.startswith("//") else ""
    return redirect(target or role_home_url(request.user))


@login_required
@require_POST
def notifications_mark_read(request):
    visible_notifications(request.user).filter(read_at__isnull=True).update(read_at=timezone.now())
    if request.headers.get("x-requested-with") == "XMLHttpRequest":
        return JsonResponse({"ok": True})
    return redirect("core:notifications_list")


@login_required
@require_POST
def notification_mark_one(request, pk):
    """Yalnızca seçilen bildirimi okundu yapar; diğer bildirimlere dokunmaz. Başkasının bildirimi 404 döner."""
    Notification.objects.filter(pk=pk, recipient=request.user, read_at__isnull=True).update(read_at=timezone.now())
    get_object_or_404(Notification, pk=pk, recipient=request.user)
    if request.headers.get("x-requested-with") == "XMLHttpRequest":
        unread = visible_notifications(request.user).filter(read_at__isnull=True).count()
        return JsonResponse({"ok": True, "id": pk, "unread": unread})
    return redirect("core:notifications_list")


@login_required
def notifications_list(request):
    if request.user.role == User.Role.ADMIN:
        return _admin_notifications(request)
    if request.user.role == User.Role.TECHNICIAN:
        return render(request, "core/technician_notifications.html", _technician_notifications_context(request.user))
    base = "core/base_customer_app.html" if request.user.role == User.Role.CUSTOMER else "core/base_app.html"
    items = request.user.notifications.order_by("-created_at", "-id")[:NOTIFICATION_PANEL_LIMIT]
    return render(request, "core/notifications.html", {"base_template": base, "items": items,
                                                        "panel_limit": NOTIFICATION_PANEL_LIMIT})


# --- Teknisyen bildirim paneli (Bildirimlerim) -------------------------------------
# başlık -> (kimden, etiket, renk, simge). Listede olmayanlar «Sistem» olarak gösterilir.
# Sözlük anahtarları veritabanında saklanan (Türkçe) bildirim başlıklarıdır; eşleşme için çevrilmez.
# «kimden» ve «etiket» dil anahtarıdır (lang/*.json → bildirim.kimden.*, bildirim.etiket.*).
TECH_NOTE_STYLES = {
    "Size yeni bir iş atandı": ("yonetici", "yeni_atama", "blue", "userplus"),
    "Bir iş sizden alındı": ("yonetici", "atama", "gray", "userplus"),
    "Size izin tanımlandı": ("yonetici", "izin_onaylandi", "green", "calendar"),
    "İzniniz güncellendi": ("yonetici", "izin_guncellendi", "blue", "calendar"),
    "İzniniz iptal edildi": ("yonetici", "izin_iptal", "red", "calendar"),
    "İzin talebiniz onaylandı": ("yonetici", "izin_onaylandi", "green", "calendar"),
    "İzin talebiniz reddedildi": ("yonetici", "izin_reddedildi", "red", "calendar"),
    "Parça talebiniz onaylandı": ("yonetici", "parca_talebi", "green", "box"),
    "Parça talebiniz reddedildi": ("yonetici", "parca_talebi", "red", "box"),
    "Ödeme alındı": ("sistem", "odeme", "green", "check"),
    "Cihaz kargoya verildi": ("sistem", "kargo", "blue", "truck"),
    "Cihaz teslim alındı": ("sistem", "kargo", "blue", "truck"),
    "Ürün müşteriye teslim edildi": ("sistem", "durum", "green", "check"),
}


def _tech_note_card(n, today):
    who, label, tone, icon = TECH_NOTE_STYLES.get(n.title, ("sistem", "", "gray", "bell"))
    if n.kind == Notification.Kind.DELAY:
        who, label, tone, icon = "sistem_uyarisi", "gecikme", "red", "clock"
    elif n.kind == Notification.Kind.STOCK and not label:
        label, tone, icon = "stok", "gray", "box"
    # Yöneticiden gelen bildirimde, bildirimi yapan yöneticinin adı gösterilir
    who = n.actor.display_name if (n.actor_id and who == "yonetici") else t(f"bildirim.kimden.{who}")
    label = t(f"bildirim.etiket.{label}") if label else ""
    return {"n": n, "who": who, "label": label, "tone": tone, "icon": icon, "title": n.title,
            "body": n.body, "time": _note_time(n.created_at, today),
            "link": reverse("core:notification_open", args=[n.pk]) if n.url else ""}


def _technician_notifications_context(tech):
    """Teknisyen «Bildirimlerim»: son 10 bildirim, günlere göre gruplu + özet (okunmamış, bugün, dün)."""
    items = list(tech.notifications.select_related("actor").order_by("-created_at", "-id")[:NOTIFICATION_PANEL_LIMIT])
    today = timezone.localdate()
    yesterday = today - timedelta(days=1)
    groups = []
    for n in items:
        day = timezone.localdate(n.created_at)
        name = t("ekran.bugun") if day == today else t("ekran.dun") if day == yesterday else f"{day:%d.%m.%Y}"
        if not groups or groups[-1]["label"] != name:
            groups.append({"label": name, "cards": []})
        groups[-1]["cards"].append(_tech_note_card(n, today))
    start_today = timezone.make_aware(datetime.datetime.combine(today, datetime.time.min))
    start_yesterday = start_today - timedelta(days=1)
    mine = tech.notifications.all()
    return {"groups": groups, "panel_limit": NOTIFICATION_PANEL_LIMIT,
            "unread_total": mine.filter(read_at__isnull=True).count(),
            "today_total": mine.filter(created_at__gte=start_today).count(),
            "yesterday_total": mine.filter(created_at__gte=start_yesterday, created_at__lt=start_today).count()}


# --- Admin bildirim paneli (Bildirimlerim) ----------------------------------------
# tür -> (etiket, renk, simge, bağlantı yazısı)
NOTE_KINDS = {
    Notification.Kind.PART_REQUEST: (t_lazy("ekran.parca_talebi"), "orange", "box", t_lazy("ekran.cihazi_ac")),
    Notification.Kind.LEAVE: (t_lazy("ekran.izin_talebi"), "blue", "calendar", t_lazy("ekran.izin_takvimini_ac")),
    Notification.Kind.DELAY: (t_lazy("ekran.tur_gecikme"), "red", "clock", t_lazy("ekran.cihazi_ac")),
    Notification.Kind.NOTE: (t_lazy("ekran.tur_not"), "green", "chat", t_lazy("ekran.cihazi_ac")),
    Notification.Kind.STATUS: (t_lazy("ekran.tur_durum"), "green", "check", t_lazy("ekran.cihazi_ac")),
    Notification.Kind.STOCK: (t_lazy("ekran.tur_stok"), "gray", "box", t_lazy("ekran.stok_hareketini_ac")),
    Notification.Kind.GENERAL: ("", "gray", "bell", t_lazy("ekran.ac")),
}


def _note_time(moment, today):
    local = timezone.localtime(moment)
    if local.date() == today:
        return _ago(moment)
    if local.date() == today - timedelta(days=1):
        return t("bildirim.dun_saat", saat=f"{local:%H:%M}")
    return f"{local:%d.%m.%Y %H:%M}"


def _note_card(n, today):
    label, tone, icon, link_label = NOTE_KINDS.get(n.kind, NOTE_KINDS[Notification.Kind.GENERAL])
    body = n.body
    state = None  # None: işlem yok · "pending": Onayla/Reddet · diğerleri: sonuç yazısı
    approve_url = reject_url = ""
    if n.kind == Notification.Kind.PART_REQUEST and n.part_request_id:
        pr = n.part_request
        qty = t("ekran.adet_parantez", adet=pr.quantity) if pr.quantity > 1 else ""
        body = t("ekran.icin_parcasi_talep_etti_stokta", tracking_id=pr.device.tracking_id, name=pr.part.name, qty=qty, quantity=pr.part.quantity)
        state = pr.status
    elif n.kind == Notification.Kind.PART_REQUEST and n.stock_request_id:
        state = n.stock_request.status
    elif n.kind == Notification.Kind.LEAVE and n.leave_id:
        state = n.leave.status
    if state == "pending":
        approve_url = reverse("core:notification_approve", args=[n.pk])
        reject_url = reverse("core:notification_reject", args=[n.pk])
    device_url = ""
    if n.kind == Notification.Kind.GENERAL and n.device_id:
        d = n.device  # yeni kayıt / kargoya verildi bildirimleri: atama yapılacak panel detayına götürür
        awaiting = d.status in (Device.Status.PRE_REGISTERED, Device.Status.AWAITING_CARGO, Device.Status.IN_TRANSIT) or (
            d.status == Device.Status.RECEIVED and d.technician_id is None)
        device_url = reverse("core:admin_new_device_detail" if awaiting else "core:admin_device_detail", args=[d.pk])
    return {
        "device_url": device_url,
        "n": n, "heading": n.actor.display_name if n.actor_id else n.title, "label": label, "tone": tone,
        "icon": icon, "body": body, "time": _note_time(n.created_at, today),
        "link": reverse("core:notification_open", args=[n.pk]) if n.url else "", "link_label": link_label,
        "pending": state == "pending", "approve_url": approve_url, "reject_url": reject_url,
        "result": {"approved": t("ekran.onaylandi"), "rejected": "Reddedildi"}.get(state, ""),
    }


def _admin_notifications(request):
    user = request.user
    qs = visible_notifications(user)
    items = list(qs.select_related("actor", "device", "leave", "part_request__part", "part_request__device", "stock_request")
                 .order_by("-created_at", "-id")[:NOTIFICATION_PANEL_LIMIT])
    today = timezone.localdate()
    groups = []
    for n in items:
        day = timezone.localdate(n.created_at)
        name = t("ekran.bugun") if day == today else t("ekran.dun") if day == today - timedelta(days=1) else f"{day:%d.%m.%Y}"
        if not groups or groups[-1]["label"] != name:
            groups.append({"label": name, "cards": []})
        groups[-1]["cards"].append(_note_card(n, today))
    pending_parts = (PartRequest.objects.filter(status=PartRequest.Status.PENDING).count()
                     + StockRequest.objects.filter(status=StockRequest.Status.PENDING).count())
    pending_leaves = TechnicianLeave.objects.filter(status=TechnicianLeave.Status.PENDING).count()
    prefs = NotificationPreference.objects.filter(user=user).first() or NotificationPreference(user=user)
    toggles = [(field, prefs._meta.get_field(field).verbose_name, getattr(prefs, field))
               for field in NotificationPreference.KIND_FIELDS.values()]
    return render(request, "core/admin_notifications.html", {
        "groups": groups, "has_items": bool(items), "latest_id": qs.order_by("-id").values_list("id", flat=True).first() or 0,
        "pending_total": pending_parts + pending_leaves, "pending_parts": pending_parts,
        "pending_leaves": pending_leaves, "toggles": toggles, "panel_limit": NOTIFICATION_PANEL_LIMIT,
    })


@require_POST
@role_required(User.Role.ADMIN)
def notification_decide(request, pk, decision):
    note = get_object_or_404(Notification, pk=pk, recipient=request.user)
    approve = decision == "approve"
    try:
        if note.kind == Notification.Kind.PART_REQUEST and note.part_request_id:
            decide_part_request(note.part_request, request.user, approve, request=request)
            messages.success(request, t("ekran.parca_talebi_onaylandi_parca_stoktan") if approve
                             else t("ekran.parca_talebi_reddedildi"))
        elif note.kind == Notification.Kind.PART_REQUEST and note.stock_request_id:
            decide_stock_request(note.stock_request, request.user, approve, request=request)
            messages.success(request, t("ekran.parca_talebi_onaylandi_teknisyene_bildir") if approve else t("ekran.parca_talebi_reddedildi"))
        elif note.kind == Notification.Kind.LEAVE and note.leave_id:
            decide_leave(note.leave, request.user, approve, request=request)
            messages.success(request, t("ekran.izin_talebi_onaylandi") if approve else t("ekran.izin_talebi_reddedildi"))
        else:
            messages.error(request, t("ekran.bu_bildirim_icin_onay_islemi"))
    except StockError as exc:
        messages.error(request, str(exc))
    if note.read_at is None:
        note.read_at = timezone.now()
        note.save(update_fields=["read_at"])
    return redirect("core:notifications_list")


@require_POST
@role_required(User.Role.ADMIN)
def notification_pref(request):
    field = request.POST.get("name", "")
    if field not in NotificationPreference.KIND_FIELDS.values():
        return JsonResponse({"ok": False}, status=400)
    pref, _ = NotificationPreference.objects.get_or_create(user=request.user)
    setattr(pref, field, request.POST.get("value") in ("1", "true", "on"))
    pref.save(update_fields=[field])
    return JsonResponse({"ok": True})


# --- Admin › Stok Depo ------------------------------------------------------------
def _week_start():
    now = timezone.localtime()
    return (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)


@role_required(User.Role.ADMIN)
def stock_list(request):
    parts = list(StockPart.objects.filter(is_active=True).order_by("id"))
    week_in = (StockMovement.objects.filter(part__is_active=True, movement_type=StockMovement.MovementType.IN,
                                            created_at__gte=_week_start()).aggregate(total=Sum("quantity"))["total"] or 0)
    return render(request, "core/stock_list.html", {
        "parts": parts, "part_count": len(parts), "critical_count": sum(1 for p in parts if p.is_critical),
        "week_in": week_in,
    })


@role_required(User.Role.ADMIN)
def stock_detail(request, pk):
    part = get_object_or_404(StockPart, pk=pk, is_active=True)
    form = StockEntryForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        qty = form.cleaned_data["quantity"]
        add_stock(part, qty, request.user, form.cleaned_data["note"], request=request)
        messages.success(request, t("ekran.icin_adet_stok_girisi_yapildi", name=part.name, qty=qty, quantity=part.quantity))
        return redirect("core:stock_detail", pk=part.pk)
    movements = list(part.movements.select_related("created_by", "device")[:100])
    return render(request, "core/stock_detail.html", {
        "part": part, "form": form, "movements": movements, "last_move": movements[0] if movements else None,
    })


@role_required(User.Role.ADMIN)
def stock_create(request):
    form = StockPartForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        part = StockPart.objects.create(code=data["code"], name=data["name"], critical_level=data["critical_level"],
                                        unit_price=data["unit_price"])
        if data["quantity"]:
            add_stock(part, data["quantity"], request.user, "Başlangıç stoğu", request=request)
        log_action(AuditLog.Action.CREATE, user=request.user, request=request, target=part,
                   description=f"Stok parçası eklendi: {part.code} - {part.name}")
        messages.success(request, t("ekran.stok_depoya_eklendi", name=part.name))
        return redirect("core:stock_list")
    return render(request, "core/stock_form.html", {"form": form, "is_edit": False, "part": None})


@role_required(User.Role.ADMIN)
def stock_edit(request, pk):
    part = get_object_or_404(StockPart, pk=pk, is_active=True)
    form = StockPartForm(request.POST or None, instance=part)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        part.code, part.name = data["code"], data["name"]
        part.critical_level, part.unit_price = data["critical_level"], data["unit_price"]
        part.save(update_fields=["code", "name", "critical_level", "unit_price", "updated_at"])
        adjust_stock(part, data["quantity"], request.user, request=request)
        log_action(AuditLog.Action.UPDATE, user=request.user, request=request, target=part,
                   description=f"Stok parçası güncellendi: {part.code} - {part.name}")
        messages.success(request, t("ekran.guncellendi", name=part.name))
        return redirect("core:stock_detail", pk=part.pk)
    return render(request, "core/stock_form.html", {"form": form, "is_edit": True, "part": part})


@require_POST
@role_required(User.Role.ADMIN)
def stock_delete(request, pk):
    part = get_object_or_404(StockPart, pk=pk, is_active=True)
    name = part.name
    if delete_or_archive(part, request.user, request=request) == "archived":
        messages.success(request, t("ekran.cihaz_talep_gecmisinde_kullanildigi_icin", name=name))
    else:
        messages.success(request, t("ekran.stok_depodan_silindi", name=name))
    return redirect("core:stock_list")


# --- Personel (admin + teknisyen) yönetimi -----------------------------------
STAFF_ROLES = (User.Role.ADMIN, User.Role.TECHNICIAN)


@role_required(User.Role.ADMIN)
def staff_list(request):
    """Personel Yönetimi: teknisyen tablosu (iş yükü, durum, izin) + izin takvimi."""
    return render(request, "core/staff_list.html", _staff_list_context())


def _staff_list_context():
    today = timezone.localdate()
    rows = technician_rows(today)
    return {"rows": rows, "leaves": leave_calendar(today), "technician_count": len(rows)}


def _leave_modal(request, form, person, leave):
    """«İzin ver» / «İzni düzenle» penceresi: Personel Yönetimi sayfasının üstünde açılır."""
    context = _staff_list_context()
    context.update({"form": form, "person": person, "leave": leave, "open_jobs": open_job_count(person),
                    "today_iso": timezone.localdate().isoformat()})
    return render(request, "core/staff_leave_form.html", context)


def _transfer_after_leave(request, form, person):
    target = form.cleaned_data.get("transfer_target")
    if target is None:
        return False
    moved, skipped = transfer_open_jobs(person, target, request.user, request=request)
    if moved:
        messages.success(request, t("ekran.acik_is_teknisyenine_aktarildi", moved=moved, display_name=target.display_name))
    if skipped:
        messages.warning(request, t("ekran.kayit_henuz_servise_ulasmadigi_icin", skipped=skipped))
    return True


def _technician_or_404(pk):
    return get_object_or_404(User, pk=pk, role=User.Role.TECHNICIAN)


def _editable_leave(pk):
    """Düzenlenebilir / iptal edilebilir izin: onaylı ve henüz bitmemiş."""
    leave = get_object_or_404(TechnicianLeave.objects.select_related("technician"), pk=pk,
                              status=TechnicianLeave.Status.APPROVED, technician__role=User.Role.TECHNICIAN)
    if leave.end_date < timezone.localdate():
        raise Http404
    return leave


@role_required(User.Role.ADMIN)
def staff_leave_create(request, pk):
    person = _technician_or_404(pk)
    if not person.is_active:
        messages.error(request, t("ekran.pasif_once_hesabi_aktiflestirin", display_name=person.display_name))
        return redirect("core:staff_list")
    form = LeaveForm(request.POST or None, technician=person, initial={"transfer_jobs": True})
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            leave = grant_leave(person, request.user, form.cleaned_data, request=request)
            transferred = _transfer_after_leave(request, form, person)
        messages.success(request, t("ekran.izin_tanimlandi", ad=person.display_name,
                                    izin_turu=leave.get_leave_type_display().lower(),
                                    baslangic=f"{leave.start_date:%d.%m.%Y}", bitis=f"{leave.end_date:%d.%m.%Y}"))
        jobs = open_job_count(person)
        if jobs and not transferred:
            messages.warning(request, t("ekran.adli_teknisyenin_acik_isi_var", display_name=person.display_name, jobs=jobs))
        return redirect("core:staff_list")
    return _leave_modal(request, form, person, None)


@role_required(User.Role.ADMIN)
def staff_leave_edit(request, pk):
    leave = _editable_leave(pk)
    person = leave.technician
    initial = {"leave_type": leave.leave_type, "start_date": leave.start_date, "end_date": leave.end_date,
               "description": leave.description}
    form = LeaveForm(request.POST or None, initial=initial, technician=person, exclude_pk=leave.pk)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            update_leave(leave, request.user, form.cleaned_data, request=request)
            _transfer_after_leave(request, form, person)
        messages.success(request, t("ekran.icin_izin_guncellendi", display_name=person.display_name))
        return redirect("core:staff_list")
    return _leave_modal(request, form, person, leave)


@require_POST
@role_required(User.Role.ADMIN)
def staff_leave_cancel(request, pk):
    leave = _editable_leave(pk)
    cancel_leave(leave, request.user, request=request)
    messages.success(request, t("ekran.izin_iptal_edildi", ad=leave.technician.display_name,
                                baslangic=f"{leave.start_date:%d.%m.%Y}", bitis=f"{leave.end_date:%d.%m.%Y}"))
    return redirect("core:staff_list")


@require_POST
@role_required(User.Role.ADMIN)
def staff_delete(request, pk):
    person = _technician_or_404(pk)
    name = person.display_name
    jobs = open_job_count(person)
    try:
        result = delete_or_archive_staff(person, request.user, request=request)
    except accounts.DirectoryError:
        messages.error(request, DIRECTORY_DOWN)
        return redirect("core:staff_list")
    if result == "deleted":
        messages.success(request, f"{name} silindi.")
    elif result == "archived":
        messages.success(request, t("ekran.gecmis_kayitlari_oldugu_icin_silinmek", name=name))
        if jobs:
            messages.warning(request, t("ekran.adli_teknisyenin_acik_isi_var_2", name=name, jobs=jobs))
    else:
        messages.info(request, t("ekran.gecmis_kayitlari_oldugu_icin_kalici", name=name))
    return redirect("core:staff_list")


@role_required(User.Role.ADMIN)
def staff_create(request):
    form = StaffCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        person = form.save(commit=False)  # role formdan gelir (admin / teknisyen)
        if person.role == User.Role.ADMIN:
            person.is_staff = True        # varsayılan admin gibi tam yetkili
            person.is_superuser = True
        try:
            sent = provision_user(person, created_by=request.user, request=request)
        except accounts.DirectoryConflict as exc:
            form.add_error({"mail": "email", "uid": "username"}.get(exc.field), str(exc))
            return render(request, "core/staff_form.html", {"form": form})
        except accounts.DirectoryError as exc:
            form.add_error(None, t("ekran.hesap_olusturulamadi", exc=exc))
            return render(request, "core/staff_form.html", {"form": form})
        label = person.get_role_display()
        if sent:
            messages.success(request, t("ekran.eklendi_giris_bilgileri_e_posta", display_name=person.display_name, label=label, email=person.email))
        else:
            messages.warning(request, t("ekran.eklendi_ancak_e_posta_gonderilemedi", display_name=person.display_name, label=label))
        return redirect("core:staff_list")
    return render(request, "core/staff_form.html", {"form": form})


@require_POST
@role_required(User.Role.ADMIN)
def staff_resend(request, pk):
    person = get_object_or_404(User, pk=pk, role__in=STAFF_ROLES)
    if person.pk == request.user.pk:
        messages.error(request, t("ekran.kendi_hesabiniz_icin_gecici_sifre"))
        return redirect("core:staff_list")
    try:
        sent = reset_credentials(person, by=request.user, request=request)
    except accounts.DirectoryError:
        messages.error(request, DIRECTORY_DOWN)
        return redirect("core:staff_list")
    if sent:
        messages.success(request, t("ekran.icin_yeni_gecici_sifre_e", display_name=person.display_name))
    else:
        messages.error(request, t("ekran.e_posta_gonderilemedi_e_posta"))
    return redirect("core:staff_list")


@require_POST
@role_required(User.Role.ADMIN)
def staff_toggle(request, pk):
    person = get_object_or_404(User, pk=pk, role__in=STAFF_ROLES)
    if person.pk == request.user.pk:
        messages.error(request, t("ekran.kendi_hesabinizi_pasiflestiremezsiniz"))
        return redirect("core:staff_list")
    person.is_active = not person.is_active
    person.save(update_fields=["is_active"])
    log_action(AuditLog.Action.UPDATE, user=request.user, request=request, target=person,
               description=f"Hesap {'aktifleştirildi' if person.is_active else 'pasifleştirildi'}: {person.username}")
    messages.success(request, t("ekran.hesap_aktif_yapildi", ad=person.display_name) if person.is_active
                     else t("ekran.hesap_pasif_yapildi", ad=person.display_name))
    return redirect("core:staff_list")


# --- Yasal sayfalar (giriş gerektirmez) -------------------------------------
def privacy(request):
    return render(request, "core/privacy.html")


def terms(request):
    return render(request, "core/terms.html")


# --- Müşteri yasal sayfaları (giriş gerektirmez) ------------------------------
def customer_privacy(request):
    return render(request, "core/customer_privacy.html")


def customer_terms(request):
    return render(request, "core/customer_terms.html")


# --- «Bize ulaşın» formu (üye olmadan) ve admin › Mesajlar ------------------------------------------------------
ANSWERED_LIST_LIMIT = 20  # Mesajlar › Cevaplandı sekmesinde listelenen en son cevaplanan mesaj sayısı


def contact(request):
    """Herkese açık iletişim formu. E-posta zorunlu, telefon isteğe bağlı; IP ve tarayıcı bilgisi hukuki iz olarak
    saklanır (bkz. core/contact.py). Başarılı gönderimden sonra aynı sayfaya «gönderildi» bilgisiyle döner."""
    form = ContactForm(request.POST or None, initial=_contact_initial(request))
    if request.method == "POST" and form.is_valid():
        if form.is_bot:  # bal küpü doldurulmuş: kaydetme, ama bota başarılı görün
            return redirect(f"{reverse('core:contact')}?gonderildi=1")
        if contact_flow.limit_asildi(get_client_ip(request), form.cleaned_data["email"]):
            form.add_error(None, t("iletisim.form.cok_fazla"))
        else:
            contact_flow.mesaj_kaydet(form, request)
            return redirect(f"{reverse('core:contact')}?gonderildi=1")
    return render(request, "core/contact.html", {"form": form, "sent": request.GET.get("gonderildi") == "1",
                                                 "consent_version": settings.CONTACT_CONSENT_VERSION,
                                                 "retention_days": settings.CONTACT_RETENTION_DAYS})


def _contact_initial(request):
    """Giriş yapmış müşterinin adı, e-postası ve telefonu formda hazır gelsin."""
    user = request.user
    if not (user.is_authenticated and user.role == User.Role.CUSTOMER):
        return {}
    return {"name": user.get_full_name(), "email": user.email, "phone": getattr(user, "phone", "") or ""}


@role_required(User.Role.ADMIN)
def admin_messages(request):
    """Admin › Mesajlar: «Bize ulaşın» formundan gelen mesajlar (varsayılan: cevap bekleyenler)."""
    contact_flow.gunluk_temizlik()  # saklama süresi dolanları günde bir kez siler (zamanlanmış görev gerekmez)
    S = ContactMessage.Status
    durum = request.GET.get("durum", S.NEW)
    if durum not in S.values and durum != "tum":
        durum = S.NEW
    q = request.GET.get("q", "").strip()[:100]
    qs = ContactMessage.objects.select_related("customer")
    if durum != "tum":
        qs = qs.filter(status=durum)
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(email__icontains=q) | Q(phone__icontains=q) | Q(message__icontains=q))
    # «Cevaplandı»: yalnızca en son cevap verilen ANSWERED_LIST_LIMIT mesaj (son cevaba göre). Eskiler SİLİNMEZ
    # (hukuki iz, saklama süresi boyunca durur); aramayla bulunur.
    kisaltildi = durum == S.ANSWERED and not q
    if durum == S.ANSWERED:
        qs = qs.annotate(son_cevap=Max("replies__sent_at")).order_by("-son_cevap", "-id")
        if kisaltildi:
            qs = qs[:ANSWERED_LIST_LIMIT]
    sayfa = Paginator(qs, 25).get_page(request.GET.get("sayfa"))
    for m in sayfa:
        yerel = timezone.localtime(m.created_at)
        m.date_label = f"{yerel.day} {ay_kisa(yerel.month)} {yerel.year} · {yerel:%H:%M}"
    sayilar = {s: ContactMessage.objects.filter(status=s).count() for s in S.values}
    return render(request, "core/admin_messages.html", {
        "page_obj": sayfa, "durum": durum, "q": q, "counts": sayilar, "total": sum(sayilar.values()),
        "status_choices": S.choices,
        "answered_limit": ANSWERED_LIST_LIMIT if kisaltildi and sayilar[S.ANSWERED] > ANSWERED_LIST_LIMIT else None,
    })


@role_required(User.Role.ADMIN)
def admin_message_detail(request, pk):
    """Mesajı okuma ve e-postayla cevaplama (hazır şablonlar + otomatik doldurulan yerler), ya da cevapsız kapatma."""
    mesaj = get_object_or_404(ContactMessage.objects.select_related("customer"), pk=pk)
    S = ContactMessage.Status
    if mesaj.read_at is None:
        mesaj.read_at = timezone.now()
        mesaj.save(update_fields=["read_at"])
    hata, metin, sablon = "", "", ""
    if request.method == "POST":
        islem = request.POST.get("islem")
        if islem == "kapat":
            mesaj.status = S.CLOSED
            mesaj.save(update_fields=["status"])
            messages.success(request, t("iletisim.admin.kapatildi"))
            return redirect("core:admin_messages")
        if islem == "yeniden_ac":
            mesaj.status = S.ANSWERED if mesaj.replies.exists() else S.NEW
            mesaj.save(update_fields=["status"])
            return redirect("core:admin_message_detail", pk=mesaj.pk)
        metin = request.POST.get("metin", "")[:5000]
        sablon = request.POST.get("sablon", "")
        if len(metin.strip()) < 10:
            hata = t("iletisim.admin.metin_kisa")
        else:
            try:
                contact_flow.cevap_gonder(mesaj, request.user, metin, sablon, request)
            except contact_flow.CevapGonderilemedi:
                hata = t("iletisim.admin.gonderilemedi")
            else:
                messages.success(request, t("iletisim.admin.gonderildi", eposta=mesaj.email))
                return redirect("core:admin_message_detail", pk=mesaj.pk)
    onerilen = contact_flow.onerilen_sablon(mesaj)
    hazir = contact_flow.hazir_cevaplar(mesaj, request.user)
    secili = sablon if sablon in contact_flow.SABLONLAR else onerilen  # bilinmeyen şablon adı sayfayı çökertmesin
    yerel = timezone.localtime(mesaj.created_at)
    return render(request, "core/admin_message_detail.html", {
        "m": mesaj, "date_label": f"{yerel.day} {ay_kisa(yerel.month)} {yerel.year} · {yerel:%H:%M}",
        "replies": list(mesaj.replies.all()), "templates": hazir, "suggested": onerilen,
        "placeholders": [(t(f"iletisim.yer_tutucu.{k}"), v)
                         for k, v in contact_flow.yer_tutucu_degerleri(mesaj, request.user).items()],
        "text": metin or next(h["metin"] for h in hazir if h["anahtar"] == secili),
        "selected": secili, "error": hata,
        "reply_language": contact_flow.gecerli_dil(mesaj.language) or "tr",
    })
