from django.conf import settings
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import translation

from . import i18n


class DilMiddleware:
    """Kullanıcının seçtiği dili (fixlab_dil çerezi; yoksa Türkçe) bu istek için etkinleştirir.
    Django'nun kendi metinleri (ör. form doğrulama hataları) de aynı dilde gelir."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        dil = i18n.istekten_dil(request)
        translation.activate(dil)
        request.LANGUAGE_CODE = dil
        try:
            response = self.get_response(request)
        finally:
            translation.deactivate()
        response.headers.setdefault("Content-Language", dil)
        return response


class HatirlatmaMiddleware:
    """Site kullanılırken bekleyen kayıt hatırlatmalarını saatte en fazla bir kez arka planda kontrol eder.
    Zamanlanmış görev kurmaya gerek kalmaz; istek beklemez, hata sayfayı bozmaz (core/reminders.py)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if settings.STALE_REMINDER_AUTO and not request.path.startswith("/" + settings.STATIC_URL.lstrip("/")):
            from .reminders import saatlik_kontrol
            saatlik_kontrol()
        return self.get_response(request)


class ForcePasswordChangeMiddleware:
    """Geçici şifreli kullanıcı, kalıcı şifresini belirlemeden hiçbir sayfaya giremez."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated and user.is_temporary_password:
            allowed = {reverse("core:force_password_change"), reverse("core:logout"),
                       reverse("core:privacy"), reverse("core:terms")}
            # Dil değiştirme (/dil/<kod>/) da serbest: şifre değiştirme ekranı seçilen dilde görünebilsin.
            if (request.path not in allowed and not request.path.startswith("/" + settings.STATIC_URL.lstrip("/"))
                    and not request.path.startswith("/dil/")):
                return redirect("core:force_password_change")
        return self.get_response(request)
