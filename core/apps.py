from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "core"
    verbose_name = "FIXLAB Çekirdek"

    def ready(self):
        from . import signals  # noqa: F401
        self._anonim_modelini_on_yukle()

    @staticmethod
    def _anonim_modelini_on_yukle():
        """NER modelini site açılırken arka planda yükler; ilk yapay zekâ mesajı ~15 sn beklemesin.
        migrate/test gibi komutlarda ve runserver'ın izleyici (reloader) sürecinde yüklenmez."""
        import os
        import sys
        import threading

        from django.conf import settings

        if not getattr(settings, "AI_ENABLED", False):
            return
        komut = sys.argv[1] if len(sys.argv) > 1 else ""
        if sys.argv and sys.argv[0].endswith("manage.py"):
            if komut != "runserver":
                return
            if os.environ.get("RUN_MAIN") != "true" and "--noreload" not in sys.argv:
                return

        def yukle():
            from .anonymize_ai import ner_kullanilabilir
            ner_kullanilabilir()

        threading.Thread(target=yukle, name="anonim-ner-yukle", daemon=True).start()
