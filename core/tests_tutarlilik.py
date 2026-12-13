"""Tutarlılık düzeltmeleri: onarılamayan cihazın iadesi, teslim tarihi, bildirim/e-postaların alıcının dilinde
yazılması, giriş deneme sınırı ve ödeme sonrası parça talebi kilidi."""
from decimal import Decimal
from importlib import import_module

from django.apps import apps
from django.conf import settings
from django.core import mail
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core import approvals, cargo, payments
from core.i18n import CEREZ
from core.models import (AuditLog, Device, DeviceStatusHistory, Notification, PartRequest, StockPart, User)
from core.stock import StockError
from core.tests_raporlar import tech

S = Device.Status


class _Base(TestCase):
    def setUp(self):
        self.admin = User.objects.get(username="admin")
        self.tech = tech("ali.kaya", "Ali", "Kaya")
        self.customer = User.objects.create_user("ayse@example.com", "ayse@example.com", "Pass#12345",
                                                 role=User.Role.CUSTOMER, is_temporary_password=False)

    def dev(self, status, cargo_=False, **kw):
        kw.setdefault("technician", self.tech)
        if cargo_:
            kw["delivery_method"] = Device.DeliveryMethod.CARGO
        return Device.objects.create(customer=self.customer, customer_name="Ayşe Yılmaz", brand="HP", model="15s",
                                     issue_description="Ekran kırık", status=status, **kw)

    def tech_update(self, device, **data):
        self.client.force_login(self.tech)
        return self.client.post(reverse("core:technician_device_action", args=[device.tracking_id]),
                                {"action": "update", **data}, follow=True)


class UnrepairableReturnTests(_Base):
    def test_free_unrepairable_cargo_device_is_shipped_back(self):
        d = self.dev(S.REPAIRING, cargo_=True)
        self.tech_update(d, status=S.UNREPAIRABLE, labor_cost="")
        d.refresh_from_db()
        self.assertEqual(d.status, S.UNREPAIRABLE)
        self.assertTrue(Notification.objects.filter(recipient=self.customer, title="Cihazınız onarılamadı",
                                                    body__contains="ücretsiz olarak geri kargolanacak").exists())
        queue = self.client.get(reverse("core:technician_cargo"))
        self.assertIn(d, queue.context["paid_devices"])                 # ücretsiz iade: gönderilebilir
        self.assertContains(queue, "Ücretsiz iade")
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("core:technician_cargo_ship", args=[d.tracking_id]),
                             {"cargo_company": "Yurtiçi Kargo", "cargo_tracking_code": "YK1"})
        d.refresh_from_db()
        self.assertEqual(d.status, S.RETURN_SHIPPING)
        shipped = next(m for m in mail.outbox if "kargoya verildi" in m.subject)
        self.assertIn("onarılamadı ve size geri kargoya verildi", shipped.body)
        self.assertNotIn("onarımı tamamlandı", shipped.body)

    def test_unrepairable_with_inspection_fee_waits_for_payment(self):
        d = self.dev(S.DIAGNOSING, cargo_=True)
        self.tech_update(d, status=S.UNREPAIRABLE, labor_cost="300")
        d.refresh_from_db()
        self.assertEqual((d.status, d.total_cost), (S.UNREPAIRABLE, Decimal("300")))
        note = Notification.objects.get(recipient=self.customer, title="Cihazınız onarılamadı")
        self.assertIn("İnceleme ücreti: 300,00 ₺", note.body)
        self.assertEqual(note.url, reverse("core:customer_payment", args=[d.tracking_id]))
        self.assertEqual(payments.payment_block_reason(d), "")             # online ödeme açık
        queue = self.client.get(reverse("core:technician_cargo"))
        self.assertIn(d, queue.context["unpaid_devices"])
        self.assertContains(queue, "inceleme ücreti bekleniyor")
        self.client.post(reverse("core:technician_cargo_ship", args=[d.tracking_id]),
                         {"cargo_company": "Yurtiçi Kargo"})
        d.refresh_from_db()
        self.assertEqual(d.status, S.UNREPAIRABLE)                        # ödeme alınmadan gönderilmez

    def test_estimated_cost_is_not_charged_for_unrepairable(self):
        d = self.dev(S.UNREPAIRABLE, cargo_=True, estimated_cost=Decimal("2000"))
        self.assertEqual(payments.payable_amount(d), Decimal("0"))
        self.assertFalse(payments.needs_payment(d))

    def test_walk_in_unrepairable_device_can_be_handed_over(self):
        d = self.dev(S.UNREPAIRABLE)
        self.client.force_login(self.admin)
        page = self.client.get(reverse("core:admin_device_detail", args=[d.pk]))
        self.assertContains(page, 'id="handover-form"')
        cargo.admin_hand_over(d, self.admin)
        d.refresh_from_db()
        self.assertEqual(d.status, S.DELIVERED)

    def test_customer_sees_return_text(self):
        d = self.dev(S.UNREPAIRABLE)
        self.client.force_login(self.customer)
        page = self.client.get(reverse("core:customer_device_lookup"), {"kod": d.tracking_id})
        self.assertContains(page, "size iade edilecek")


