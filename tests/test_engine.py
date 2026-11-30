"""Engine rules not covered by the scenario files (edge cases and less common paths)."""
from datetime import date
from pathlib import Path

import pytest

from tactilesop.perception.reagent.payload import checksum, encode_payload, encode_record
from tactilesop.protocol.events import (DisplayReading, PpeObserved, QrScanned, ReagentScanned, TimerTick,
                                        UserBack, UserNext)
from tactilesop.protocol.schema import load_protocol
from tactilesop.rules.engine import Level, RuleEngine

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = load_protocol(ROOT / "protocols" / "pbs_1x_1L.yaml")
TODAY = date(2026, 11, 30)
OPERATOR = encode_record("operator", {"operator": "OP-0001"})
CALIBRATION = encode_record("calibration", {"equipment_id": "PHM-01", "equipment_type": "ph_meter",
                                            "cal_date": "2026-11-15", "cal_due": "2026-12-15"})
PRODUCT = encode_record("product", {"product": "1X PBS", "batch": "B1", "prep_date": "2026-11-30",
                                    "use_by": "2026-12-30", "operator": "OP-0001"})
RECORD_PAYLOADS = {"operator": OPERATOR, "calibration": CALIBRATION, "product": PRODUCT}


def scan(ts, rid, exp="2027-06-30"):
    return ReagentScanned(ts=ts, payload=encode_payload(rid, rid.title(), "L1", exp))


def reading(ts, value, unit):
    return DisplayReading(ts=ts, value=value, unit=unit, source="test")


def engine_at(step_id: str) -> RuleEngine:
    """Engine advanced to `step_id` through the gates, with every earlier requirement satisfied."""
    e = RuleEngine(PROTOCOL, TODAY)
    e.run([PpeObserved(ts=0, item=i, present=True, confidence=0.9) for i in ("gloves", "lab_coat", "goggles")])
    t = 1.0
    for s in PROTOCOL.steps:
        if s.id == step_id:
            return e
        for k in s.required_records:
            e.process(QrScanned(ts=t, payload=RECORD_PAYLOADS[k])); t += 1
        for r in s.required_scans:
            e.process(scan(t, r)); t += 1
        for c in s.checkpoints:
            if c.reagent_id:
                e.process(scan(t, c.reagent_id)); t += 1
            if c.tare_required:
                e.process(reading(t, 0.0, "g")); t += 1
            e.process(reading(t, c.target, c.unit)); t += 1
        if s.time and s.time.min_wait_s:
            t += s.time.min_wait_s
        v = e.process(UserNext(ts=t)); t += 1
        assert v[-1].reason_code == "STEP_ADVANCED", v
    raise AssertionError(step_id)


def codes(verdicts):
    return [v.reason_code for v in verdicts]


def test_full_run_through_helper_completes():
    e = engine_at("label")
    assert codes(e.process(QrScanned(ts=e.last_ts + 1, payload=PRODUCT))) == ["PRODUCT_LABEL_CONFIRMED"]
    assert codes(e.process(UserNext(ts=e.last_ts + 1))) == ["PROTOCOL_COMPLETE"]


def test_every_verdict_carries_operator_once_identified():
    e = RuleEngine(PROTOCOL, TODAY)
    v1 = e.process(UserNext(ts=0))
    v2 = e.process(QrScanned(ts=1, payload=OPERATOR))
    assert v1[0].operator is None and v2[0].operator == "OP-0001"


def test_expiry_day_itself_is_valid_and_day_after_is_expired():
    e = engine_at("reagent_check")
    assert codes(e.process(scan(500, "NACL", exp="2026-11-30"))) == ["REAGENT_ACCEPTED"]
    assert codes(e.process(scan(501, "KCL", exp="2026-11-29"))) == ["REAGENT_EXPIRED"]


def test_expired_and_wrong_reagent_reports_both():
    e = engine_at("weigh")
    assert codes(e.process(scan(500, "SUCROSE", exp="2020-01-01"))) == ["REAGENT_EXPIRED", "WRONG_REAGENT"]


