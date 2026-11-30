"""Deterministic rule engine: protocol state machine + events -> verdicts.

- Same protocol, same `today`, same event sequence -> same verdicts (no clocks, no randomness).
- Every verdict carries a rule id/version, a reason code, the step it was judged in, the session
  operator, and evidence.
- `step_id` is the step the engine was in when the event arrived (before any transition).
- Rule table: docs/RULES.md (kept in sync with RULES / REASONS below; checked by tests).
"""
from __future__ import annotations

import json
from datetime import date
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict

from tactilesop.perception.reagent.payload import (CalibrationPayload, OperatorPayload, PayloadError,
                                                   ProductPayload, ReagentPayload, parse_payload)
from tactilesop.protocol.events import (DisplayReading, Event, PpeObserved, QrScanned, ReagentScanned,
                                        TimerTick, UserBack, UserNext)
from tactilesop.protocol.schema import UNIT_DIMENSIONS, Checkpoint, Protocol, Step

ENGINE_VERSION = "0.2.0"


class Level(str, Enum):
    OK = "OK"
    WARN = "WARN"
    STOP = "STOP"


# rule_id -> version
RULES: dict[str, str] = {
    "R-QR-01": "1",    # QR payload validity
    "R-QR-02": "1",    # QR record not expected in this step
    "R-OP-01": "1",    # operator identification
    "R-REA-01": "1",   # reagent expiry
    "R-REA-02": "1",   # reagent identity for the current step
    "R-CAL-01": "1",   # instrument calibration
    "R-LBL-01": "1",   # product label
    "R-SEQ-01": "2",   # activity that belongs to a later step
    "R-SEQ-02": "2",   # step transition gate (user_next)
    "R-SEQ-03": "2",   # going back (user_back)
    "R-PPE-01": "2",   # PPE presence
    "R-VAL-01": "2",   # checkpoint value range
    "R-VAL-02": "1",   # unit match
    "R-VAL-03": "2",   # reading attribution
    "R-VAL-04": "1",   # locked checkpoints
    "R-VAL-05": "1",   # tare and transfer (near-zero readings)
    "R-OVS-01": "1",   # repeated switching between opposing reagents (pH overshoot)
    "R-TIME-01": "1",  # minimum wait
    "R-TIME-02": "1",  # maximum hold
}

# reason_code -> (rule_id, level, guidance class)
REASONS: dict[str, tuple[str, Level, str]] = {
    "QR_PARSE_ERROR":              ("R-QR-01", Level.WARN, "rescan"),
    "QR_CHECKSUM_MISMATCH":        ("R-QR-01", Level.WARN, "rescan"),
    "QR_FIELD_MISSING":            ("R-QR-01", Level.WARN, "rescan"),
    "UNEXPECTED_QR":               ("R-QR-02", Level.WARN, "info"),
    "OPERATOR_IDENTIFIED":         ("R-OP-01", Level.OK, "confirm"),
    "OPERATOR_MISMATCH":           ("R-OP-01", Level.STOP, "fix_operator"),
    "REAGENT_EXPIRED":             ("R-REA-01", Level.STOP, "replace_reagent"),
    "WRONG_REAGENT":               ("R-REA-02", Level.STOP, "replace_reagent"),
    "REAGENT_ACCEPTED":            ("R-REA-02", Level.OK, "confirm"),
    "CALIBRATION_CONFIRMED":       ("R-CAL-01", Level.OK, "confirm"),
    "CALIBRATION_EXPIRED":         ("R-CAL-01", Level.STOP, "replace_equipment"),
    "CALIBRATION_WRONG_EQUIPMENT": ("R-CAL-01", Level.STOP, "rescan"),
    "PRODUCT_LABEL_CONFIRMED":     ("R-LBL-01", Level.OK, "confirm"),
    "PRODUCT_LABEL_MISMATCH":      ("R-LBL-01", Level.STOP, "relabel"),
    "STEP_OUT_OF_ORDER":           ("R-SEQ-01", Level.STOP, "return_to_step"),
    "CHECKPOINT_INCOMPLETE":       ("R-SEQ-02", Level.STOP, "complete_step"),
    "STEP_ADVANCED":               ("R-SEQ-02", Level.OK, "confirm"),
    "PROTOCOL_COMPLETE":           ("R-SEQ-02", Level.OK, "confirm"),
    "STEP_BACK":                   ("R-SEQ-03", Level.OK, "confirm"),
    "NO_PREVIOUS_STEP":            ("R-SEQ-03", Level.WARN, "info"),
    "PPE_MISSING":                 ("R-PPE-01", Level.STOP, "fix_ppe"),
    "PPE_UNCONFIRMED":             ("R-PPE-01", Level.STOP, "fix_ppe"),
    "PPE_CONFIRMED":               ("R-PPE-01", Level.OK, "confirm"),
    "CHECKPOINT_MET":              ("R-VAL-01", Level.OK, "confirm"),
    "VALUE_OUT_OF_RANGE":          ("R-VAL-01", Level.WARN, "adjust_value"),
    "UNIT_MISMATCH":               ("R-VAL-02", Level.WARN, "check_unit"),
    "READING_UNATTRIBUTED":        ("R-VAL-03", Level.WARN, "scan_reagent"),
    "CHECKPOINT_LOCKED":           ("R-VAL-04", Level.WARN, "info"),
    "TARE_CONFIRMED":              ("R-VAL-05", Level.OK, "confirm"),
    "TARE_NOT_CONFIRMED":          ("R-VAL-05", Level.WARN, "tare_scale"),
    "TRANSFER_RECORDED":           ("R-VAL-05", Level.OK, "silent"),
    "PH_OVERSHOOT_REPEATED":       ("R-OVS-01", Level.WARN, "slow_down"),
    "MIN_WAIT_NOT_MET":            ("R-TIME-01", Level.STOP, "wait"),
    "MAX_HOLD_EXCEEDED":           ("R-TIME-02", Level.WARN, "proceed_now"),
}

