"""Elden ödeme: cihaz detayındaki «Ödeme alındı» (tutar + yöntem), geri alma, kurallar ve raporlara yansıması."""
from decimal import Decimal
from unittest import mock

from django.test import TestCase
from django.urls import reverse

from core import payments, reports
from core.models import AuditLog, Device, ManualPayment, Notification, User
from core.tests_raporlar import NOW, at, device, online_payment, tech

S = Device.Status


class ManualPaymentTests(TestCase):
    def setUp(self):
        self.admin = User.objects.get(username="admin")
        self.tech = tech("ali.kaya", "Ali", "Kaya")
        self.customer = User.objects.create_user("ayse@example.com", "ayse@example.com", "Pass#12345",
                                                 role=User.Role.CUSTOMER, is_temporary_password=False)
        self.device = Device.objects.create(customer=self.customer, customer_name="Ayşe Yılmaz", brand="HP", model="15s",
                                            issue_description="Ekran kırık", status=S.READY, technician=self.tech,
                                            labor_cost=Decimal("1200"), parts_cost=Decimal("300"))
        self.url = reverse("core:admin_device_detail", args=[self.device.pk])
        self.client.force_login(self.admin)
        Notification.objects.all().delete()

    def _pay(self, amount="1.500", method="cash", note="", device=None):
        url = reverse("core:admin_device_detail", args=[(device or self.device).pk])
        return self.client.post(url, {"action": "manual_payment", "amount": amount, "method": method,
                                      "payment_note": note})

    def test_card_shows_form_with_repair_amount_prefilled(self):
        page = self.client.get(self.url)
        self.assertContains(page, 'id="manual-pay-form"')
        self.assertContains(page, "Onarım tutarı: 1.500 ₺")
        self.assertContains(page, 'name="amount" value="1500,00"')
        for label in ("Nakit", "Kredi / banka kartı (POS)", "Havale / EFT"):
            self.assertContains(page, label)

    def test_record_payment_marks_paid_and_notifies(self):
        response = self._pay("1.350,50", "card", "  %10   indirim  ")
        self.assertRedirects(response, self.url, fetch_redirect_response=False)   # mesaj aşağıdaki istekte okunsun
        payment = ManualPayment.objects.get(device=self.device)
        self.assertEqual((payment.amount, payment.method, payment.note, payment.received_by),
                         (Decimal("1350.50"), "card", "%10 indirim", self.admin))
        self.device.refresh_from_db()
        self.assertTrue(self.device.is_paid)
        # online ödemeyle aynı: müşteriye «Ödemeniz alındı», teknisyen + adminlere «Ödeme alındı»
        self.assertTrue(Notification.objects.filter(recipient=self.customer, body__contains="Ödemeniz alındı").exists())
        self.assertTrue(Notification.objects.filter(recipient=self.tech, title="Ödeme alındı").exists())
        log = AuditLog.objects.filter(description__startswith="Elden ödeme alındı").first()
        self.assertIn("1.350,50 ₺", log.description)
        self.assertIn("onarım tutarı 1.500 ₺", log.description)                       # farklı tutar kayda geçer
        page = self.client.get(self.url)
        self.assertContains(page, "1.350,50 ₺ elden ödeme kaydedildi")
        self.assertContains(page, "Elden ödeme alındı")
        self.assertContains(page, "Kredi / banka kartı (POS)")
        self.assertContains(page, "%10 indirim")
        self.assertNotContains(page, 'id="manual-pay-form"')

    def test_fee_cannot_change_after_payment(self):
        self._pay()
        from core.cargo import CargoError, set_repair_charges
        with self.assertRaises(CargoError):
            set_repair_charges(Device.objects.get(pk=self.device.pk), self.tech, Decimal("10"), [])

    def test_invalid_amount_or_method_is_rejected(self):
        for amount in ("", "abc", "0", "-5", "0,00", "1e3x", "1000000"):
            response = self._pay(amount)
            self.assertRedirects(response, self.url)
        self._pay("100", method="bitcoin")
        self.assertFalse(ManualPayment.objects.exists())
        self.device.refresh_from_db()
        self.assertFalse(self.device.is_paid)

    def test_parse_amount_formats(self):
        cases = {"1250": "1250.00", "1.250": "1250.00", "1.250,5": "1250.50", "1250,50": "1250.50", "1250.50": "1250.50",
                 " 1 250 ₺": "1250.00", "12.500": "12500.00", "99.9": "99.90", "1.5": "1.50", "250": "250.00"}
        for raw, expected in cases.items():
            self.assertEqual(payments.parse_manual_amount(raw), Decimal(expected), raw)

    def test_second_payment_and_blocked_states(self):
        self._pay()
        self._pay("50")
        self.assertEqual(ManualPayment.objects.count(), 1)                                 # ödendi: ikinci kayıt yok
        cancelled = Device.objects.create(customer_name="X", brand="A", model="B", issue_description="x", status=S.CANCELLED)
        waiting = Device.objects.create(customer_name="Y", brand="A", model="B", issue_description="x",
                                        status=S.PRE_REGISTERED)
        for d in (cancelled, waiting):
            self._pay("100", device=d)
            self.assertFalse(ManualPayment.objects.filter(device=d).exists())
            self.assertNotContains(self.client.get(reverse("core:admin_device_detail", args=[d.pk])), 'id="odeme"')

    def test_online_paid_device_shows_online_info_and_no_form(self):
        online_payment(self.device, "1500", at(6, 1))
        Device.objects.filter(pk=self.device.pk).update(is_paid=True)
        page = self.client.get(self.url)
        self.assertContains(page, "Online ödendi")
        self.assertNotContains(page, 'id="manual-pay-form"')
        self._pay()
        self.assertFalse(ManualPayment.objects.exists())

    def test_undo_payment(self):
        self._pay()
        payment = ManualPayment.objects.get()
        Notification.objects.all().delete()
        response = self.client.post(self.url, {"action": "manual_payment_cancel", "payment": payment.pk})
        self.assertRedirects(response, self.url)
        self.assertFalse(ManualPayment.objects.exists())
        self.device.refresh_from_db()
        self.assertFalse(self.device.is_paid)
        self.assertFalse(Notification.objects.filter(recipient=self.customer).exists())    # müşteriye bildirim gitmez
        self.assertTrue(AuditLog.objects.filter(description__startswith="Elden ödeme geri alındı").exists())
        self.assertContains(self.client.get(self.url), 'id="manual-pay-form"')
        # başka cihazın kaydı bu sayfadan geri alınamaz
        other = Device.objects.create(customer_name="Z", brand="A", model="B", issue_description="x", status=S.READY)
        self._pay(device=other)
        self.client.post(self.url, {"action": "manual_payment_cancel", "payment": ManualPayment.objects.get().pk})
        self.assertTrue(ManualPayment.objects.filter(device=other).exists())

    def test_only_admin(self):
        self.client.force_login(self.tech)
        self.assertEqual(self._pay().status_code, 403)
        self.assertFalse(ManualPayment.objects.exists())


