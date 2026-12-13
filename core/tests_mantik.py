"""Mantık hatası düzeltmeleri: ödeme sonrası ücret/parça kilidi, elden ödeme tutarı, online ödemede tutar değişimi,
ek dosya erişimi ve elden teslim cihazların «Teslim edildi» akışı."""
import shutil
import tempfile
from decimal import Decimal

from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from core import cargo, payments
from core.models import (DeviceAttachment, DevicePartUsage, DeviceStatusHistory, Device, Notification, PaymentAttempt,
                         StockPart, User)
from core.tests_raporlar import tech

S = Device.Status


class _Base(TestCase):
    def setUp(self):
        self.admin = User.objects.get(username="admin")
        self.tech = tech("ali.kaya", "Ali", "Kaya")
        self.customer = User.objects.create_user("ayse@example.com", "ayse@example.com", "Pass#12345",
                                                 role=User.Role.CUSTOMER, is_temporary_password=False)

    def dev(self, status, **kw):
        kw.setdefault("technician", self.tech)
        return Device.objects.create(customer=self.customer, customer_name="Ayşe Yılmaz", brand="HP", model="15s",
                                     issue_description="Ekran kırık", status=status, **kw)

    def tech_action(self, device, **data):
        self.client.force_login(self.tech)
        return self.client.post(reverse("core:technician_device_action", args=[device.tracking_id]), data, follow=True)


class PaidFeeLockTests(_Base):
    def test_paid_device_can_go_back_to_ready_without_fee(self):
        d = self.dev(S.READY, labor_cost=Decimal("1000"), is_paid=True)
        self.tech_action(d, action="update", status=S.REPAIRING)
        d.refresh_from_db()
        self.assertEqual(d.status, S.REPAIRING)
        self.tech_action(d, action="update", status=S.READY, labor_cost="")
        d.refresh_from_db()
        self.assertEqual(d.status, S.READY)
        self.assertEqual(d.total_cost, Decimal("1000"))   # ücret değişmedi

    def test_early_manual_payment_does_not_block_ready(self):
        d = self.dev(S.REPAIRING)
        payments.record_manual_payment(d, self.admin, "800", "cash")
        self.tech_action(d, action="update", status=S.READY)
        d.refresh_from_db()
        self.assertEqual(d.status, S.READY)

    def test_paid_device_shows_fee_lock_hint(self):
        d = self.dev(S.READY, labor_cost=Decimal("1000"), is_paid=True)
        self.client.force_login(self.tech)
        page = self.client.get(reverse("core:technician_device", args=[d.tracking_id]))
        self.assertContains(page, "onarım ücreti kilitlendi")
        self.assertNotContains(page, 'id="tdx-fee"')

    def test_unpaid_ready_still_requires_fee(self):
        d = self.dev(S.REPAIRING)
        self.tech_action(d, action="update", status=S.READY, labor_cost="")
        d.refresh_from_db()
        self.assertEqual(d.status, S.REPAIRING)


class PaidPartLockTests(_Base):
    def setUp(self):
        super().setUp()
        self.part = StockPart.objects.create(name="Fan", code="FAN1", quantity=5, unit_price=Decimal("250"))

    def test_part_cannot_be_added_after_payment(self):
        d = self.dev(S.READY, labor_cost=Decimal("1000"), is_paid=True)
        response = self.tech_action(d, action="use_part", part=str(self.part.pk), quantity="1")
        self.assertContains(response, "Ödemesi alınmış kayda parça eklenemez")
        d.refresh_from_db()
        self.part.refresh_from_db()
        self.assertEqual((d.total_cost, self.part.quantity), (Decimal("1000"), 5))   # stok da düşmedi
        self.assertFalse(DevicePartUsage.objects.exists())
        self.assertContains(response, "artık parça eklenemez")
        self.assertNotContains(response, 'id="tdx-part"')

    def test_service_function_blocks_too(self):
        d = self.dev(S.REPAIRING, is_paid=True)
        with self.assertRaises(cargo.CargoError):
            cargo.technician_use_part(d, self.tech, self.part, 1)

    def test_unpaid_device_can_use_part(self):
        d = self.dev(S.REPAIRING, labor_cost=Decimal("1000"))
        self.tech_action(d, action="use_part", part=str(self.part.pk), quantity="1")
        d.refresh_from_db()
        self.assertEqual(d.total_cost, Decimal("1250"))


class ManualPaymentAmountTests(_Base):
    def test_notification_and_receipt_use_entered_amount(self):
        d = self.dev(S.READY, labor_cost=Decimal("1500"))
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            payments.record_manual_payment(d, self.admin, "1.000,50", "cash")
        note = Notification.objects.get(recipient=self.tech, title="Ödeme alındı")
        self.assertIn("1.000,50 ₺", note.body)
        receipt = next(m for m in mail.outbox if "ödeme dökümü" in m.subject)
        self.assertIn("TOPLAM ÖDENEN: 1.000,50 ₺", receipt.body)
        self.assertIn("İndirim", receipt.body)
        self.assertIn("−499,50 ₺", receipt.body)
        self.assertIn("Elden ödeme · Nakit", receipt.body)

    def test_receipt_without_repair_amount_shows_paid_amount(self):
        d = self.dev(S.REPAIRING)
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            payments.record_manual_payment(d, self.admin, "750", "transfer")
        receipt = next(m for m in mail.outbox if "ödeme dökümü" in m.subject)
        self.assertIn("Servis ücreti: 750,00 ₺", receipt.body)
        self.assertIn("TOPLAM ÖDENEN: 750,00 ₺", receipt.body)


