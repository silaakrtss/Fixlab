"""Yönetici raporları: aylık gelir ve tamamlanan iş, onarım süresi, teknisyen performansı.

Tanımlar (raporlar sayfasında da yazar):
* **Tamamlanan iş**: «Teslim edildi» durumuna geçen kayıt. Ayı, teslim edildiği an belirler.
* **Gelir** (tahsilat): başarılı online ödemeler ve «Ödeme alındı» ile girilen elden ödemeler, ödeme tarihine ve
  ödenen tutara göre (cihaz henüz teslim edilmemiş olsa da). Ödemesi hiç kaydedilmemiş teslim edilmiş işler (eski kayıtlar)
  teslim tarihine ve onarım tutarına göre. Bir cihaz iki kez sayılmaz.
* **Onarım süresi**: cihazın servise ulaştığı an («Teslim alındı») ile onarımın bittiği an («Teslime hazır») arası.
  «Teslime hazır» kaydı yoksa teslim anı kullanılır.

Zamanlar ``DeviceStatusHistory``'den okunur (durum geçmişi her aşamayı tutar; ``Device.delivered_at`` yalnızca teslim anıdır).
Veri küçük ölçekli bir servis için hesaplanır: dönemdeki kayıtlar tek seferde okunup Python'da toplanır.
"""
import csv
import datetime
import io
import statistics
from collections import defaultdict
from decimal import Decimal

from django.db.models import Count, Prefetch, Q
from django.utils import timezone

from .i18n import ay_kisa, t
from .models import Device, DeviceCharge, DeviceStatusHistory, ManualPayment, PaymentAttempt, User
from .staffing import OPEN_STATUSES

S = Device.Status
PERIODS = ("3", "6", "12", "yil")
DEFAULT_PERIOD = "6"
ZERO = Decimal("0.00")


# --------------------------------------------------------------------------
# Dönem
# --------------------------------------------------------------------------
def _month_start(year, month):
    return timezone.make_aware(datetime.datetime(year, month, 1))


def _shift_month(year, month, delta):
    index = year * 12 + (month - 1) + delta
    return index // 12, index % 12 + 1


def _now():
    """Raporun «şimdi»si (testler sabit bir tarihle değiştirir)."""
    return timezone.now()


def period_range(period, now=None):
    """(başlangıç, bitiş, [(yıl, ay), ...]). Başlangıç ayın ilk günü (yerel saat), bitiş şimdiki an."""
    now = timezone.localtime(now or _now())
    if period == "yil":
        first = (now.year, 1)
        count = now.month
    else:
        count = int(period)
        first = _shift_month(now.year, now.month, -(count - 1))
    months = [_shift_month(first[0], first[1], i) for i in range(count)]
    return _month_start(*first), now, months


def clean_period(value):
    return value if value in PERIODS else DEFAULT_PERIOD


def month_label(year, month):
    return f"{ay_kisa(month)} {year}"


# --------------------------------------------------------------------------
# Kayıt düzeyinde olaylar
# --------------------------------------------------------------------------
def _events(device_ids):
    """Her cihaz için: servise ulaşma (ilk «Teslim alındı»), onarım bitişi (ilk «Teslime hazır»), teslim (son «Teslim edildi»)."""
    events = defaultdict(dict)
    rows = (DeviceStatusHistory.objects.filter(device_id__in=device_ids,
                                               new_status__in=(S.RECEIVED, S.READY, S.DELIVERED))
            .order_by("created_at", "id").values_list("device_id", "new_status", "created_at"))
    for device_id, status, at in rows:
        slot = {S.RECEIVED: "received", S.READY: "ready", S.DELIVERED: "delivered"}[status]
        if slot == "delivered" or slot not in events[device_id]:
            events[device_id][slot] = at
    return events


def _device_total(device):
    """Device.total_cost ile aynı (ek ücretler önceden yüklenmiş listeden toplanır, ek sorgu yok)."""
    return device.labor_cost + device.parts_cost + sum((c.amount for c in device.charges.all()), ZERO)


def _repair_days(device, ev):
    start = ev.get("received") or device.received_at
    end = ev.get("ready") or ev.get("delivered")
    if not start or not end or end < start:
        return None
    return (end - start).total_seconds() / 86400


def completed_jobs(start, end):
    """Dönemde teslim edilen kayıtlar: [{device, delivered_at, revenue, repair_days}], teslim anına göre sıralı."""
    candidates = list(Device.objects.filter(status=S.DELIVERED)
                      .select_related("technician")
                      .prefetch_related(Prefetch("charges", queryset=DeviceCharge.objects.only("device_id", "amount"))))
    events = _events([d.pk for d in candidates])
    jobs = []
    for device in candidates:
        ev = events.get(device.pk, {})
        delivered = ev.get("delivered") or device.return_received_at or device.delivered_at or device.updated_at
        if not (start <= delivered <= end):
            continue
        jobs.append({"device": device, "delivered_at": delivered, "revenue": _device_total(device),
                     "repair_days": _repair_days(device, ev)})
    jobs.sort(key=lambda j: j["delivered_at"])
    return jobs


