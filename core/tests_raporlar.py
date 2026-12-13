"""Raporlar (core/reports.py, /panel/raporlar/): hesaplamalar, dönem sınırları, CSV dışa aktarma ve erişim."""
import csv
import datetime
import io
from decimal import Decimal
from unittest import mock

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core import reports
from core.models import Device, DeviceCharge, DeviceStatusHistory, PaymentAttempt, User

S = Device.Status
NOW = timezone.make_aware(datetime.datetime(2026, 6, 15, 12, 0))


def at(month, day, hour=10, year=2026):
    return timezone.make_aware(datetime.datetime(year, month, day, hour, 0))


def tech(username, first, last, active=True):
    return User.objects.create_user(username, f"{username}@example.com", "Pass#12345", role=User.Role.TECHNICIAN,
                                    is_temporary_password=False, first_name=first, last_name=last, is_active=active)


def device(status, received, history=(), technician=None, fault="", labor="0", parts="0", name="Ayşe Yılmaz",
           charges=(), paid=True):
    """Kayıt + elle yazılmış durum geçmişi: history = [(durum, zaman), ...] (sinyalin yazdığı ilk satır silinir)."""
    d = Device.objects.create(customer_name=name, brand="Lenovo", model="E14", issue_description="Açılmıyor",
                              status=status, technician=technician, fault_category=fault, received_at=received,
                              labor_cost=Decimal(labor), parts_cost=Decimal(parts), is_paid=paid)
    DeviceStatusHistory.objects.filter(device=d).delete()
    for new_status, moment in history:
        row = DeviceStatusHistory.objects.create(device=d, new_status=new_status)
        DeviceStatusHistory.objects.filter(pk=row.pk).update(created_at=moment)
    for amount in charges:
        DeviceCharge.objects.create(device=d, label="Temizlik", amount=Decimal(amount))
    return d


def online_payment(device, amount, moment, status=PaymentAttempt.Status.SUCCEEDED):
    customer = User.objects.get_or_create(username="odeyen@example.com", defaults={
        "email": "odeyen@example.com", "role": User.Role.CUSTOMER})[0]
    return PaymentAttempt.objects.create(device=device, customer=customer, amount=Decimal(amount), holder_name="A Y",
                                         card_last4="4242", billing_name="A Y", billing_phone="05320000000",
                                         billing_address="Düzce", status=status, created_at=moment, completed_at=moment)


class ReportDataMixin:
    def setUp(self):
        self.t1 = tech("ali.kaya", "Ali", "Kaya")
        self.t2 = tech("zeynep.ak", "Zeynep", "Ak")
        # Mayıs: servise 2'sinde ulaştı, 5'inde hazır (3 gün), 7'sinde teslim. 500 + 200 + 50 ek ücret = 750 ₺
        self.a = device(S.DELIVERED, at(5, 2), [(S.RECEIVED, at(5, 2)), (S.READY, at(5, 5)), (S.DELIVERED, at(5, 7))],
                        technician=self.t1, fault="ekran", labor="500", parts="200", charges=["50"])
        # Haziran: 1 gün, 300 ₺, arıza türü belirlenmemiş
        self.b = device(S.DELIVERED, at(6, 1), [(S.RECEIVED, at(6, 1)), (S.READY, at(6, 2)), (S.DELIVERED, at(6, 10))],
                        technician=self.t1, labor="300")
        # Aralık 2025: 6 aylık dönemin dışında, 12 aylık dönemin içinde
        self.c = device(S.DELIVERED, at(12, 1, year=2025),
                        [(S.RECEIVED, at(12, 1, year=2025)), (S.READY, at(12, 3, year=2025)),
                         (S.DELIVERED, at(12, 4, year=2025))], technician=self.t2, fault="guc", labor="1000")
        # Açık iş (Zeynep) ve iptal edilen kayıt (dağılıma girmez)
        self.d = device(S.REPAIRING, at(6, 3), [(S.RECEIVED, at(6, 3))], technician=self.t2, fault="ekran")
        self.e = device(S.CANCELLED, at(6, 4), [(S.CANCELLED, at(6, 5))], fault="sivi")


