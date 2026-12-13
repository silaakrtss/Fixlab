"""Bekleyen kayıt hatırlatması (core/reminders.py): 3 gün aynı aşamada bekleyen kayıtta müşteriye e-posta + bildirim,
yöneticilere ve teknisyene bildirim; her bekleme için yalnızca bir kez."""
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from unittest import mock

from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from core import reminders
from core.models import (Device, DeviceApproval, DeviceStatusHistory, ManualPayment, Notification, StaleReminder,
                         User)
from core.tests_raporlar import tech

S = Device.Status


def ago(days):
    return timezone.now() - timedelta(days=days)


class _Base(TestCase):
    def setUp(self):
        self.admin = User.objects.get(username="admin")
        self.tech = tech("ali.kaya", "Ali", "Kaya")
        self.customer = User.objects.create_user("ayse@example.com", "ayse@example.com", "Pass#12345",
                                                 role=User.Role.CUSTOMER, is_temporary_password=False,
                                                 first_name="Ayşe")

    def dev(self, status, days, cargo_=False, **kw):
        kw.setdefault("technician", self.tech)
        kw.setdefault("customer", self.customer)
        if cargo_:
            kw["delivery_method"] = Device.DeliveryMethod.CARGO
        d = Device.objects.create(customer_name="Ayşe Yılmaz", brand="HP", model="15s",
                                  issue_description="Ekran kırık", status=status, received_at=ago(days + 1), **kw)
        DeviceStatusHistory.objects.filter(device=d).update(created_at=ago(days))
        Notification.objects.all().delete()  # kayıt oluşturma bildirimleri: yalnızca hatırlatmaları sayalım
        return d

    def customer_notes(self):
        return Notification.objects.filter(recipient=self.customer)

    def staff_notes(self, user):
        return Notification.objects.filter(recipient=user, kind=Notification.Kind.DELAY)


