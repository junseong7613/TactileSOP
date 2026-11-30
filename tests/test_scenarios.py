"""Scenario files must match their expected verdicts exactly, and runs must be deterministic."""
from pathlib import Path

import pytest

from tactilesop.rules.engine import REASONS, RULES
from tactilesop.simulation import compare, load_scenario, run_scenario

SCENARIO_DIR = Path(__file__).parent / "scenarios"
SCENARIOS = sorted(SCENARIO_DIR.glob("*.yaml"))
REQUIRED = {"normal_flow", "wrong_reagent", "expired_lot", "missing_gloves", "overweight", "step_skip",
            "ph_out_of_range", "short_wait", "transfer_keeps_pass", "tare_missing", "unit_mismatch", "no_operator",
            "user_back", "calibration_expired", "product_label", "ph_overshoot", "bad_qr", "max_hold"}


def test_required_scenarios_exist():
    assert REQUIRED <= {p.stem for p in SCENARIOS}


@pytest.mark.parametrize("path", SCENARIOS, ids=lambda p: p.stem)
def test_scenario_matches_expected(path):
    sc = load_scenario(path)
    assert sc.expected, "scenario has no expected verdicts"
    problems = compare(run_scenario(sc), sc.expected)
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("path", SCENARIOS, ids=lambda p: p.stem)
def test_scenario_is_deterministic(path):
    runs = [[v.to_json() for v in run_scenario(load_scenario(path))] for _ in range(3)]
    assert runs[0] == runs[1] == runs[2]


def test_normal_flow_has_no_warn_or_stop():
    verdicts = run_scenario(load_scenario(SCENARIO_DIR / "normal_flow.yaml"))
    assert {v.level.value for v in verdicts} == {"OK"}
    assert verdicts[-1].reason_code == "PROTOCOL_COMPLETE"


def test_every_rule_and_reason_code_is_exercised_by_a_scenario():
    seen = {x["code"] for p in SCENARIOS for x in load_scenario(p).expected}
    assert set(REASONS) - seen == set(), "reason codes without a scenario"
    assert set(RULES) - {REASONS[c][0] for c in seen} == set(), "rules without a scenario"