def test_calibration_due_day_is_valid_and_wrong_and_expired_reports_both():
    e = engine_at("ph_meter_check")
    due_today = encode_record("calibration", {"equipment_id": "PHM-01", "equipment_type": "ph_meter",
                                              "cal_date": "2026-11-01", "cal_due": "2026-11-30"})
    assert codes(e.process(QrScanned(ts=e.last_ts + 1, payload=due_today))) == ["CALIBRATION_CONFIRMED"]
    bad = encode_record("calibration", {"equipment_id": "SC-1", "equipment_type": "scale",
                                        "cal_date": "2025-01-01", "cal_due": "2025-06-01"})
    v = e.process(QrScanned(ts=e.last_ts + 1, payload=bad))
    assert codes(v) == ["CALIBRATION_WRONG_EQUIPMENT", "CALIBRATION_EXPIRED"]
    # the last scanned label is the one that counts
    assert e.process(UserNext(ts=e.last_ts + 1))[0].evidence["missing_records"] == ["calibration"]


def test_product_label_both_fields_mismatch():
    e = engine_at("label")
    p = encode_record("product", {"product": "1X PBS", "batch": "B", "prep_date": "2026-11-01",
                                  "use_by": "2026-12-01", "operator": "OP-0009"})
    v = e.process(QrScanned(ts=e.last_ts + 1, payload=p))
    assert codes(v) == ["PRODUCT_LABEL_MISMATCH"] and v[0].evidence["mismatched"] == ["operator", "prep_date"]


@pytest.mark.parametrize("payload, code", [
    ("not a tsop code", "QR_PARSE_ERROR"),
    ("TSOP1|id=NACL|name=N|lot=L|exp=2027-01-01|ck=00000000", "QR_CHECKSUM_MISMATCH"),
    ("TSOP1|id=NACL|name=N|exp=2027-01-01|ck=" + checksum("TSOP1|id=NACL|name=N|exp=2027-01-01"), "QR_FIELD_MISSING"),
])
def test_bad_qr_is_warn_rescan_and_clears_active_reagent(payload, code):
    e = engine_at("weigh")
    e.process(scan(500, "NACL"))
    e.process(reading(501, 0.0, "g"))
    v = e.process(ReagentScanned(ts=502, payload=payload))
    assert codes(v) == [code] and v[0].level == Level.WARN and v[0].guidance == "rescan"
    assert codes(e.process(reading(503, 8.0, "g"))) == ["READING_UNATTRIBUTED"]


def test_unit_mismatch_does_not_satisfy_checkpoint():
    e = engine_at("weigh")
    e.process(scan(500, "NACL"))
    e.process(reading(501, 0.0, "g"))
    assert codes(e.process(reading(502, 8000, "mg"))) == ["UNIT_MISMATCH"]
    gate = e.process(UserNext(ts=503))
    assert codes(gate) == ["CHECKPOINT_INCOMPLETE"] and "mass_nacl" in gate[0].evidence["missing_checkpoints"]


def test_unlocked_out_of_range_reading_revokes_but_user_next_locks():
    e = engine_at("ph_adjust")
    assert codes(e.process(reading(1000, 7.40, "pH"))) == ["CHECKPOINT_MET"]
    assert codes(e.process(reading(1001, 7.20, "pH"))) == ["VALUE_OUT_OF_RANGE"]
    assert codes(e.process(reading(1002, 7.41, "pH"))) == ["CHECKPOINT_MET"]
    e.process(PpeObserved(ts=1003, item="gloves", present=False, confidence=0.9))
    assert codes(e.process(UserNext(ts=1004))) == ["PPE_MISSING"]          # gate fails, but met values lock
    assert codes(e.process(reading(1005, 7.10, "pH"))) == ["CHECKPOINT_LOCKED"]


def test_reagent_scan_does_not_lock_unbound_checkpoints():
    e = engine_at("ph_adjust")
    e.process(reading(1000, 7.40, "pH"))
    e.process(scan(1001, "HCL"))
    assert codes(e.process(reading(1002, 7.20, "pH"))) == ["VALUE_OUT_OF_RANGE"]


def test_scanning_a_different_reagent_locks_previous_weighing():
    e = engine_at("weigh")
    e.run([scan(500, "NACL"), reading(501, 0.0, "g"), reading(502, 8.0, "g"), scan(503, "KCL")])
    e.run([scan(504, "NACL"), reading(505, 0.0, "g")])
    assert codes(e.process(reading(506, 9.0, "g"))) == ["CHECKPOINT_LOCKED"]


def test_rescanning_same_reagent_allows_reweigh_before_lock():
    e = engine_at("weigh")
    e.run([scan(500, "NACL"), reading(501, 0.0, "g"), reading(502, 8.0, "g")])
    e.run([scan(503, "NACL"), reading(504, 0.0, "g")])
    assert codes(e.process(reading(505, 8.6, "g"))) == ["VALUE_OUT_OF_RANGE"]