class OnlineAmountChangeTests(_Base):
    CARD = {"holder_name": "Ayşe Yılmaz", "card_number": "4111111111111111", "billing_name": "Ayşe Yılmaz",
            "billing_phone": "05321234567", "billing_address": "Atatürk Cad. No 1 Kadıköy İstanbul"}

    def _attempt(self, device):
        attempt, _ = payments.start_payment(device, self.customer, self.CARD)
        attempt.otp_hash = payments._otp_hash(attempt, "123456")
        attempt.save(update_fields=["otp_hash"])
        return attempt

    def test_fee_change_during_payment_fails_attempt(self):
        d = self.dev(S.READY, labor_cost=Decimal("1000"), delivery_method=Device.DeliveryMethod.CARGO)
        attempt = self._attempt(d)
        Device.objects.filter(pk=d.pk).update(labor_cost=Decimal("1200"))
        result, message = payments.verify(attempt, "123456")
        self.assertEqual(result, "failed")
        self.assertIn("ücreti değişti", message)
        d.refresh_from_db()
        self.assertFalse(d.is_paid)

    def test_unchanged_fee_succeeds(self):
        d = self.dev(S.READY, labor_cost=Decimal("1000"), delivery_method=Device.DeliveryMethod.CARGO)
        result, _ = payments.verify(self._attempt(d), "123456")
        self.assertEqual(result, "ok")
        self.assertEqual(PaymentAttempt.objects.get().amount, Decimal("1000"))


class AttachmentAccessTests(_Base):
    def setUp(self):
        super().setUp()
        self.media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=self.media)
        override.enable()
        self.addCleanup(override.disable)
        self.other = tech("veli.can", "Veli", "Can")
        self.device = self.dev(S.REPAIRING)
        self.att = DeviceAttachment.objects.create(
            device=self.device, original_name="ekran.jpg", kind="photo", size=4,
            file=SimpleUploadedFile("ekran.jpg", b"\xff\xd8\xff0", content_type="image/jpeg"))
        self.url = reverse("core:attachment", args=[self.att.pk])

    def _get(self, user):
        self.client.force_login(user)
        response = self.client.get(self.url)
        if hasattr(response, "streaming_content"):
            b"".join(response.streaming_content)
            response.close()
        return response.status_code

    def test_only_assigned_technician_and_admin_can_open(self):
        self.assertEqual(self._get(self.tech), 200)
        self.assertEqual(self._get(self.admin), 200)
        self.assertEqual(self._get(self.customer), 200)
        self.assertEqual(self._get(self.other), 404)


class WalkInHandOverTests(_Base):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.admin)

    def _post(self, device, **data):
        return self.client.post(reverse("core:admin_device_detail", args=[device.pk]),
                                {"action": "hand_over", **data}, follow=True)

    def test_paid_walk_in_device_is_delivered(self):
        d = self.dev(S.READY, labor_cost=Decimal("900"), is_paid=True)
        page = self.client.get(reverse("core:admin_device_detail", args=[d.pk]))
        self.assertContains(page, 'id="handover-form"')
        Notification.objects.all().delete()
        response = self._post(d, received_by="  Ayşe   Yılmaz ")
        self.assertContains(response, "müşteriye teslim edildi")
        d.refresh_from_db()
        self.assertEqual(d.status, S.DELIVERED)
        self.assertIsNotNone(d.delivered_at)
        history = DeviceStatusHistory.objects.filter(device=d).order_by("-id").first()
        self.assertEqual(history.new_status, S.DELIVERED)
        self.assertIn("teslim alan: Ayşe Yılmaz", history.note)
        self.assertTrue(Notification.objects.filter(recipient=self.customer, title="Cihazınız teslim edildi").exists())
        self.assertTrue(Notification.objects.filter(recipient=self.tech, title="Ürün müşteriye teslim edildi").exists())
        self.assertNotContains(response, 'id="handover-form"')

    def test_unpaid_device_is_blocked(self):
        d = self.dev(S.READY, labor_cost=Decimal("900"))
        page = self.client.get(reverse("core:admin_device_detail", args=[d.pk]))
        self.assertContains(page, "Ödeme kartından ödemeyi kaydedin")
        self.assertNotContains(page, 'name="received_by"')
        self._post(d)
        d.refresh_from_db()
        self.assertEqual(d.status, S.READY)

    def test_ready_device_without_payment_is_never_delivered(self):
        d = self.dev(S.READY)                      # ücret girilmemiş olsa da onarılan cihaz ödemesiz çıkmaz
        self._post(d)
        d.refresh_from_db()
        self.assertEqual(d.status, S.READY)

    def test_free_unrepairable_can_be_delivered_unpaid(self):
        d = self.dev(S.UNREPAIRABLE)
        self._post(d)
        d.refresh_from_db()
        self.assertEqual(d.status, S.DELIVERED)

    def test_cargo_and_not_ready_devices_rejected(self):
        cargo_dev = self.dev(S.READY, is_paid=True, delivery_method=Device.DeliveryMethod.CARGO)
        repairing = self.dev(S.REPAIRING, is_paid=True)
        for d in (cargo_dev, repairing):
            with self.assertRaises(cargo.CargoError):
                cargo.admin_hand_over(d, self.admin)
            self.assertNotContains(self.client.get(reverse("core:admin_device_detail", args=[d.pk])),
                                   'id="handover-form"')
