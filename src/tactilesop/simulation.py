"""Scenario loading and checking for camera-free simulation of the rule engine.

Scenario YAML (paths are relative to the scenario file):

    name: wrong_reagent
    description: ...
    protocol: ../../protocols/pbs_1x_1L.yaml
    inventory: ../../protocols/demo_labels.yaml     # label key -> QR payload
    today: 2026-11-30
    prelude: preludes/ready_to_weigh.yaml           # optional; its events/expected come first
    events:
      - {t: 30, type: reagent_scanned, label: SUCROSE_L2605}   # or payload: "<raw QR text>"
      - {t: 31, type: qr_scanned, label: OP_0001}              # badges, calibration and product labels
      - {t: 35, type: display_reading, value: 8.0, unit: g, source: scale}
    expected:
      - {t: 30, level: STOP, code: WRONG_REAGENT, step: weigh}
      - {t: 35, level: WARN, code: READING_UNATTRIBUTED, step: weigh, evidence: {active_reagent: null}}

`expected` must match the produced verdicts exactly, in order (t, level, code, step);
`evidence`, when given, must be a subset of the verdict's evidence; `operator`, when given, must equal
the verdict's operator (use null for "not identified yet").
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from tactilesop.perception.reagent.payload import encode_record
from tactilesop.protocol.events import Event, parse_event
from tactilesop.protocol.schema import Protocol, load_protocol
from tactilesop.rules.engine import RuleEngine, Verdict


@dataclass
class Scenario:
    name: str
    description: str
    protocol: Protocol
    today: date
    events: list[Event]
    expected: list[dict[str, Any]] = field(default_factory=list)


def load_inventory(path: str | Path) -> dict[str, dict]:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)["labels"]


LABEL_ONLY_KEYS = ("type", "substitute")  # printed on the label but not part of the QR payload


def label_payload(entry: dict) -> str:
    fields = {k: (v if not isinstance(v, (int, float)) else str(v)) for k, v in entry.items()
              if k not in LABEL_ONLY_KEYS}
    return encode_record(entry.get("type", "reagent"), fields)


def _read(path: Path) -> tuple[dict, list[dict], list[dict]]:
    with open(path, encoding="utf-8") as f:
        doc = yaml.safe_load(f) or {}
    events, expected = [], []
    if doc.get("prelude"):
        _, pe, px = _read(path.parent / doc["prelude"])
        events += pe
        expected += px
    events += doc.get("events") or []
    expected += doc.get("expected") or []
    return doc, events, expected


def load_scenario(path: str | Path) -> Scenario:
    path = Path(path)
    doc, raw_events, expected = _read(path)
    protocol = load_protocol(path.parent / doc["protocol"])
    inventory = load_inventory(path.parent / doc["inventory"]) if doc.get("inventory") else {}
    events = []
    for raw in raw_events:
        d = dict(raw)
        d["ts"] = float(d.pop("t"))
        if "label" in d:
            d["payload"] = label_payload(inventory[d.pop("label")])
        events.append(parse_event(d))
    today = doc["today"] if isinstance(doc["today"], date) else date.fromisoformat(str(doc["today"]))
    return Scenario(doc.get("name", path.stem), doc.get("description", ""), protocol, today, events, expected)


def run_scenario(sc: Scenario) -> list[Verdict]:
    return RuleEngine(sc.protocol, sc.today).run(sc.events)


def compare(verdicts: list[Verdict], expected: list[dict[str, Any]]) -> list[str]:
    """Return human-readable mismatches (empty list = exact match)."""
    problems = []
    for i in range(max(len(verdicts), len(expected))):
        v = verdicts[i] if i < len(verdicts) else None
        x = expected[i] if i < len(expected) else None
        if v is None:
            problems.append(f"#{i}: missing verdict, expected {x}")
            continue
        got = (v.ts, v.level.value, v.reason_code, v.step_id)
        if x is None:
            problems.append(f"#{i}: unexpected verdict {got}")
            continue
        want = (float(x["t"]), x["level"], x["code"], x["step"])
        if got != want:
            problems.append(f"#{i}: got {got}, expected {want}")
            continue
        if "operator" in x and v.operator != x["operator"]:
            problems.append(f"#{i} {v.reason_code}: operator = {v.operator!r}, expected {x['operator']!r}")
        for k, val in (x.get("evidence") or {}).items():
            if v.evidence.get(k) != val:
                problems.append(f"#{i} {v.reason_code}: evidence[{k!r}] = {v.evidence.get(k)!r}, expected {val!r}")
    return problems
