"""Deterministic rule engine: protocol state machine + events -> verdicts.

- Same protocol, same `today`, same event sequence -> same verdicts (no clocks, no randomness).
- Every verdict carries a rule id/version, a reason code, the step it was judged in, and evidence.
- `step_id` is the step the engine was in when the event arrived (before any transition).
- Rule table: docs/RULES.md (kept in sync with RULES / REASONS below; checked by tests).
"""
from __future__ import annotations

import json
from datetime import date
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict

from tactilesop.perception.reagent.payload import PayloadError, ReagentPayload, parse_payload
from tactilesop.protocol.events import (DisplayReading, Event, PpeObserved, ReagentScanned, TimerTick,
                                        UserBack, UserNext)
from tactilesop.protocol.schema import UNIT_DIMENSIONS, Checkpoint, Protocol, Step

ENGINE_VERSION = "0.1.0"


class Level(str, Enum):
    OK = "OK"
    WARN = "WARN"
    STOP = "STOP"


# rule_id -> version
RULES: dict[str, str] = {
    "R-QR-01": "1",    # QR payload validity
    "R-REA-01": "1",   # reagent expiry
    "R-REA-02": "1",   # reagent identity for the current step
    "R-SEQ-01": "1",   # activity that belongs to a later step
    "R-SEQ-02": "1",   # step transition gate (user_next)
    "R-SEQ-03": "1",   # going back (user_back)
    "R-PPE-01": "1",   # PPE presence
    "R-VAL-01": "1",   # checkpoint value range
    "R-VAL-02": "1",   # unit match
    "R-VAL-03": "1",   # reading attribution
    "R-TIME-01": "1",  # minimum wait
    "R-TIME-02": "1",  # maximum hold
}

# reason_code -> (rule_id, level, guidance class)
REASONS: dict[str, tuple[str, Level, str]] = {
    "QR_PARSE_ERROR":          ("R-QR-01", Level.WARN, "rescan"),
    "QR_CHECKSUM_MISMATCH":    ("R-QR-01", Level.WARN, "rescan"),
    "QR_FIELD_MISSING":        ("R-QR-01", Level.WARN, "rescan"),
    "REAGENT_EXPIRED":         ("R-REA-01", Level.STOP, "replace_reagent"),
    "WRONG_REAGENT":           ("R-REA-02", Level.STOP, "replace_reagent"),
    "REAGENT_ACCEPTED":        ("R-REA-02", Level.OK, "confirm"),
    "STEP_OUT_OF_ORDER":       ("R-SEQ-01", Level.STOP, "return_to_step"),
    "CHECKPOINT_INCOMPLETE":   ("R-SEQ-02", Level.STOP, "complete_step"),
    "STEP_ADVANCED":           ("R-SEQ-02", Level.OK, "confirm"),
    "PROTOCOL_COMPLETE":       ("R-SEQ-02", Level.OK, "confirm"),
    "STEP_BACK":               ("R-SEQ-03", Level.OK, "confirm"),
    "NO_PREVIOUS_STEP":        ("R-SEQ-03", Level.WARN, "info"),
    "PPE_MISSING":             ("R-PPE-01", Level.STOP, "fix_ppe"),
    "PPE_UNCONFIRMED":         ("R-PPE-01", Level.STOP, "fix_ppe"),
    "PPE_CONFIRMED":           ("R-PPE-01", Level.OK, "confirm"),
    "CHECKPOINT_MET":          ("R-VAL-01", Level.OK, "confirm"),
    "VALUE_OUT_OF_RANGE":      ("R-VAL-01", Level.WARN, "adjust_value"),
    "UNIT_MISMATCH":           ("R-VAL-02", Level.WARN, "check_unit"),
    "READING_UNATTRIBUTED":    ("R-VAL-03", Level.WARN, "scan_reagent"),
    "MIN_WAIT_NOT_MET":        ("R-TIME-01", Level.STOP, "wait"),
    "MAX_HOLD_EXCEEDED":       ("R-TIME-02", Level.WARN, "proceed_now"),
}

_EPS = 1e-9


class Verdict(BaseModel):
    model_config = ConfigDict(frozen=True)
    ts: float
    level: Level
    reason_code: str
    step_id: str | None
    rule_id: str
    rule_version: str
    guidance: str
    evidence: dict[str, Any]

    def to_json(self) -> str:
        return json.dumps(self.model_dump(mode="json"), sort_keys=True, ensure_ascii=False)