def test_zero_threshold_is_strict():
    e = engine_at("weigh")
    e.process(scan(500, "KCL"))
    assert codes(e.process(reading(501, 0.019, "g"))) == ["TARE_CONFIRMED"]
    assert codes(e.process(reading(502, 0.02, "g"))) == ["VALUE_OUT_OF_RANGE"]


def test_tolerance_boundary_is_inclusive():
    e = engine_at("ph_adjust")
    assert codes(e.process(reading(1000, 7.45, "pH"))) == ["CHECKPOINT_MET"]
    assert codes(e.process(reading(1001, 7.351, "pH"))) == ["CHECKPOINT_MET"]
    assert codes(e.process(reading(1002, 7.3499, "pH"))) == ["VALUE_OUT_OF_RANGE"]


def test_reading_from_completed_step_is_unattributed():
    e = engine_at("ph_adjust")
    assert codes(e.process(reading(1000, 8.0, "g"))) == ["READING_UNATTRIBUTED"]


def test_ppe_unconfirmed_at_gate():
    e = RuleEngine(PROTOCOL, TODAY)
    e.process(QrScanned(ts=0, payload=OPERATOR))
    e.process(PpeObserved(ts=1, item="gloves", present=True, confidence=0.9))
    v = e.process(UserNext(ts=2))
    assert codes(v) == ["PPE_UNCONFIRMED"] and v[0].evidence["items"] == ["lab_coat", "goggles"]
    assert e.step.id == "operator_id"


def test_start_only_items_are_latched_after_confirmation():
    e = engine_at("weigh")
    assert e.process(PpeObserved(ts=500, item="goggles", present=False, confidence=0.99)) == []
    assert e.process(PpeObserved(ts=501, item="lab_coat", present=False, confidence=0.99)) == []
    assert codes(e.process(PpeObserved(ts=502, item="gloves", present=False, confidence=0.99))) == ["PPE_MISSING"]


def test_gate_reports_all_failures_in_fixed_order():
    e = engine_at("dissolve")
    e.process(PpeObserved(ts=e.last_ts + 1, item="gloves", present=False, confidence=0.9))
    v = e.process(UserNext(ts=e.last_ts + 2))
    assert codes(v) == ["CHECKPOINT_INCOMPLETE", "MIN_WAIT_NOT_MET", "PPE_MISSING"]
    assert e.step.id == "dissolve"


def test_ppe_absent_for_item_not_required_now_is_silent():
    e = engine_at("label")  # label requires only lab_coat
    assert e.process(PpeObserved(ts=e.last_ts + 1, item="gloves", present=False, confidence=0.9)) == []


def test_max_hold_reported_once_via_timer_tick():
    e = engine_at("label")
    t0 = e.entered_at
    assert e.process(TimerTick(ts=t0 + 3600)) == []
    v = e.process(TimerTick(ts=t0 + 3601))
    assert codes(v) == ["MAX_HOLD_EXCEEDED"] and v[0].level == Level.WARN
    assert e.process(TimerTick(ts=t0 + 4000)) == []


def test_overshoot_counter_resets_on_step_entry():
    e = engine_at("ph_adjust")
    e.run([scan(1000, "NAOH"), scan(1001, "HCL")])               # one switch
    e.process(UserBack(ts=1002))
    e.process(QrScanned(ts=1003, payload=CALIBRATION))
    e.process(UserNext(ts=1004))
    assert codes(e.process(scan(1005, "NAOH"))) == ["REAGENT_ACCEPTED"]  # fresh count: no switch yet


def test_events_after_completion_are_ignored():
    e = engine_at("label")
    e.process(QrScanned(ts=e.last_ts + 1, payload=PRODUCT))
    assert codes(e.process(UserNext(ts=e.last_ts + 1))) == ["PROTOCOL_COMPLETE"]
    assert e.process(PpeObserved(ts=e.last_ts + 1, item="gloves", present=False, confidence=0.9)) == []


def test_decreasing_timestamp_raises():
    e = RuleEngine(PROTOCOL, TODAY)
    e.process(TimerTick(ts=10))
    with pytest.raises(ValueError):
        e.process(TimerTick(ts=9))


def test_every_verdict_has_rule_metadata():
    e = engine_at("weigh")
    for v in e.process(scan(500, "SUCROSE")) + e.process(UserNext(ts=501)):
        assert v.rule_id and v.rule_version and v.guidance and v.step_id == "weigh" and v.operator == "OP-0001"