class ReportCalculationTests(ReportDataMixin, TestCase):
    def test_summary_for_last_six_months(self):
        r = reports.build_report("6", now=NOW)
        s = r["summary"]
        self.assertEqual(s["revenue"], Decimal("1050.00"))
        self.assertEqual(s["completed"], 2)
        self.assertAlmostEqual(s["avg_days"], 2.0)
        self.assertAlmostEqual(s["median_days"], 2.0)
        self.assertEqual(s["measured"], 2)
        self.assertEqual(s["new"], 4)                      # a, b, d, e (c 2025'te)
        self.assertEqual([(m["year"], m["month"]) for m in r["monthly"]][0], (2026, 1))
        self.assertEqual(len(r["monthly"]), 6)

    def test_monthly_series_uses_delivery_month(self):
        r = reports.build_report("6", now=NOW)
        by = {(m["year"], m["month"]): m for m in r["monthly"]}
        self.assertEqual((by[(2026, 5)]["revenue"], by[(2026, 5)]["completed"]), (Decimal("750.00"), 1))
        self.assertEqual((by[(2026, 6)]["revenue"], by[(2026, 6)]["completed"], by[(2026, 6)]["new"]),
                         (Decimal("300.00"), 1, 3))
        self.assertEqual(by[(2026, 2)]["completed"], 0)
        # çubuk yükseklikleri eksen üst sınırına oranla: 750 / 1000
        self.assertEqual(r["revenue_top"], 1000)
        self.assertEqual(by[(2026, 5)]["revenue_pct"], 75.0)

    def test_longer_period_includes_older_jobs(self):
        r = reports.build_report("12", now=NOW)
        self.assertEqual(r["summary"]["revenue"], Decimal("2050.00"))
        self.assertEqual(r["summary"]["completed"], 3)
        self.assertEqual(reports.build_report("3", now=NOW)["summary"]["completed"], 2)   # Nisan–Haziran

    def test_this_year_period_starts_in_january(self):
        r = reports.build_report("yil", now=NOW)
        self.assertEqual(r["start"], at(1, 1, hour=0))
        self.assertEqual(len(r["monthly"]), 6)

    def test_invalid_period_falls_back_to_default(self):
        self.assertEqual(reports.build_report("abc", now=NOW)["period"], reports.DEFAULT_PERIOD)
        self.assertEqual(reports.build_report(None, now=NOW)["period"], reports.DEFAULT_PERIOD)

    def test_online_payment_counts_on_payment_date_even_if_not_delivered(self):
        ready = device(S.READY, at(5, 20), [(S.RECEIVED, at(5, 20)), (S.READY, at(5, 25))], technician=self.t2,
                       labor="800")
        online_payment(ready, "800", at(6, 3))
        online_payment(ready, "800", at(6, 2), status=PaymentAttempt.Status.FAILED)      # başarısız deneme sayılmaz
        r = reports.build_report("6", now=NOW)
        self.assertEqual(r["summary"]["revenue"], Decimal("1850.00"))                    # 750 + 300 + 800
        self.assertEqual(r["summary"]["online_revenue"], Decimal("800.00"))
        self.assertEqual(r["summary"]["completed"], 2)                                   # teslim edilmedi: iş sayılmaz
        june = next(m for m in r["monthly"] if m["month"] == 6)
        self.assertEqual(june["revenue"], Decimal("1100.00"))
        zeynep = next(t for t in r["technicians"] if t["tech"] == self.t2)
        self.assertEqual((zeynep["revenue"], zeynep["completed"]), (Decimal("800.00"), 0))

    def test_delivered_job_paid_online_is_counted_once_at_payment_date(self):
        # Mayıs işi (750 ₺) Nisan'da online ödenmiş olsun: gelir Nisan'a yazılır, Mayıs'ta tekrar sayılmaz
        online_payment(self.a, "750", at(4, 28))
        r = reports.build_report("6", now=NOW)
        by = {m["month"]: m for m in r["monthly"]}
        self.assertEqual((by[4]["revenue"], by[5]["revenue"], by[5]["completed"]), (Decimal("750.00"), Decimal("0"), 1))
        self.assertEqual(r["summary"]["revenue"], Decimal("1050.00"))
        # ödemesi dönem dışında (Aralık 2025) olan Haziran teslimi de dönemde ikinci kez sayılmaz
        online_payment(self.b, "300", at(12, 20, year=2025))
        self.assertEqual(reports.build_report("6", now=NOW)["summary"]["revenue"], Decimal("750.00"))

    def test_technician_rows(self):
        rows = {r["tech"].pk: r for r in reports.build_report("6", now=NOW)["technicians"]}
        ali, zeynep = rows[self.t1.pk], rows[self.t2.pk]
        self.assertEqual((ali["completed"], ali["revenue"], ali["open"]), (2, Decimal("1050.00"), 0))
        self.assertAlmostEqual(ali["avg_days"], 2.0)
        self.assertEqual((zeynep["completed"], zeynep["open"], zeynep["avg_days"]), (0, 1, None))
        # en çok iş tamamlayan önce
        self.assertEqual(reports.build_report("6", now=NOW)["technicians"][0]["tech"], self.t1)

    def test_unrepairable_and_inactive_technician_with_history(self):
        old = tech("eski.tek", "Eski", "Teknisyen", active=False)
        device(S.UNREPAIRABLE, at(6, 1), [(S.RECEIVED, at(6, 1)), (S.UNREPAIRABLE, at(6, 6))], technician=old)
        tech("bos.tek", "Boş", "Pasif", active=False)        # dönemde işi olmayan pasif teknisyen listelenmez
        rows = {r["tech"].username: r for r in reports.build_report("6", now=NOW)["technicians"]}
        self.assertEqual(rows["eski.tek"]["unrepairable"], 1)
        self.assertFalse(rows["eski.tek"]["active"])
        self.assertNotIn("bos.tek", rows)

    def test_missing_ready_uses_delivery_and_missing_received_uses_received_at(self):
        device(S.DELIVERED, at(6, 1), [(S.DELIVERED, at(6, 5))], labor="100")
        jobs = [j for j in reports.build_report("6", now=NOW)["jobs"] if j["revenue"] == Decimal("100")]
        self.assertAlmostEqual(jobs[0]["repair_days"], 4.0)

    def test_empty_database(self):
        Device.objects.all().delete()
        r = reports.build_report("6", now=NOW)
        self.assertEqual((r["summary"]["revenue"], r["summary"]["completed"], r["summary"]["avg_days"]),
                         (Decimal("0.00"), 0, None))
        self.assertEqual(r["completed_top"], 2)

    def test_nice_max(self):
        self.assertEqual([reports.nice_max(v) for v in (0, 1, 7, 750, 1050, 2400, 26000)],
                         [1, 1, 10, 1000, 2000, 2500, 50000])
        self.assertEqual([reports.nice_max(v, integer=True) for v in (0, 1, 3, 7, 13)], [2, 2, 4, 8, 20])


