"""Engine rules not covered by the scenario files (edge cases and less common paths)."""
from datetime import date
from pathlib import Path

import pytest

from tactilesop.perception.reagent.payload import checksum, encode_payload
from tactilesop.protocol.events import (DisplayReading, PpeObserved, ReagentScanned, TimerTick, UserBack,
                                        UserNext)
from tactilesop.protocol.schema import load_protocol
from tactilesop.rules.engine import Level, RuleEngine

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = load_protocol(ROOT / "protocols" / "pbs_1x_1L.yaml")
TODAY = date(2026, 11, 30)


def scan(ts, rid, exp="2027-06-30"):
    return ReagentScanned(ts=ts, payload=encode_payload(rid, rid.title(), "L1", exp))


def ppe_all(ts):
    return [PpeObserved(ts=ts, item=i, present=True, confidence=0.9) for i in ("gloves", "lab_coat", "goggles")]


def engine_at(step_id: str) -> RuleEngine:
    """Engine advanced to `step_id` through the gates, with every earlier requirement satisfied."""
    e = RuleEngine(PROTOCOL, TODAY)
    e.run(ppe_all(0))
    t = 1.0
    for s in PROTOCOL.steps:
        if s.id == step_id:
            return e
        for r in s.required_scans:
            e.process(scan(t, r)); t += 1
        for c in s.checkpoints:
            if c.reagent_id:
                e.process(scan(t, c.reagent_id)); t += 1
            e.process(DisplayReading(ts=t, value=c.target, unit=c.unit, source="test")); t += 1
        if s.time and s.time.min_wait_s:
            t += s.time.min_wait_s
        v = e.process(UserNext(ts=t)); t += 1
        assert v[-1].reason_code == "STEP_ADVANCED", v
    raise AssertionError(step_id)


def codes(verdicts):
    return [v.reason_code for v in verdicts]


def test_expiry_day_itself_is_valid_and_day_after_is_expired():
    e = engine_at("reagent_check")
    assert codes(e.process(scan(100, "NACL", exp="2026-11-30"))) == ["REAGENT_ACCEPTED"]
    assert codes(e.process(scan(101, "KCL", exp="2026-11-29"))) == ["REAGENT_EXPIRED"]


def test_expired_and_wrong_reagent_reports_both():
    e = engine_at("weigh")
    assert codes(e.process(scan(100, "SUCROSE", exp="2020-01-01"))) == ["REAGENT_EXPIRED", "WRONG_REAGENT"]


@pytest.mark.parametrize("payload, code", [
    ("not a tsop code", "QR_PARSE_ERROR"),
    ("TSOP1|id=NACL|name=N|lot=L|exp=2027-01-01|ck=00000000", "QR_CHECKSUM_MISMATCH"),
    ("TSOP1|id=NACL|name=N|exp=2027-01-01|ck=" + checksum("TSOP1|id=NACL|name=N|exp=2027-01-01"), "QR_FIELD_MISSING"),
])
def test_bad_qr_is_warn_rescan_and_clears_active_reagent(payload, code):
    e = engine_at("weigh")
    e.process(scan(100, "NACL"))
    v = e.process(ReagentScanned(ts=101, payload=payload))
    assert codes(v) == [code] and v[0].level == Level.WARN and v[0].guidance == "rescan"
    assert codes(e.process(DisplayReading(ts=102, value=8.0, unit="g", source="scale"))) == ["READING_UNATTRIBUTED"]


def test_unit_mismatch_no_silent_conversion():
    e = engine_at("weigh")
    e.process(scan(100, "NACL"))
    v = e.process(DisplayReading(ts=101, value=8000, unit="mg", source="scale"))
    assert codes(v) == ["UNIT_MISMATCH"] and v[0].evidence["checkpoint"] == "mass_nacl"
    gate = e.process(UserNext(ts=102))
    assert codes(gate) == ["CHECKPOINT_INCOMPLETE"] and "mass_nacl" in gate[0].evidence["missing_checkpoints"]


def test_unknown_unit():
    e = engine_at("weigh")
    v = e.process(DisplayReading(ts=100, value=1, unit="furlong", source="scale"))
    assert codes(v) == ["UNIT_MISMATCH"] and v[0].evidence["checkpoint"] is None