class ApprovalReminderTests(_Base):
    def approval(self, days):
        d = self.dev(S.WAITING_APPROVAL, days)
        a = DeviceApproval.objects.create(device=d, message="Ekran değişecek, 2.500 ₺", requested_by=self.tech,
                                          requested_at=ago(days))
        return d, a

    def test_after_three_days_customer_and_staff_are_reminded_once(self):
        d, _ = self.approval(4)
        mail.outbox.clear()
        sent = reminders.gonder()
        self.assertEqual([(b.device, b.kind) for b in sent], [(d, StaleReminder.Kind.APPROVAL)])

        note = self.customer_notes().get()
        self.assertEqual(note.title, "Hatırlatma: onayınız bekleniyor")
        self.assertIn("4 gündür onayınızı bekliyoruz", note.body)
        self.assertTrue(note.url.endswith("#onay"))

        self.assertEqual(len(mail.outbox), 1)
        m = mail.outbox[0]
        self.assertEqual(m.to, ["ayse@example.com"])
        self.assertIn("Hatırlatma: onayınız bekleniyor", m.subject)
        self.assertIn("kaydınızla ilgili hatırlatma", m.body)
        self.assertIn("/onarim-onayi/", m.body)          # oturum gerektirmeyen onay bağlantısı
        self.assertIn("Durum: ", m.body)
        self.assertNotIn("Yeni durum", m.body)

        for user in (self.admin, self.tech):
            staff = self.staff_notes(user).get()
            self.assertEqual(staff.title, "Müşteri onayı gecikiyor")
            self.assertIn("4 gündür bu aşamada bekliyor", staff.body)
            self.assertIn("Müşteriye hatırlatma gönderildi", staff.body)

        # Tekrar çalışınca aynı bekleme için bir daha gönderilmez
        mail.outbox.clear()
        self.assertEqual(reminders.gonder(), [])
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(self.customer_notes().count(), 1)

    def test_not_before_three_days(self):
        self.approval(2)
        self.assertEqual(reminders.gonder(), [])
        self.assertFalse(Notification.objects.exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_decided_approval_is_not_reminded(self):
        _, a = self.approval(5)
        a.status = DeviceApproval.Status.APPROVED
        a.save()
        self.assertEqual(reminders.gonder(), [])

    def test_new_approval_round_is_reminded_again(self):
        d, a = self.approval(6)
        reminders.gonder()
        a.status = DeviceApproval.Status.REJECTED
        a.save()
        DeviceApproval.objects.create(device=d, message="Yeni teklif: 2.000 ₺", requested_by=self.tech,
                                      requested_at=ago(3))
        self.assertEqual(len(reminders.gonder()), 1)
        self.assertEqual(StaleReminder.objects.filter(device=d).count(), 2)

    def test_abandoned_records_are_skipped(self):
        self.approval(45)  # STALE_REMINDER_MAX_AGE_DAYS (30) gününden eski
        self.assertEqual(reminders.gonder(), [])

    def test_english_customer_gets_english_reminder(self):
        self.customer.language = "en"
        self.customer.save()
        self.approval(4)
        reminders.gonder()
        self.assertEqual(self.customer_notes().get().title, "Reminder: your approval is pending")
        self.assertIn("A reminder about your service record", mail.outbox[0].body)
        self.assertEqual(self.staff_notes(self.admin).get().title, "Müşteri onayı gecikiyor")


class PaymentReminderTests(_Base):
    def test_unpaid_cargo_device_gets_payment_link(self):
        d = self.dev(S.READY, 3, cargo_=True, labor_cost=Decimal("1500"))
        reminders.gonder()
        note = self.customer_notes().get()
        self.assertEqual(note.title, "Hatırlatma: ödemeniz bekleniyor")
        self.assertIn("Tutar: 1.500 ₺", note.body)
        self.assertIn("Online ödeme", note.body)
        self.assertIn(f"/musteri/cihaz/{d.tracking_id}/odeme/", note.url)
        self.assertIn("Ödeme yap", mail.outbox[0].body)
        self.assertEqual(self.staff_notes(self.tech).get().title, "Ödeme gecikiyor")

    def test_walk_in_device_is_told_to_pay_at_service(self):
        self.dev(S.READY, 4, labor_cost=Decimal("800"))
        reminders.gonder()
        self.assertIn("Serviste ödeme yapıp", self.customer_notes().get().body)

    def test_guest_customer_gets_email_only(self):
        self.dev(S.READY, 4, customer=None, customer_email="misafir@example.com", labor_cost=Decimal("800"))
        reminders.gonder()
        self.assertEqual(mail.outbox[0].to, ["misafir@example.com"])
        self.assertFalse(self.customer_notes().exists())
        self.assertIn("Müşteriye hatırlatma gönderildi", self.staff_notes(self.admin).get().body)

    def test_unrepairable_with_fee_is_reminded(self):
        self.dev(S.UNREPAIRABLE, 4, cargo_=True, labor_cost=Decimal("250"))
        reminders.gonder()
        self.assertIn("Tutar: 250 ₺", self.customer_notes().get().body)


class ShippingAndPickupReminderTests(_Base):
    def test_paid_cargo_device_not_shipped_warns_staff_only(self):
        d = self.dev(S.READY, 6, cargo_=True, labor_cost=Decimal("500"), is_paid=True)
        ManualPayment.objects.create(device=d, amount=Decimal("500"), received_by=self.admin, received_at=ago(4))
        reminders.gonder()
        self.assertFalse(self.customer_notes().exists())
        self.assertEqual(len(mail.outbox), 0)
        admin_note = self.staff_notes(self.admin).get()
        self.assertEqual(admin_note.title, "Geri kargo gecikiyor")
        self.assertIn("4 gündür", admin_note.body)                 # ödeme anından itibaren sayılır
        self.assertNotIn("Müşteriye hatırlatma", admin_note.body)
        self.assertEqual(admin_note.url, "/panel/cihazlar/kargolanacaklar/")
        self.assertEqual(self.staff_notes(self.tech).get().url, "/teknisyen/kargolanacaklar/")

    def test_recent_payment_restarts_the_wait(self):
        d = self.dev(S.READY, 6, cargo_=True, labor_cost=Decimal("500"), is_paid=True)
        ManualPayment.objects.create(device=d, amount=Decimal("500"), received_by=self.admin, received_at=ago(1))
        self.assertEqual(reminders.gonder(), [])

    def test_free_unrepairable_return_counts_as_shipping(self):
        self.dev(S.UNREPAIRABLE, 4, cargo_=True)
        reminders.gonder()
        self.assertEqual(self.staff_notes(self.admin).get().title, "Geri kargo gecikiyor")

    def test_walk_in_ready_device_not_picked_up(self):
        self.dev(S.READY, 5, labor_cost=Decimal("500"), is_paid=True)
        reminders.gonder()
        self.assertEqual(self.customer_notes().get().title, "Hatırlatma: cihazınız teslim alınmayı bekliyor")
        self.assertEqual(self.staff_notes(self.admin).get().title, "Cihaz teslim alınmadı")
        self.assertEqual(len(mail.outbox), 1)


class ArrivalReminderTests(_Base):
    def test_cargo_pre_registration_not_sent(self):
        d = self.dev(S.PRE_REGISTERED, 4, cargo_=True, technician=None)
        reminders.gonder()
        note = self.customer_notes().get()
        self.assertEqual(note.title, "Hatırlatma: cihazınız henüz bize ulaşmadı")
        self.assertIn("henüz kargoya verilmedi", note.body)
        self.assertIn(f"/musteri/cihaz/{d.tracking_id}/kargo/", note.url)
        self.assertEqual(self.staff_notes(self.admin).get().title, "Cihaz servise ulaşmadı")

    def test_walk_in_pre_registration_not_brought(self):
        self.dev(S.PRE_REGISTERED, 4, technician=None)
        reminders.gonder()
        self.assertIn("henüz servise getirilmedi", self.customer_notes().get().body)

    def test_devices_at_service_or_finished_are_ignored(self):
        for status in (S.REPAIRING, S.IN_TRANSIT, S.DELIVERED, S.CANCELLED, S.RETURN_SHIPPING):
            self.dev(status, 10)
        self.assertEqual(reminders.gonder(), [])


class TriggerTests(_Base):
    def test_dry_run_command_lists_without_sending(self):
        d = self.dev(S.READY, 4, labor_cost=Decimal("100"))
        out = StringIO()
        call_command("hatirlatma_gonder", "--deneme", stdout=out)
        self.assertIn(d.tracking_id, out.getvalue())
        self.assertIn("1 kayda", out.getvalue())
        self.assertFalse(StaleReminder.objects.exists())
        self.assertEqual(len(mail.outbox), 0)

        call_command("hatirlatma_gonder", stdout=StringIO())
        self.assertEqual(StaleReminder.objects.count(), 1)
        out = StringIO()
        call_command("hatirlatma_gonder", "--deneme", stdout=out)
        self.assertIn("0 kayda", out.getvalue())

    def test_hourly_check_runs_once_per_hour(self):
        cache.clear()
        with mock.patch("core.reminders.threading.Thread") as thread:
            self.assertTrue(reminders.saatlik_kontrol())
            self.assertFalse(reminders.saatlik_kontrol())
        thread.return_value.start.assert_called_once()

    def test_middleware_is_off_in_tests_and_on_when_enabled(self):
        with mock.patch("core.reminders.saatlik_kontrol") as check:
            self.client.get("/")
            check.assert_not_called()
            with override_settings(STALE_REMINDER_AUTO=True):
                self.client.get("/")
            check.assert_called_once()
