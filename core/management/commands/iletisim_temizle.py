"""Saklama süresi dolan «Bize ulaşın» mesajlarını (IP ve tarayıcı bilgisi, cevaplar dahil) siler.

    python manage.py iletisim_temizle            # settings.CONTACT_RETENTION_DAYS (varsayılan 730 gün)
    python manage.py iletisim_temizle --gun 365  # farklı süre
    python manage.py iletisim_temizle --deneme   # silmeden kaç mesaj silineceğini gösterir

Kişisel veriler işleme amacı için gereken süreden uzun tutulmamalıdır (KVKK m.4, m.7). Aynı temizlik, admin
Mesajlar sayfasını açtığında günde bir kez kendiliğinden de yapılır (core/contact.py · gunluk_temizlik); bu komut
elle çalıştırmak ya da istenirse ayrıca zamanlanmış görev kurmak içindir.
"""
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from core.contact import eski_mesajlari_sil
from core.models import ContactMessage


class Command(BaseCommand):
    help = "Saklama süresi dolan iletişim mesajlarını siler."

    def add_arguments(self, parser):
        parser.add_argument("--gun", type=int, default=None, help="Kaç günden eski mesajlar silinsin")
        parser.add_argument("--deneme", action="store_true", help="Silmeden yalnızca sayıyı göster")

    def handle(self, *args, gun=None, deneme=False, **options):
        gun = gun if gun is not None else settings.CONTACT_RETENTION_DAYS
        eski = ContactMessage.objects.filter(created_at__lt=timezone.now() - timedelta(days=gun))
        sayi = eski.count()
        if deneme:
            self.stdout.write(f"{gun} günden eski {sayi} mesaj silinecek (deneme: hiçbir şey silinmedi).")
            return
        sayi = eski_mesajlari_sil(gun)  # cevaplar (ContactReply) CASCADE ile birlikte silinir
        self.stdout.write(self.style.SUCCESS(f"{gun} günden eski {sayi} mesaj silindi."))