def test_later_out_of_range_reading_revokes_checkpoint():
    e = engine_at("ph_adjust")
    assert codes(e.process(DisplayReading(ts=1000, value=7.40, unit="pH", source="ph_meter"))) == ["CHECKPOINT_MET"]
    assert codes(e.process(DisplayReading(ts=1001, value=7.20, unit="pH", source="ph_meter"))) == ["VALUE_OUT_OF_RANGE"]
    v = e.process(UserNext(ts=1002))
    assert codes(v) == ["CHECKPOINT_INCOMPLETE"]


def test_tolerance_boundary_is_inclusive():
    e = engine_at("ph_adjust")
    assert codes(e.process(DisplayReading(ts=1000, value=7.45, unit="pH", source="ph_meter"))) == ["CHECKPOINT_MET"]
    assert codes(e.process(DisplayReading(ts=1001, value=7.351, unit="pH", source="ph_meter"))) == ["CHECKPOINT_MET"]
    assert codes(e.process(DisplayReading(ts=1002, value=7.3499, unit="pH", source="ph_meter"))) == ["VALUE_OUT_OF_RANGE"]


def test_reading_from_completed_step_is_unattributed():
    e = engine_at("ph_adjust")
    v = e.process(DisplayReading(ts=1000, value=8.0, unit="g", source="scale"))
    assert codes(v) == ["READING_UNATTRIBUTED"]


def test_ppe_unconfirmed_at_gate():
    e = RuleEngine(PROTOCOL, TODAY)
    e.process(PpeObserved(ts=0, item="gloves", present=True, confidence=0.9))
    v = e.process(UserNext(ts=1))
    assert codes(v) == ["PPE_UNCONFIRMED"] and v[0].evidence["items"] == ["lab_coat", "goggles"]
    assert e.step.id == "ppe_check"


def test_gate_reports_all_failures_in_fixed_order():
    e = engine_at("dissolve")
    e.process(PpeObserved(ts=e.last_ts + 1, item="goggles", present=False, confidence=0.9))
    v = e.process(UserNext(ts=e.last_ts + 2))
    assert codes(v) == ["CHECKPOINT_INCOMPLETE", "MIN_WAIT_NOT_MET", "PPE_MISSING"]
    assert e.step.id == "dissolve"


def test_ppe_absent_for_item_not_required_now_is_silent_until_needed():
    e = engine_at("label")  # label requires only lab_coat
    assert e.process(PpeObserved(ts=e.last_ts + 1, item="goggles", present=False, confidence=0.9)) == []


def test_max_hold_reported_once_via_timer_tick():
    e = engine_at("label")
    t0 = e.entered_at
    assert e.process(TimerTick(ts=t0 + 3600)) == []
    v = e.process(TimerTick(ts=t0 + 3601))
    assert codes(v) == ["MAX_HOLD_EXCEEDED"] and v[0].level == Level.WARN
    assert e.process(TimerTick(ts=t0 + 4000)) == []
    assert codes(e.process(UserNext(ts=t0 + 4001))) == ["PROTOCOL_COMPLETE"]


def test_user_back_reopens_previous_step():
    e = engine_at("dissolve")
    v = e.process(UserBack(ts=e.last_ts + 1))
    assert codes(v) == ["STEP_BACK"] and v[0].evidence == {"from": "dissolve", "to": "weigh"}
    assert e.step.id == "weigh" and "weigh" not in e.completed
    # earlier weighing results are kept, so the step can be completed again directly
    assert codes(e.process(UserNext(ts=e.last_ts + 1))) == ["STEP_ADVANCED"]


def test_user_back_on_first_step():
    e = RuleEngine(PROTOCOL, TODAY)
    assert codes(e.process(UserBack(ts=0))) == ["NO_PREVIOUS_STEP"]


def test_events_after_completion_are_ignored():
    e = engine_at("label")
    assert codes(e.process(UserNext(ts=e.last_ts + 1))) == ["PROTOCOL_COMPLETE"]
    assert e.process(PpeObserved(ts=e.last_ts + 1, item="lab_coat", present=False, confidence=0.9)) == []


def test_decreasing_timestamp_raises():
    e = RuleEngine(PROTOCOL, TODAY)
    e.process(TimerTick(ts=10))
    with pytest.raises(ValueError):
        e.process(TimerTick(ts=9))


def test_every_verdict_has_rule_metadata():
    e = engine_at("weigh")
    for v in e.process(scan(100, "SUCROSE")) + e.process(UserNext(ts=101)):
        assert v.rule_id and v.rule_version and v.guidance and v.step_id == "weigh"
