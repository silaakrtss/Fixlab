"""Müşteri portalı: cihazın servis / kargo sürecini adım adım gösteren zaman çizelgesi."""
from .models import Device
from .i18n import t

S = Device.Status

# Durum -> süreç aşaması (0..7). Aşamalar kargo ile gelen cihazın tam yolculuğudur.
PHASE = {
    S.PRE_REGISTERED: 1, S.AWAITING_CARGO: 1, S.IN_TRANSIT: 2, S.RECEIVED: 3,
    S.DIAGNOSING: 4, S.WAITING_APPROVAL: 4, S.WAITING_PART: 4, S.REPAIRING: 4, S.TESTING: 4,
    S.READY: 5, S.RETURN_SHIPPING: 6, S.DELIVERED: 7,
}
TERMINAL_FAIL = (S.UNREPAIRABLE, S.CANCELLED)


def phase_of(status):
    return PHASE.get(status)


def _current_phase(device, history):
    phase = phase_of(device.status)
    if phase is not None:
        return phase
    # İptal / onarılamaz: en son ulaşılan aşamada durur.
    reached = [phase_of(h.new_status) for h in history if phase_of(h.new_status) is not None]
    return max(reached) if reached else 1


def build_stages(device):
    """Cihazın durumuna göre [{key,title,desc,state,when,extra}] listesi ve özet bilgiler döndürür."""
    history = list(device.status_history.all())          # -created_at sırasında (yeniden eskiye)
    first_at = {}
    for h in reversed(history):                           # eskiden yeniye
        phase = phase_of(h.new_status)
        if phase is not None and phase not in first_at:
            first_at[phase] = h.created_at
    first_at[0] = device.received_at

    cargo = device.is_cargo
    current = _current_phase(device, history)
    failed = device.status in TERMINAL_FAIL
    all_done = device.status == S.DELIVERED

    if cargo:
        transit_extra = " · ".join(x for x in (
            t("zaman.firma", ad=device.cargo_company) if device.cargo_company else "",
            t("zaman.takip_kodu", kod=device.cargo_tracking_code) if device.cargo_tracking_code else "") if x)
        return_extra = " · ".join(x for x in (
            t("zaman.firma", ad=device.return_cargo_company) if device.return_cargo_company else "",
            t("zaman.takip_kodu", kod=device.return_cargo_tracking_code) if device.return_cargo_tracking_code else "") if x)
        defs = [
            (0, t("zaman.on_kayit_olusturuldu"), t("zaman.cihaz_ve_ariza_bilgileriniz_kaydedildi"), ""),
            (1, t("zaman.kargo_bekleniyor"), t("zaman.cihazinizi_hazirlayip_kargoya_verin_ardi"), ""),
            (2, t("zaman.kargoda_servise_geliyor"), t("zaman.cihaziniz_kargo_firmasinda_servise_dogru"), transit_extra),
            (3, t("zaman.serviste_teslim_alindi"), t("zaman.cihaz_servise_ulasti_ve_teslim"), ""),
            (4, t("zaman.teknik_inceleme_ve_onarim"), t("zaman.teknisyenimiz_cihazinizi_inceliyor_ve_on"), ""),
            (5, t("zaman.onarim_tamamlandi"), t("zaman.cihaziniz_hazir_geri_kargoya_verilmesi"), ""),
            (6, t("zaman.geri_kargoda"), t("zaman.onarilan_cihaziniz_adresinize_gonderildi"), return_extra),
            (7, t("zaman.teslim_edildi"), t("zaman.cihaziniz_size_ulasti_bizi_tercih"), ""),
        ]
    else:
        defs = [
            (0, t("zaman.on_kayit_olusturuldu"), t("zaman.cihaz_ve_ariza_bilgileriniz_kaydedildi"), ""),
            (1, t("zaman.cihaz_teslimi_bekleniyor"), t("zaman.cihazinizi_takip_kodunuzla_birlikte_serv"), ""),
            (3, t("zaman.serviste_teslim_alindi"), t("zaman.cihaz_servise_teslim_edildi"), ""),
            (4, t("zaman.teknik_inceleme_ve_onarim"), t("zaman.teknisyenimiz_cihazinizi_inceliyor_ve_on"), ""),
            (5, t("zaman.teslime_hazir"), t("zaman.cihaziniz_hazir_servisten_teslim_alabili"), ""),
            (7, t("zaman.teslim_edildi"), t("zaman.cihazinizi_teslim_aldiniz"), ""),
        ]

    stages = []
    for phase, title, desc, extra in defs:
        if all_done or phase < current:
            state = "done"
        elif phase == current:
            state = "current"
        else:
            state = "todo"
        if failed and phase == current:
            state = "stopped"
        stages.append({"phase": phase, "title": title, "desc": desc, "extra": extra if state != "todo" else "",
                       "state": state, "when": first_at.get(phase) if state != "todo" else None})
    done_count = sum(1 for s in stages if s["state"] == "done")
    current_stage = next((s for s in stages if s["state"] in ("current", "stopped")), stages[-1])
    percent = 100 if all_done else round((done_count + (0.5 if not failed else 0)) / len(stages) * 100)
    return {"stages": stages, "current": current_stage, "percent": min(percent, 100), "failed": failed}


# Müşteriye gösterilen kısa durum etiketi + rozet rengi sınıfı
def status_tone(status):
    if status in (S.READY, S.DELIVERED):
        return "ok"
    if status in (S.UNREPAIRABLE, S.CANCELLED):
        return "bad"
    if status in (S.WAITING_APPROVAL, S.WAITING_PART, S.AWAITING_CARGO):
        return "warn"
    return "info"


def status_note(device):
    """Ana sayfa kartındaki «Son durum» cümlesi."""
    when = device.received_at
    notes = {
        S.PRE_REGISTERED: t("zaman.on_kaydiniz_alindi_cihazinizi_servise"),
        S.AWAITING_CARGO: t("zaman.cihazinizi_kargo_sirketine_vereceginiz_a"),
        S.IN_TRANSIT: t("zaman.cihaz_kargoda_ve_servise_ulastiginda"),
        S.RECEIVED: t("zaman.cihaziniz_servise_ulasti_ve_teslim"),
        S.DIAGNOSING: t("zaman.teknisyen_kontrol_ediyor", tarih=f"{when:%d.%m.%Y}"),
        S.WAITING_APPROVAL: t("zaman.onarim_icin_onayiniz_bekleniyor_kayit"),
        S.WAITING_PART: t("zaman.onarim_icin_gereken_parca_bekleniyor"),
        S.REPAIRING: t("zaman.cihaziniz_onarim_asamasinda"),
        S.TESTING: t("zaman.onarim_tamamlandi_cihaziniz_son_testlerd"),
        S.READY: t("zaman.cihaziniz_hazir"),
        S.RETURN_SHIPPING: t("zaman.cihaziniz_size_geri_kargolandi"),
        S.DELIVERED: t("zaman.cihaziniz_teslim_edildi"),
        S.UNREPAIRABLE: t("zaman.cihaz_onarilamadi_ayrinti_icin_servisle"),
        S.CANCELLED: t("zaman.bu_kayit_iptal_edildi"),
    }
    return notes.get(device.status, "")