def revenue_entries(start, end, jobs):
    """Dönemin tahsilatları: [{moment, amount, device, online}].

    * Başarılı online ödeme → ödeme anı ve ödenen tutar (cihaz teslim edilmemiş olabilir).
    * Elden ödeme («Ödeme alındı») → ödeme anı ve girilen tutar.
    * Ödemesi hiç kaydedilmemiş, dönemde teslim edilmiş iş → teslim anı ve onarım tutarı (eski kayıtlar için).
    Ödemesi kaydedilmiş cihaz teslim edildiğinde ikinci kez sayılmaz (ödemesi hangi dönemde olursa olsun)."""
    succeeded = PaymentAttempt.objects.filter(status=PaymentAttempt.Status.SUCCEEDED)
    paid_devices = set(succeeded.values_list("device_id", flat=True)) | set(
        ManualPayment.objects.values_list("device_id", flat=True))
    entries = []
    for p in succeeded.select_related("device__technician"):
        moment = p.completed_at or p.created_at
        if start <= moment <= end:
            entries.append({"moment": moment, "amount": p.amount, "device": p.device, "online": True})
    for m in ManualPayment.objects.filter(received_at__gte=start, received_at__lte=end).select_related("device__technician"):
        entries.append({"moment": m.received_at, "amount": m.amount, "device": m.device, "online": False})
    for job in jobs:
        if job["device"].pk not in paid_devices:
            entries.append({"moment": job["delivered_at"], "amount": job["revenue"], "device": job["device"],
                            "online": False})
    return entries