_EPS = 1e-9


class Verdict(BaseModel):
    model_config = ConfigDict(frozen=True)
    ts: float
    level: Level
    reason_code: str
    step_id: str | None
    operator: str | None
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
        self.last_ts = start_ts
        self.operator: str | None = None
        self.scanned: dict[str, set[str]] = {s.id: set() for s in protocol.steps}
        self.records: dict[str, set[str]] = {s.id: set() for s in protocol.steps}  # calibration / product
        self.met: set[str] = set()        # checkpoint ids currently within range
        self.locked: set[str] = set()     # met checkpoints that later readings can no longer change
        self.readings: dict[str, dict] = {}
        self.ppe: dict[str, bool] = {}    # latest confident observation per item
        self.ppe_latched: set[str] = set()  # start_only items confirmed at the start
        self._enter(0, start_ts)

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
        if isinstance(event, (ReagentScanned, QrScanned)):
            out += self._on_scan(event)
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
        return Verdict(ts=ts, level=level, reason_code=code, step_id=self.step.id, operator=self.operator,
                       rule_id=rule_id, rule_version=RULES[rule_id], guidance=guidance, evidence=evidence)

    def _enter(self, idx: int, ts: float) -> None:
        self.idx = idx
        self.entered_at = ts
        self.max_hold_reported = False
        self.active_reagent: str | None = None
        self.tared = False
        self.weighed_since_scan = False  # the active reagent's checkpoint was met after its latest scan
        self.last_guarded: str | None = None
        self.switches = 0

    def _future_steps(self) -> list[Step]:
        return [s for s in self.protocol.steps[self.idx + 1:] if s.id not in self.completed]

    def _missing_before(self, step_id: str) -> list[str]:
        """Steps that are not complete and come before `step_id` (including the current one)."""
        end = self.protocol.step_index(step_id)
        return [s.id for s in self.protocol.steps[:end] if s.id not in self.completed]

    def _out_of_order(self, ts: float, belongs_to: str, **evidence: Any) -> Verdict:
        return self._v(ts, "STEP_OUT_OF_ORDER", **evidence, belongs_to=belongs_to,
                       missing_steps=self._missing_before(belongs_to))

    def _ppe_ok(self, item: str) -> bool | None:
        """True = present, False = absent, None = never confidently observed."""
        if item in self.ppe_latched:
            return True
        return self.ppe.get(item)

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

    # --- scans: R-QR-01/02 then dispatch by payload kind ----------------------------------
    def _on_scan(self, e: ReagentScanned | QrScanned) -> list[Verdict]:
        p = parse_payload(e.payload)
        if isinstance(p, PayloadError):
            self.active_reagent = None
            return [self._v(e.ts, p.reason_code, detail=p.detail)]
        if isinstance(p, ReagentPayload):
            return self._on_reagent(e.ts, p)
        if isinstance(p, OperatorPayload):
            return self._on_operator(e.ts, p)
        return self._on_record(e.ts, p)

    # --- R-OP-01 ------------------------------------------------------------------------
    def _on_operator(self, ts: float, p: OperatorPayload) -> list[Verdict]:
        if self.operator is None:
            self.operator = p.operator
            return [self._v(ts, "OPERATOR_IDENTIFIED", badge=p.to_dict())]
        if p.operator == self.operator:
            return []  # same badge again: nothing to report
        return [self._v(ts, "OPERATOR_MISMATCH", session_operator=self.operator, scanned=p.operator)]

    # --- R-CAL-01, R-LBL-01, R-SEQ-01, R-QR-02 -------------------------------------------
    def _on_record(self, ts: float, p: CalibrationPayload | ProductPayload) -> list[Verdict]:
        step, info = self.step, p.to_dict()
        if p.kind not in step.required_records:
            later = [s.id for s in self._future_steps() if p.kind in s.required_records]
            if later:
                return [self._out_of_order(ts, later[0], record=info)]
            return [self._v(ts, "UNEXPECTED_QR", record=info)]
        out: list[Verdict] = []
        if isinstance(p, CalibrationPayload):
            if p.equipment_type != step.calibration_equipment_type:
                out.append(self._v(ts, "CALIBRATION_WRONG_EQUIPMENT", record=info,
                                   expected_equipment_type=step.calibration_equipment_type))
            if p.cal_due < self.today:
                out.append(self._v(ts, "CALIBRATION_EXPIRED", record=info, today=self.today.isoformat()))
            ok_code = "CALIBRATION_CONFIRMED"
        else:
            mismatched = []
            if p.operator != self.operator:
                mismatched.append("operator")
            if p.prep_date != self.today:
                mismatched.append("prep_date")
            if mismatched:
                out.append(self._v(ts, "PRODUCT_LABEL_MISMATCH", record=info, mismatched=mismatched,
                                   expected={"operator": self.operator, "prep_date": self.today.isoformat()}))
            ok_code = "PRODUCT_LABEL_CONFIRMED"
        if out:
            self.records[step.id].discard(p.kind)  # the last scanned label is the one that counts
            return out
        self.records[step.id].add(p.kind)
        return [self._v(ts, ok_code, record=info)]

    # --- reagents: R-REA-01, R-REA-02, R-SEQ-01, R-OVS-01 --------------------------------
    def _on_reagent(self, ts: float, p: ReagentPayload) -> list[Verdict]:
        step, info = self.step, p.to_dict()
        # Scanning a different reagent means the previous weighing is over: lock what has passed.
        # Re-scanning the same reagent signals a re-weigh, so its own checkpoint is not locked here
        # (it stays locked if a transfer or user_next already locked it). Every scan requires a new tare.
        self.locked |= {c.id for c in step.checkpoints
                        if c.reagent_id is not None and c.reagent_id != p.reagent_id and c.id in self.met}
        self.tared = False
        self.weighed_since_scan = False
        out: list[Verdict] = []
        if p.expiry < self.today:
            out.append(self._v(ts, "REAGENT_EXPIRED", reagent=info, today=self.today.isoformat()))
        if p.reagent_id not in step.allowed_reagents:
            later = [s.id for s in self._future_steps() if p.reagent_id in s.allowed_reagents]
            if later:
                out.append(self._out_of_order(ts, later[0], reagent=info))
            else:
                used_in = [s.id for s in self.protocol.steps if p.reagent_id in s.allowed_reagents]
                out.append(self._v(ts, "WRONG_REAGENT", reagent=info, allowed=list(step.allowed_reagents),
                                   used_in_steps=used_in))
        if out:
            self.active_reagent = None
            return out
        self.active_reagent = p.reagent_id
        self.scanned[step.id].add(p.reagent_id)
        out = [self._v(ts, "REAGENT_ACCEPTED", reagent=info)]
        guard = step.overshoot_guard
        if guard and p.reagent_id in guard.reagents:
            if self.last_guarded is not None and self.last_guarded != p.reagent_id:
                self.switches += 1
                if self.switches > guard.max_switches:
                    out.append(self._v(ts, "PH_OVERSHOOT_REPEATED", switches=self.switches,
                                       max_switches=guard.max_switches,
                                       **{"from": self.last_guarded, "to": p.reagent_id}))
            self.last_guarded = p.reagent_id
        return out

    # --- readings: R-VAL-01..05, R-SEQ-01 ------------------------------------------------
    def _is_zero(self, e: DisplayReading) -> bool:
        return e.unit == "g" and abs(e.value) < self.protocol.settings.zero_threshold_g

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
                return [self._out_of_order(e.ts, later[0], reading=reading)]
            return [self._v(e.ts, "READING_UNATTRIBUTED", reading=reading,
                            detail=f"no {dim} checkpoint in this step")]
        cp: Checkpoint | None
        if candidates[0].reagent_id is not None:
            cp = next((c for c in candidates if c.reagent_id == self.active_reagent), None)
            if cp is None:
                if self._is_zero(e) and any(c.tare_required for c in candidates):
                    return [self._v(e.ts, "TRANSFER_RECORDED", reading=reading, checkpoint=None,
                                    context="no_active_reagent")]
                return [self._v(e.ts, "READING_UNATTRIBUTED", reading=reading, active_reagent=self.active_reagent,
                                detail="scan the reagent being weighed first")]
        else:
            cp = candidates[0]
        target = {"checkpoint": cp.id, "target": cp.target, "tolerance": cp.tolerance, "unit": cp.unit}

        if cp.tare_required and self._is_zero(e):
            if cp.id in self.met and self.weighed_since_scan:  # weighed material was taken off the scale
                self.locked.add(cp.id)
                return [self._v(e.ts, "TRANSFER_RECORDED", reading=reading, checkpoint=cp.id,
                                context="after_weighing")]
            self.tared = True
            return [self._v(e.ts, "TARE_CONFIRMED", reading=reading, checkpoint=cp.id)]
        if cp.id in self.locked:
            return [self._v(e.ts, "CHECKPOINT_LOCKED", reading=reading, **target,
                            locked_reading=self.readings.get(cp.id))]
        if e.unit != cp.unit:
            self.met.discard(cp.id)
            return [self._v(e.ts, "UNIT_MISMATCH", reading=reading, **target,
                            detail=f"expected {cp.unit}, got {e.unit}")]
        if cp.tare_required and not self.tared:
            return [self._v(e.ts, "TARE_NOT_CONFIRMED", reading=reading, **target)]
        self.readings[cp.id] = reading
        deviation = round(e.value - cp.target, 9)
        if abs(deviation) <= cp.tolerance + _EPS:
            self.met.add(cp.id)
            if cp.reagent_id is not None:
                self.weighed_since_scan = True
            return [self._v(e.ts, "CHECKPOINT_MET", reading=reading, **target, deviation=deviation)]
        self.met.discard(cp.id)
        return [self._v(e.ts, "VALUE_OUT_OF_RANGE", reading=reading, **target, deviation=deviation,
                        direction="over" if deviation > 0 else "under")]

    # --- PPE: R-PPE-01 ------------------------------------------------------------------
    def _on_ppe(self, e: PpeObserved) -> list[Verdict]:
        if e.confidence < self.protocol.settings.ppe_min_confidence:
            return []  # low-confidence observations do not change state
        if e.item in self.ppe_latched:
            return []  # start_only item already confirmed at the start: not re-checked
        prev = self.ppe.get(e.item)
        self.ppe[e.item] = e.present
        if prev == e.present:
            return []  # verdicts only on state change
        obs = {"item": e.item, "present": e.present, "confidence": e.confidence}
        if e.present:
            if self.protocol.settings.ppe_check.get(e.item) == "start_only":
                self.ppe_latched.add(e.item)
            return [self._v(e.ts, "PPE_CONFIRMED", observation=obs)]
        if e.item in self.step.required_ppe:
            return [self._v(e.ts, "PPE_MISSING", items=[e.item], observation=obs)]
        return []

    # --- transitions: R-SEQ-02, R-SEQ-03, R-TIME-01, R-PPE-01 ----------------------------
    def _on_next(self, e: UserNext) -> list[Verdict]:
        step = self.step
        nxt = self.protocol.steps[self.idx + 1] if self.idx + 1 < len(self.protocol.steps) else None
        self.locked |= {c.id for c in step.checkpoints if c.id in self.met}
        out: list[Verdict] = []
        missing_scans = [r for r in step.required_scans if r not in self.scanned[step.id]]
        missing_cps = [c.id for c in step.checkpoints if c.id not in self.met]
        missing_records = [k for k in step.required_records
                           if (self.operator is None if k == "operator" else k not in self.records[step.id])]
        if missing_scans or missing_cps or missing_records:
            out.append(self._v(e.ts, "CHECKPOINT_INCOMPLETE", missing_scans=missing_scans,
                               missing_checkpoints=missing_cps, missing_records=missing_records))
        if step.time and step.time.min_wait_s is not None:
            elapsed = e.ts - self.entered_at
            if elapsed + _EPS < step.time.min_wait_s:
                out.append(self._v(e.ts, "MIN_WAIT_NOT_MET", elapsed_s=round(elapsed, 3),
                                   min_wait_s=step.time.min_wait_s,
                                   remaining_s=round(step.time.min_wait_s - elapsed, 3)))
        needed = list(dict.fromkeys(step.required_ppe + (nxt.required_ppe if nxt else [])))
        absent = [i for i in needed if self._ppe_ok(i) is False]
        unknown = [i for i in needed if self._ppe_ok(i) is None]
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
        self.locked -= {c.id for c in prev.checkpoints}  # reopened step: its checkpoints may be redone
        self._enter(self.idx - 1, e.ts)
        return [verdict]