class DeliveredAtTests(_Base):
    def test_cargo_confirmation_sets_delivered_at(self):
        d = self.dev(S.RETURN_SHIPPING, cargo_=True, return_cargo_code="GKR-1")
        cargo.confirm_delivery(d, actor=self.customer)
        d.refresh_from_db()
        self.assertIsNotNone(d.delivered_at)
        self.assertEqual(d.delivered_at, d.return_received_at)

    def test_backfill_migration_fills_old_records(self):
        moment = timezone.now() - timezone.timedelta(days=3)
        confirmed = self.dev(S.DELIVERED, cargo_=True, return_received_at=moment)
        by_history = self.dev(S.DELIVERED)
        DeviceStatusHistory.objects.filter(device=by_history).update(created_at=moment)
        Device.objects.filter(pk__in=[confirmed.pk, by_history.pk]).update(delivered_at=None)
        import_module("core.migrations.0017_delivered_at_backfill").doldur(apps, None)
        confirmed.refresh_from_db()
        by_history.refresh_from_db()
        self.assertEqual(confirmed.delivered_at, moment)
        self.assertEqual(by_history.delivered_at, moment)


class NotificationLanguageTests(_Base):
    def test_english_customer_gets_english_notification_and_email(self):
        self.customer.language = "en"
        self.customer.save(update_fields=["language"])
        d = self.dev(S.DIAGNOSING)
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            d.status = S.REPAIRING
            d.save()
        self.assertTrue(Notification.objects.filter(recipient=self.customer, title="Your device is being repaired").exists())
        message = mail.outbox[-1]
        self.assertIn("Your device is being repaired", message.subject)
        self.assertTrue(message.body.startswith("Hello "))
        self.assertIn("New status: In repair", message.body)
        self.assertNotIn("Merhaba", message.body)

    def test_turkish_and_english_staff_get_their_own_language(self):
        self.tech.language = "en"
        self.tech.save(update_fields=["language"])
        d = self.dev(S.READY, labor_cost=Decimal("1250.50"))
        Notification.objects.all().delete()
        payments.record_manual_payment(d, self.admin, "1250,50", "cash")
        self.assertEqual(Notification.objects.get(recipient=self.tech).title, "Payment received")
        self.assertIn("Payment of 1.250,50 ₺ received", Notification.objects.get(recipient=self.tech).body)
        self.assertEqual(Notification.objects.get(recipient=self.admin, title="Ödeme alındı").body,
                         f"{d.tracking_id} · HP 15s için 1.250,50 ₺ ödeme alındı.")

    def test_payment_notice_found_in_any_language(self):
        self.admin.language = "en"
        self.admin.save(update_fields=["language"])
        d = self.dev(S.READY, cargo_=True, labor_cost=Decimal("900"))
        payments.record_manual_payment(d, self.admin, "900", "cash")
        self.client.force_login(self.admin)
        page = self.client.get(reverse("core:admin_cargo_devices"))
        self.assertIsNotNone(page.context["notice"])

    def test_estimated_cost_change_keeps_decimals(self):
        d = self.dev(S.DIAGNOSING)
        d.estimated_cost = Decimal("1250.50")
        d.save()
        self.assertIn("Tahmini ücret: 1.250,50 ₺",
                      Notification.objects.filter(recipient=self.customer).latest("id").body)

    def test_language_choice_is_saved_on_account(self):
        self.client.force_login(self.customer)
        self.client.get(reverse("core:dil_degistir", args=["en"]))
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.language, "en")

    def test_login_with_language_cookie_saves_language(self):
        self.client.cookies[CEREZ] = "en"
        self.client.post(reverse("core:customer_login"), {"username": "ayse@example.com", "password": "Pass#12345"})
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.language, "en")