def _avg(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def _median(values):
    values = [v for v in values if v is not None]
    return statistics.median(values) if values else None


# --------------------------------------------------------------------------
# Rapor
# --------------------------------------------------------------------------
def nice_max(value, integer=False):
    """Eksen üst sınırı: değerin üstündeki ilk «yuvarlak» sayı (1, 2, 2.5, 5 × 10^k).

    integer=True (adet eksenleri): çift tam sayı (2, 4, 6, 8, 10 × 10^k), böylece orta çizgi de tam sayı olur."""
    if not value or value <= 0:
        return 2 if integer else 1
    value = float(value)
    magnitude = 10 ** (len(str(int(value))) - 1)
    for step in ((2, 4, 6, 8, 10) if integer else (1, 2, 2.5, 5, 10)):
        if value <= step * magnitude:
            top = step * magnitude
            return int(top) if top == int(top) else top
    return 10 * magnitude  # pragma: no cover


def _bars(values, top):
    return [round(float(v) / top * 100, 1) if top else 0 for v in values]


def build_report(period=DEFAULT_PERIOD, now=None):
    period = clean_period(period)
    start, end, months = period_range(period, now)
    jobs = completed_jobs(start, end)
    entries = revenue_entries(start, end, jobs)

    # --- Aylık seri ---
    by_month = {m: {"revenue": ZERO, "completed": 0, "new": 0} for m in months}
    for job in jobs:
        local = timezone.localtime(job["delivered_at"])
        key = (local.year, local.month)
        if key in by_month:
            by_month[key]["completed"] += 1
    for entry in entries:
        local = timezone.localtime(entry["moment"])
        key = (local.year, local.month)
        if key in by_month:
            by_month[key]["revenue"] += entry["amount"]
    registered = Device.objects.filter(received_at__gte=start, received_at__lte=end)
    for received in registered.values_list("received_at", flat=True):
        local = timezone.localtime(received)
        key = (local.year, local.month)
        if key in by_month:
            by_month[key]["new"] += 1
    # Eksen etiketi iki satır: ay adı her sütunda, yıl yalnızca ilk sütunda ve Ocak'ta (12 sütunda da sığar)
    monthly = [{"year": y, "month": m, "label": month_label(y, m), "short": ay_kisa(m),
                "year_mark": y if (i == 0 or m == 1) else None, **by_month[(y, m)]}
               for i, (y, m) in enumerate(months)]
    revenue_top = nice_max(max((r["revenue"] for r in monthly), default=0))
    completed_top = nice_max(max((r["completed"] for r in monthly), default=0), integer=True)
    for row, rh, ch in zip(monthly, _bars([r["revenue"] for r in monthly], revenue_top),
                           _bars([r["completed"] for r in monthly], completed_top)):
        row["revenue_pct"], row["completed_pct"] = rh, ch

    # --- Teknisyenler ---
    per_tech = defaultdict(list)
    for job in jobs:
        if job["device"].technician_id:
            per_tech[job["device"].technician_id].append(job)
    tech_revenue = defaultdict(lambda: ZERO)
    for entry in entries:
        if entry["device"].technician_id:
            tech_revenue[entry["device"].technician_id] += entry["amount"]
    unrepairable = dict(
        DeviceStatusHistory.objects.filter(new_status=S.UNREPAIRABLE, created_at__gte=start, created_at__lte=end,
                                           device__technician__isnull=False)
        .order_by().values("device__technician").annotate(n=Count("device", distinct=True)).values_list("device__technician", "n"))
    open_jobs = dict(Device.objects.filter(status__in=OPEN_STATUSES, technician__isnull=False)
                     .order_by().values("technician").annotate(n=Count("id")).values_list("technician", "n"))
    tech_ids = set(per_tech) | set(tech_revenue) | set(unrepairable) | set(open_jobs)
    # aktif teknisyenlerin hepsi (işi olmasa da) + dönemde işi olan pasif teknisyenler
    techs = User.objects.filter(Q(pk__in=tech_ids) | Q(is_active=True), role=User.Role.TECHNICIAN)
    technicians = []
    for tech in techs:
        tjobs = per_tech.get(tech.pk, [])
        days = [j["repair_days"] for j in tjobs]
        technicians.append({
            "tech": tech, "name": tech.display_name, "active": tech.is_active,
            "completed": len(tjobs), "unrepairable": unrepairable.get(tech.pk, 0), "open": open_jobs.get(tech.pk, 0),
            "avg_days": _avg(days), "revenue": tech_revenue.get(tech.pk, ZERO),
        })
    technicians.sort(key=lambda r: (-r["completed"], -r["revenue"], r["name"].casefold()))

    all_days = [j["repair_days"] for j in jobs]
    return {
        "period": period, "start": start, "end": end, "months": months,
        "summary": {
            "revenue": sum((e["amount"] for e in entries), ZERO),
            "online_revenue": sum((e["amount"] for e in entries if e["online"]), ZERO),
            "completed": len(jobs),
            "avg_days": _avg(all_days), "median_days": _median(all_days),
            "measured": sum(1 for d in all_days if d is not None),
            "new": sum(r["new"] for r in monthly),
        },
        "monthly": monthly, "revenue_top": revenue_top, "completed_top": completed_top,
        "technicians": technicians, "jobs": jobs,
    }


# --------------------------------------------------------------------------
# CSV (Excel) dışa aktarma
# --------------------------------------------------------------------------
EXPORT_KINDS = ("aylik", "teknisyen", "isler")


def _cell(value):
    """Excel'de formül olarak çalışmasın diye =, +, -, @ ile başlayan metinlerin başına ' eklenir (CSV enjeksiyonu)."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def _num(value, places=2):
    """Türkçe Excel için ondalık virgül: 1234.5 -> «1234,50». Boş değer boş hücre."""
    if value is None:
        return ""
    return f"{float(value):.{places}f}".replace(".", ",")


def _date(value):
    return timezone.localtime(value).strftime("%d.%m.%Y %H:%M") if value else ""


def export_rows(report, kind):
    """(başlık satırı, veri satırları)."""
    h = lambda key: t(f"admin.raporlar.csv.{key}")  # noqa: E731
    if kind == "aylik":
        header = [h("ay"), h("gelir"), h("tamamlanan"), h("yeni_kayit")]
        rows = [[r["label"], _num(r["revenue"]), r["completed"], r["new"]] for r in report["monthly"]]
    elif kind == "teknisyen":
        header = [h("teknisyen"), h("durum"), h("tamamlanan"), h("onarilamadi"), h("acik_is"), h("ort_onarim_gun"),
                  h("gelir")]
        rows = [[r["name"], h("aktif") if r["active"] else h("pasif"), r["completed"], r["unrepairable"], r["open"],
                 _num(r["avg_days"], 1), _num(r["revenue"])] for r in report["technicians"]]
    else:  # isler: tamamlanan işler, kayıt düzeyinde
        header = [h("takip_kodu"), h("teslim_tarihi"), h("musteri"), h("cihaz"), h("teknisyen"),
                  h("onarim_gun"), h("tutar"), h("odendi")]
        rows = []
        for job in report["jobs"]:
            d = job["device"]
            rows.append([d.tracking_id, _date(job["delivered_at"]), d.customer_name, d.title,
                         d.technician.display_name if d.technician else "", _num(job["repair_days"], 1),
                         _num(job["revenue"]), h("evet") if d.is_paid else h("hayir")])
    return header, rows


def export_csv(report, kind):
    """UTF-8 BOM + «;» ayraçlı CSV: Türkçe Excel çift tıklamayla doğru açar (Türkçe harfler, ondalık virgül)."""
    header, rows = export_rows(report, kind)
    buffer = io.StringIO()
    buffer.write("﻿")
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow([_cell(c) for c in header])
    for row in rows:
        writer.writerow([_cell(c) for c in row])
    return buffer.getvalue()
