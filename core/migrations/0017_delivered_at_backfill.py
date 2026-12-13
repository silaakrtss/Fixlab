"""Teslim edilmiş eski kayıtlarda boş kalan «Teslim tarihi» (delivered_at) alanını doldurur.

Önceden kargolu teslimde yalnızca return_received_at yazılıyordu. Sıra: müşterinin teslim onayı, durum geçmişindeki
son «Teslim edildi» kaydı, en son da kaydın son güncellenme zamanı."""
from django.db import migrations


def doldur(apps, schema_editor):
    Device = apps.get_model("core", "Device")
    History = apps.get_model("core", "DeviceStatusHistory")
    for device in Device.objects.filter(status="delivered", delivered_at__isnull=True).iterator():
        last = (History.objects.filter(device_id=device.pk, new_status="delivered")
                .order_by("-created_at").values_list("created_at", flat=True).first())
        moment = device.return_received_at or last or device.updated_at
        Device.objects.filter(pk=device.pk).update(delivered_at=moment)


class Migration(migrations.Migration):
    dependencies = [("core", "0016_manual_payment")]
    operations = [migrations.RunPython(doldur, migrations.RunPython.noop)]