class _FixedNowMixin(ReportDataMixin):
    """Sayfa/indirme istekleri gerçek saati kullanır; sonuçlar takvime bağlı olmasın diye «şimdi» sabitlenir."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch("core.reports._now", return_value=NOW)
        patcher.start()
        self.addCleanup(patcher.stop)


class ReportPageTests(_FixedNowMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.admin = User.objects.get(username="admin")
        self.url = reverse("core:admin_reports")

    def test_admin_only(self):
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.client.force_login(self.t1)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.get(reverse("core:admin_reports_export", args=["aylik"])).status_code, 403)

    def test_page_renders_sections_and_sidebar_link(self):
        self.client.force_login(self.admin)
        page = self.client.get(self.url, {"donem": "12"})
        self.assertEqual(page.status_code, 200)
        for text in ("Raporlar", "Aylık gelir (₺)", "Aylık tamamlanan iş", "Teknisyen performansı", "Ali Kaya", "Excel&#x27;e aktar", "Bu rakamlar nasıl hesaplanıyor?"):
            self.assertContains(page, text)
        self.assertContains(page, '<a href="?donem=12" aria-current="true">', html=False)
        self.assertContains(page, f'href="{self.url}" aria-current="page"')                 # menüde seçili
        self.assertContains(page, reverse("core:admin_reports_export", args=["isler"]) + "?donem=12")
        self.assertNotContains(page, "Arıza türü dağılımı")                                   # bölüm kaldırıldı
        dash = self.client.get(reverse("core:admin_dashboard"))
        self.assertContains(dash, f'href="{self.url}"')

    def test_english_page(self):
        self.client.force_login(self.admin)
        self.client.cookies["fixlab_dil"] = "en"
        page = self.client.get(self.url)
        self.assertContains(page, "Monthly revenue (₺)")
        self.assertContains(page, "Technician performance")


class ReportExportTests(_FixedNowMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(User.objects.get(username="admin"))

    def _csv(self, kind, period="12"):
        response = self.client.get(reverse("core:admin_reports_export", args=[kind]), {"donem": period})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response["Content-Type"].startswith("text/csv"))
        self.assertIn(f"fixlab_rapor_{kind}_{period}_", response["Content-Disposition"])
        text = response.content.decode("utf-8")
        self.assertTrue(text.startswith("﻿"))                                       # Excel için BOM
        return list(csv.reader(io.StringIO(text[1:]), delimiter=";"))

    def test_monthly_csv(self):
        rows = self._csv("aylik")
        self.assertEqual(rows[0], ["Ay", "Gelir (₺)", "Tamamlanan", "Yeni kayıt"])
        self.assertEqual(len(rows), 13)
        self.assertEqual(rows[1][0], "Tem 2025")                                         # 12 ay: Tem 2025 – Haz 2026
        self.assertIn(["Ara 2025", "1000,00", "1", "1"], rows)                            # ondalık virgül
        self.assertIn(["May 2026", "750,00", "1", "1"], rows)

    def test_technician_csv(self):
        rows = self._csv("teknisyen")
        self.assertEqual(rows[1][:3], ["Ali Kaya", "Aktif", "2"])

    def test_jobs_csv_and_formula_injection_is_neutralised(self):
        device(S.DELIVERED, at(6, 1), [(S.RECEIVED, at(6, 1)), (S.DELIVERED, at(6, 2))],
               name='=HYPERLINK("http://kotu.example","tikla")', labor="10", paid=False)
        rows = self._csv("isler")
        self.assertEqual(rows[0][0], "Takip kodu")
        names = [r[2] for r in rows[1:]]
        self.assertIn('\'=HYPERLINK("http://kotu.example","tikla")', names)
        self.assertNotIn('=HYPERLINK("http://kotu.example","tikla")', names)
        bad = next(r for r in rows if r[2].startswith("'="))
        self.assertEqual(len(bad), 8)                                                         # «Arıza türü» sütunu yok
        self.assertEqual((bad[6], bad[7]), ("10,00", "Hayır"))

    def test_unknown_kind_is_404_and_export_is_logged(self):
        for kind in ("yok", "ariza"):                                                       # «ariza» indirmesi kaldırıldı
            self.assertEqual(self.client.get(reverse("core:admin_reports_export", args=[kind])).status_code, 404)
        from core.models import AuditLog
        self._csv("aylik")
        self.assertTrue(AuditLog.objects.filter(description__startswith="Rapor dışa aktarıldı: aylik").exists())
