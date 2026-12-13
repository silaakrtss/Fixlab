"""Uzun süre aynı aşamada bekleyen kayıtlar için hatırlatma gönderir (core/reminders.py).

    python manage.py hatirlatma_gonder            # zamanı gelenlere gönderir
    python manage.py hatirlatma_gonder --deneme   # göndermeden kimlere gideceğini listeler

Aynı kontrol, site kullanılırken saatte en fazla bir kez arka planda kendiliğinden yapılır (STALE_REMINDER_AUTO);
bu komut elle çalıştırmak ya da istenirse ayrıca zamanlanmış görev kurmak içindir. Daha önce hatırlatılan bekleme
tekrar hatırlatılmaz.
"""
from django.conf import settings
from django.core.management.base import BaseCommand

from core.models import StaleReminder
from core.reminders import bekleyenler, gonder


class Command(BaseCommand):
    help = "Bekleyen kayıtlar için müşteriye ve personele hatırlatma gönderir."

    def add_arguments(self, parser):
        parser.add_argument("--deneme", action="store_true", help="Göndermeden yalnızca listele")

    def handle(self, *args, deneme=False, **options):
        gun = settings.STALE_REMINDER_DAYS
        if deneme:
            liste = [b for b in bekleyenler()
                     if not StaleReminder.objects.filter(device=b.device, kind=b.kind, since=b.since).exists()]
            for b in liste:
                self.stdout.write(f"{b.device.tracking_id} · {StaleReminder.Kind(b.kind).label} · {b.gun} gün")
            self.stdout.write(f"{gun}+ gündür bekleyen {len(liste)} kayda hatırlatma gidecek (deneme: hiçbir şey gönderilmedi).")
            return
        gonderilen = gonder()
        self.stdout.write(self.style.SUCCESS(f"{len(gonderilen)} kayıt için hatırlatma gönderildi."))
