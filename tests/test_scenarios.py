"""Scenario files must match their expected verdicts exactly, and runs must be deterministic."""
from pathlib import Path

import pytest

from tactilesop.simulation import compare, load_scenario, run_scenario

SCENARIO_DIR = Path(__file__).parent / "scenarios"
SCENARIOS = sorted(SCENARIO_DIR.glob("*.yaml"))
REQUIRED = {"normal_flow", "wrong_reagent", "expired_lot", "missing_gloves", "overweight", "step_skip",
            "ph_out_of_range", "short_wait"}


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
