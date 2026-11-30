from pathlib import Path

import pytest
from pydantic import ValidationError

from tactilesop.protocol.schema import Protocol, load_protocol

ROOT = Path(__file__).resolve().parents[1]


def test_pbs_protocol_loads():
    p = load_protocol(ROOT / "protocols" / "pbs_1x_1L.yaml")
    assert [s.id for s in p.steps] == ["operator_id", "ppe_check", "reagent_check", "weigh", "dissolve",
                                      "ph_meter_check", "ph_adjust", "bring_to_volume", "mix", "label"]
    assert p.settings.ppe_check == {"gloves": "continuous", "lab_coat": "start_only", "goggles": "start_only"}
    assert p.steps[p.step_index("mix")].time.min_wait_s == 30
    weigh = p.steps[p.step_index("weigh")]
    targets = {c.reagent_id: (c.target, c.unit) for c in weigh.checkpoints}
    assert targets == {"NACL": (8.0, "g"), "KCL": (0.2, "g"), "NA2HPO4": (1.44, "g"), "KH2PO4": (0.24, "g")}
    ph = p.steps[p.step_index("ph_adjust")].checkpoints[0]
    assert (ph.target, ph.unit) == (7.4, "pH")


def _base(**step_overrides):
    step = {"id": "s1", "title": "t"}
    step.update(step_overrides)
    return {"id": "p", "title": "t", "version": "1", "reagents": [{"id": "A", "name": "a"}, {"id": "B", "name": "b"}],
            "steps": [step]}


@pytest.mark.parametrize("override, msg", [
    ({"prerequisites": ["s2"]}, "earlier step"),
    ({"allowed_reagents": ["Z"]}, "unknown reagent"),
    ({"required_scans": ["A"]}, "not in allowed_reagents"),
    ({"required_ppe": ["helmet"]}, "unknown PPE"),
    ({"checkpoints": [{"id": "c", "quantity": "m", "target": 1, "tolerance": 0.1, "unit": "lb"}]}, "unknown unit"),
    ({"allowed_reagents": ["A"], "checkpoints": [
        {"id": "c1", "quantity": "m", "target": 1, "tolerance": 0.1, "unit": "g", "reagent_id": "A"},
        {"id": "c2", "quantity": "m", "target": 1, "tolerance": 0.1, "unit": "g"}]}, "mixes"),
    ({"checkpoints": [
        {"id": "c1", "quantity": "v", "target": 1, "tolerance": 0.1, "unit": "mL"},
        {"id": "c2", "quantity": "v", "target": 2, "tolerance": 0.1, "unit": "L"}]}, "more than one unbound"),
    ({"time": {"min_wait_s": 10, "max_hold_s": 5}}, "min_wait_s"),
    ({"unexpected": 1}, "Extra inputs"),
    ({"required_records": ["calibration"]}, "calibration_equipment_type"),
    ({"calibration_equipment_type": "ph_meter"}, "calibration_equipment_type"),
    ({"required_records": ["badge"]}, "required_records"),
    ({"allowed_reagents": ["A"], "overshoot_guard": {"reagents": ["A", "B"]}}, "overshoot_guard"),
    ({"allowed_reagents": ["A"], "checkpoints": [
        {"id": "c", "quantity": "m", "target": 1, "tolerance": 0.1, "unit": "mg", "reagent_id": "A",
         "tare_required": True}]}, "tare_required needs unit g"),
    ({"checkpoints": [
        {"id": "c", "quantity": "m", "target": 1, "tolerance": 0.1, "unit": "g", "tare_required": True}]},
     "tare_required needs reagent_id"),
])
def test_invalid_protocols_are_rejected(override, msg):
    with pytest.raises(ValidationError, match=msg):
        Protocol.model_validate(_base(**override))


def test_duplicate_step_ids_rejected():
    d = _base()
    d["steps"].append({"id": "s1", "title": "again"})
    with pytest.raises(ValidationError, match="duplicate step id"):
        Protocol.model_validate(d)


@pytest.mark.parametrize("ppe_check", [
    {"gloves": "continuous", "lab_coat": "start_only"},                                   # item missing
    {"gloves": "always", "lab_coat": "start_only", "goggles": "start_only"},              # bad mode
])
def test_invalid_ppe_check_settings(ppe_check):
    d = _base()
    d["settings"] = {"ppe_check": ppe_check}
    with pytest.raises(ValidationError):
        Protocol.model_validate(d)