class RuleEngine:
    def __init__(self, protocol: Protocol, today: date, start_ts: float = 0.0):
        self.protocol = protocol
        self.today = today
        self.idx = 0
        self.completed: set[str] = set()
        self.finished = False
        self.entered_at = start_ts
        self.last_ts = start_ts
        self.max_hold_reported = False
        self.active_reagent: str | None = None
        self.active_payload: ReagentPayload | None = None
        self.scanned: dict[str, set[str]] = {s.id: set() for s in protocol.steps}
        self.met: set[str] = set()                  # checkpoint ids currently within range
        self.readings: dict[str, dict] = {}         # checkpoint id -> last reading evidence
        self.ppe: dict[str, bool] = {}              # latest confident observation per item

    # --- public -------------------------------------------------------------------------
    @property
    def step(self) -> Step:
        return self.protocol.steps[self.idx]

    def process(self, event: Event) -> list[Verdict]:
        if event.ts < self.last_ts:
            raise ValueError(f"event ts {event.ts} is earlier than previous ts {self.last_ts}")
        self.last_ts = event.ts
        if self.finished:
            return []
        out = self._check_max_hold(event.ts)
        if isinstance(event, ReagentScanned):
            out += self._on_reagent(event)
        elif isinstance(event, DisplayReading):
            out += self._on_reading(event)
        elif isinstance(event, PpeObserved):
            out += self._on_ppe(event)
        elif isinstance(event, UserNext):
            out += self._on_next(event)
        elif isinstance(event, UserBack):
            out += self._on_back(event)
        elif isinstance(event, TimerTick):
            pass
        return out

    def run(self, events: list[Event]) -> list[Verdict]:
        out: list[Verdict] = []
        for e in events:
            out += self.process(e)
        return out

    # --- helpers ------------------------------------------------------------------------
    def _v(self, ts: float, code: str, **evidence: Any) -> Verdict:
        rule_id, level, guidance = REASONS[code]
        return Verdict(ts=ts, level=level, reason_code=code, step_id=self.step.id, rule_id=rule_id,
                       rule_version=RULES[rule_id], guidance=guidance, evidence=evidence)

    def _enter(self, idx: int, ts: float) -> None:
        self.idx = idx
        self.entered_at = ts
        self.max_hold_reported = False
        self.active_reagent = None
        self.active_payload = None

    def _future_steps(self) -> list[Step]:
        return [s for s in self.protocol.steps[self.idx + 1:] if s.id not in self.completed]

    # --- R-TIME-02 ----------------------------------------------------------------------
    def _check_max_hold(self, ts: float) -> list[Verdict]:
        t = self.step.time
        if t is None or t.max_hold_s is None or self.max_hold_reported:
            return []
        elapsed = ts - self.entered_at
        if elapsed > t.max_hold_s + _EPS:
            self.max_hold_reported = True
            return [self._v(ts, "MAX_HOLD_EXCEEDED", elapsed_s=round(elapsed, 3), max_hold_s=t.max_hold_s)]
        return []

    # --- reagents: R-QR-01, R-REA-01, R-REA-02, R-SEQ-01 ---------------------------------
    def _on_reagent(self, e: ReagentScanned) -> list[Verdict]:
        p = parse_payload(e.payload)
        if isinstance(p, PayloadError):
            self.active_reagent = self.active_payload = None
            return [self._v(e.ts, p.reason_code, detail=p.detail)]
        info = p.to_dict()
        out: list[Verdict] = []
        if p.expiry < self.today:
            out.append(self._v(e.ts, "REAGENT_EXPIRED", reagent=info, today=self.today.isoformat()))
        step = self.step
        if p.reagent_id not in step.allowed_reagents:
            later = [s.id for s in self._future_steps() if p.reagent_id in s.allowed_reagents]
            if later:
                out.append(self._v(e.ts, "STEP_OUT_OF_ORDER", reagent=info, belongs_to=later[0],
                                   missing_steps=self._missing_before(later[0])))
            else:
                used_in = [s.id for s in self.protocol.steps if p.reagent_id in s.allowed_reagents]
                out.append(self._v(e.ts, "WRONG_REAGENT", reagent=info, allowed=list(step.allowed_reagents),
                                   used_in_steps=used_in))
        if out:
            self.active_reagent = self.active_payload = None
            return out
        self.active_reagent, self.active_payload = p.reagent_id, p
        self.scanned[step.id].add(p.reagent_id)
        return [self._v(e.ts, "REAGENT_ACCEPTED", reagent=info)]

    def _missing_before(self, step_id: str) -> list[str]:
        """Steps that are not complete and come before `step_id` (including the current one)."""
        end = self.protocol.step_index(step_id)
        return [s.id for s in self.protocol.steps[:end] if s.id not in self.completed]

    # --- readings: R-VAL-01..03, R-SEQ-01 ------------------------------------------------
    def _on_reading(self, e: DisplayReading) -> list[Verdict]:
        reading = {"value": e.value, "unit": e.unit, "source": e.source}
        dim = UNIT_DIMENSIONS.get(e.unit)
        if dim is None:
            return [self._v(e.ts, "UNIT_MISMATCH", reading=reading, checkpoint=None,
                            detail=f"unknown unit {e.unit!r}")]
        candidates = [c for c in self.step.checkpoints if c.dimension == dim]
        if not candidates:
            later = [s.id for s in self._future_steps() if any(c.dimension == dim for c in s.checkpoints)]
            if later:
                return [self._v(e.ts, "STEP_OUT_OF_ORDER", reading=reading, belongs_to=later[0],
                                missing_steps=self._missing_before(later[0]))]
            return [self._v(e.ts, "READING_UNATTRIBUTED", reading=reading,
                            detail=f"no {dim} checkpoint in this step")]
        cp: Checkpoint | None
        if candidates[0].reagent_id is not None:
            cp = next((c for c in candidates if c.reagent_id == self.active_reagent), None)
            if cp is None:
                return [self._v(e.ts, "READING_UNATTRIBUTED", reading=reading, active_reagent=self.active_reagent,
                                detail="scan the reagent being weighed first")]
        else:
            cp = candidates[0]
        target = {"checkpoint": cp.id, "target": cp.target, "tolerance": cp.tolerance, "unit": cp.unit}
        if e.unit != cp.unit:
            self.met.discard(cp.id)
            return [self._v(e.ts, "UNIT_MISMATCH", reading=reading, **target,
                            detail=f"expected {cp.unit}, got {e.unit}")]
        self.readings[cp.id] = reading
        deviation = round(e.value - cp.target, 9)
        if abs(deviation) <= cp.tolerance + _EPS:
            self.met.add(cp.id)
            return [self._v(e.ts, "CHECKPOINT_MET", reading=reading, **target, deviation=deviation)]
        self.met.discard(cp.id)
        return [self._v(e.ts, "VALUE_OUT_OF_RANGE", reading=reading, **target, deviation=deviation,
                        direction="over" if deviation > 0 else "under")]

    # --- PPE: R-PPE-01 ------------------------------------------------------------------
    def _on_ppe(self, e: PpeObserved) -> list[Verdict]:
        if e.confidence < self.protocol.settings.ppe_min_confidence:
            return []  # low-confidence observations do not change state
        prev = self.ppe.get(e.item)
        self.ppe[e.item] = e.present
        if prev == e.present:
            return []  # verdicts only on state change
        obs = {"item": e.item, "present": e.present, "confidence": e.confidence}
        if e.present:
            return [self._v(e.ts, "PPE_CONFIRMED", observation=obs)]
        if e.item in self.step.required_ppe:
            return [self._v(e.ts, "PPE_MISSING", items=[e.item], observation=obs)]
        return []

    # --- transitions: R-SEQ-02, R-SEQ-03, R-TIME-01, R-PPE-01 ----------------------------
    def _on_next(self, e: UserNext) -> list[Verdict]:
        step = self.step
        nxt = self.protocol.steps[self.idx + 1] if self.idx + 1 < len(self.protocol.steps) else None
        out: list[Verdict] = []
        missing_scans = [r for r in step.required_scans if r not in self.scanned[step.id]]
        missing_cps = [c.id for c in step.checkpoints if c.id not in self.met]
        if missing_scans or missing_cps:
            out.append(self._v(e.ts, "CHECKPOINT_INCOMPLETE", missing_scans=missing_scans,
                               missing_checkpoints=missing_cps))
        if step.time and step.time.min_wait_s is not None:
            elapsed = e.ts - self.entered_at
            if elapsed + _EPS < step.time.min_wait_s:
                out.append(self._v(e.ts, "MIN_WAIT_NOT_MET", elapsed_s=round(elapsed, 3),
                                   min_wait_s=step.time.min_wait_s,
                                   remaining_s=round(step.time.min_wait_s - elapsed, 3)))
        needed = list(dict.fromkeys(step.required_ppe + (nxt.required_ppe if nxt else [])))
        absent = [i for i in needed if self.ppe.get(i) is False]
        unknown = [i for i in needed if i not in self.ppe]
        if absent:
            out.append(self._v(e.ts, "PPE_MISSING", items=absent))
        if unknown:
            out.append(self._v(e.ts, "PPE_UNCONFIRMED", items=unknown))
        if out:
            return out
        self.completed.add(step.id)
        if nxt is None:
            self.finished = True
            return [self._v(e.ts, "PROTOCOL_COMPLETE", completed=[s.id for s in self.protocol.steps])]
        verdict = self._v(e.ts, "STEP_ADVANCED", **{"from": step.id, "to": nxt.id})
        self._enter(self.idx + 1, e.ts)
        return [verdict]

    def _on_back(self, e: UserBack) -> list[Verdict]:
        if self.idx == 0:
            return [self._v(e.ts, "NO_PREVIOUS_STEP")]
        prev = self.protocol.steps[self.idx - 1]
        verdict = self._v(e.ts, "STEP_BACK", **{"from": self.step.id, "to": prev.id})
        self.completed.discard(prev.id)
        self._enter(self.idx - 1, e.ts)
        return [verdict]