class LoginThrottleTests(_Base):
    def _customer_login(self, password, email="ayse@example.com"):
        return self.client.post(reverse("core:customer_login"), {"username": email, "password": password})

    def test_account_locked_after_failed_attempts(self):
        for _ in range(5):
            self.assertEqual(self._customer_login("yanlis").status_code, 200)
        page = self._customer_login("Pass#12345")                        # doğru şifre de geçici olarak reddedilir
        self.assertContains(page, "Çok fazla hatalı giriş denemesi")
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(AuditLog.objects.filter(action=AuditLog.Action.LOGIN_FAILED).count(), 5)

    def test_old_failures_do_not_count(self):
        for _ in range(5):
            self._customer_login("yanlis")
        AuditLog.objects.filter(action=AuditLog.Action.LOGIN_FAILED).update(
            created_at=timezone.now() - timezone.timedelta(minutes=16))
        response = self._customer_login("Pass#12345")
        self.assertEqual(response.status_code, 302)

    def test_staff_login_is_limited_per_ip(self):
        with self.settings(LOGIN_MAX_FAILED_PER_IP=3):
            for i in range(3):
                self.client.post(reverse("core:login"), {"username": f"yok{i}@example.com", "password": "x"})
            page = self.client.post(reverse("core:login"), {"username": "admin", "password": settings.DEFAULT_ADMIN_PASSWORD})
        self.assertContains(page, "Çok fazla hatalı giriş denemesi")


class PartRequestPaidLockTests(_Base):
    def test_part_request_cannot_be_approved_after_payment(self):
        d = self.dev(S.REPAIRING, labor_cost=Decimal("500"), is_paid=True)
        part = StockPart.objects.create(name="Fan", code="FAN1", quantity=5, unit_price=Decimal("250"))
        pr = PartRequest.objects.create(technician=self.tech, device=d, part=part, quantity=1)
        with self.assertRaises(StockError):
            approvals.decide_part_request(pr, self.admin, approve=True)
        part.refresh_from_db()
        self.assertEqual(part.quantity, 5)
        approvals.decide_part_request(pr, self.admin, approve=False)     # reddetmek serbest


class UnrepairableLabelTests(_Base):
    def test_payment_page_says_unrepairable_and_inspection_fee(self):
        d = self.dev(S.UNREPAIRABLE, cargo_=True, labor_cost=Decimal("300"))
        self.client.force_login(self.customer)
        page = self.client.get(reverse("core:customer_payment", args=[d.tracking_id]))
        self.assertContains(page, "Cihaz onarılamadı")
        self.assertContains(page, "İnceleme ücreti:")
        self.assertNotContains(page, "Onaylanan servis bedeli")

    def test_ready_payment_page_unchanged(self):
        d = self.dev(S.READY, cargo_=True, labor_cost=Decimal("300"))
        self.client.force_login(self.customer)
        page = self.client.get(reverse("core:customer_payment", args=[d.tracking_id]))
        self.assertContains(page, "Onarım tamamlandı")
        self.assertContains(page, "Onaylanan servis bedeli")

    def test_admin_cargo_queue_labels(self):
        free = self.dev(S.UNREPAIRABLE, cargo_=True, estimated_cost=Decimal("2000"))
        waiting = self.dev(S.UNREPAIRABLE, cargo_=True, labor_cost=Decimal("300"))
        self.client.force_login(self.admin)
        page = self.client.get(reverse("core:admin_cargo_devices"))
        self.assertIn(free, page.context["devices"])
        self.assertIn(waiting, page.context["unpaid_devices"])
        html = page.content.decode()
        self.assertIn("Ücretsiz iade", html)
        self.assertIn("Onarılamadı · iade", html)
        self.assertNotIn("2.000", html)                                    # tahmini ücret gösterilmez
        self.assertIn("Müşteriye gönderilecek", html)


class ManualPaymentUndoLockTests(_Base):
    def test_undo_blocked_after_delivery(self):
        d = self.dev(S.READY, labor_cost=Decimal("900"))
        payment = payments.record_manual_payment(d, self.admin, "900", "cash")
        cargo.admin_hand_over(d, self.admin)
        with self.assertRaises(payments.PaymentError):
            payments.cancel_manual_payment(payment, self.admin)
        d.refresh_from_db()
        self.assertTrue(d.is_paid)
        self.client.force_login(self.admin)
        page = self.client.get(reverse("core:admin_device_detail", args=[d.pk]))
        self.assertContains(page, "Elden ödeme alındı")
        self.assertNotContains(page, 'value="manual_payment_cancel"')

    def test_undo_still_possible_before_delivery(self):
        d = self.dev(S.READY, labor_cost=Decimal("900"))
        payment = payments.record_manual_payment(d, self.admin, "900", "cash")
        payments.cancel_manual_payment(payment, self.admin)
        d.refresh_from_db()
        self.assertFalse(d.is_paid)


class StaffFormTitleTests(_Base):
    def test_staff_form_title_matches_button(self):
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("core:staff_list")), "Yeni personel")
        page = self.client.get(reverse("core:staff_create"))
        self.assertContains(page, "Yeni Personel")
        self.assertNotContains(page, "Yeni Kullanıcı")