class ManualPaymentReportTests(TestCase):
    def setUp(self):
        self.t1 = tech("ali.kaya", "Ali", "Kaya")
        self.admin = User.objects.get(username="admin")

    def test_manual_payment_counts_on_payment_date_with_entered_amount(self):
        ready = device(S.READY, at(5, 1), [(S.RECEIVED, at(5, 1)), (S.READY, at(5, 3))], technician=self.t1, labor="1000",
                       paid=False)
        ManualPayment.objects.create(device=ready, amount=Decimal("900"), received_by=self.admin, received_at=at(5, 4))
        r = reports.build_report("6", now=NOW)
        may = next(m for m in r["monthly"] if m["month"] == 5)
        self.assertEqual((r["summary"]["revenue"], r["summary"]["online_revenue"], may["revenue"]),
                         (Decimal("900.00"), Decimal("0.00"), Decimal("900.00")))
        self.assertEqual(next(t for t in r["technicians"] if t["tech"] == self.t1)["revenue"], Decimal("900.00"))

    def test_delivered_device_with_manual_payment_is_not_counted_twice(self):
        done = device(S.DELIVERED, at(5, 1), [(S.RECEIVED, at(5, 1)), (S.READY, at(5, 3)), (S.DELIVERED, at(6, 2))],
                      technician=self.t1, labor="1000")
        ManualPayment.objects.create(device=done, amount=Decimal("950"), received_by=self.admin, received_at=at(5, 20))
        r = reports.build_report("6", now=NOW)
        by = {m["month"]: m for m in r["monthly"]}
        self.assertEqual((by[5]["revenue"], by[6]["revenue"], by[6]["completed"]),
                         (Decimal("950.00"), Decimal("0"), 1))
        self.assertEqual(r["summary"]["revenue"], Decimal("950.00"))

    def test_report_page_after_recording_payment(self):
        d = device(S.READY, at(6, 1), [(S.RECEIVED, at(6, 1))], technician=self.t1, labor="750", paid=False)
        self.client.force_login(self.admin)
        self.client.post(reverse("core:admin_device_detail", args=[d.pk]),
                         {"action": "manual_payment", "amount": "700", "method": "cash"})
        ManualPayment.objects.filter(device=d).update(received_at=at(6, 10))   # raporun sabit dönemine taşı
        with mock.patch("core.reports._now", return_value=NOW):
            page = self.client.get(reverse("core:admin_reports"))
        self.assertEqual(page.context["summary"]["revenue"], Decimal("700.00"))
        self.assertContains(page, "700 ₺")
