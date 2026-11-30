"""Protocol schema (YAML -> pydantic) for step-based lab procedures.

Design:
- Steps are strictly ordered: a step can start only after all of its prerequisites are complete,
  and prerequisites may only refer to earlier steps.
- Inside a step, actions are unordered: reagent scans and checkpoints may happen in any order
  (fine-grained operations vary between operators, cf. FineBio).
"""
from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

# Unit -> physical dimension. Readings must use exactly the checkpoint's unit (no silent conversion).
UNIT_DIMENSIONS: dict[str, str] = {
    "g": "mass", "mg": "mass", "kg": "mass", "oz": "mass",
    "mL": "volume", "L": "volume",
    "pH": "ph",
    "degC": "temperature",
}
PPE_ITEMS = ("gloves", "lab_coat", "goggles")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Reagent(_Strict):
    id: str
    name: str
    demo_substitute: str | None = None


class Checkpoint(_Strict):
    """A value that must be read (from a display or entered manually) and fall within target ± tolerance."""
    id: str
    quantity: str                      # human-readable: "mass", "pH", "volume"
    target: float
    tolerance: float = Field(ge=0)     # absolute, same unit as target
    unit: str
    reagent_id: str | None = None      # mass checkpoints are bound to the reagent being weighed
    source: str | None = None          # expected source, e.g. "scale", "ph_meter", "manual"

    @property
    def dimension(self) -> str:
        return UNIT_DIMENSIONS[self.unit]

    @model_validator(mode="after")
    def _known_unit(self) -> "Checkpoint":
        if self.unit not in UNIT_DIMENSIONS:
            raise ValueError(f"checkpoint {self.id}: unknown unit {self.unit!r}")
        return self


class TimeConstraint(_Strict):
    min_wait_s: float | None = Field(default=None, ge=0)  # step must last at least this long before 'next'
    max_hold_s: float | None = Field(default=None, gt=0)  # step should be completed within this time of entry

    @model_validator(mode="after")
    def _order(self) -> "TimeConstraint":
        if self.min_wait_s is not None and self.max_hold_s is not None and self.min_wait_s > self.max_hold_s:
            raise ValueError("min_wait_s must not exceed max_hold_s")
        return self


class Step(_Strict):
    id: str
    title: str
    prerequisites: list[str] = []
    required_ppe: list[str] = []
    allowed_reagents: list[str] = []
    required_scans: list[str] = []     # reagents that must be scanned (identity + expiry) before completing the step
    checkpoints: list[Checkpoint] = []
    time: TimeConstraint | None = None
    note: str | None = None

    @model_validator(mode="after")
    def _consistency(self) -> "Step":
        for r in self.required_scans:
            if r not in self.allowed_reagents:
                raise ValueError(f"step {self.id}: required scan {r} is not in allowed_reagents")
        by_dim: dict[str, list[Checkpoint]] = {}
        for cp in self.checkpoints:
            if cp.reagent_id is not None and cp.reagent_id not in self.allowed_reagents:
                raise ValueError(f"step {self.id}: checkpoint {cp.id} reagent {cp.reagent_id} not allowed")
            by_dim.setdefault(cp.dimension, []).append(cp)
        # Readings are attributed by dimension (and by active reagent for reagent-bound checkpoints),
        # so each dimension must be unambiguous within a step.
        for dim, cps in by_dim.items():
            bound = [c for c in cps if c.reagent_id is not None]
            if bound and len(bound) != len(cps):
                raise ValueError(f"step {self.id}: mixes reagent-bound and unbound {dim} checkpoints")
            if not bound and len(cps) > 1:
                raise ValueError(f"step {self.id}: more than one unbound {dim} checkpoint")
            if len({c.reagent_id for c in bound}) != len(bound):
                raise ValueError(f"step {self.id}: duplicate reagent-bound {dim} checkpoint")
        for item in self.required_ppe:
            if item not in PPE_ITEMS:
                raise ValueError(f"step {self.id}: unknown PPE item {item!r}")
        return self


class Settings(_Strict):
    ppe_min_confidence: float = Field(default=0.5, ge=0, le=1)


class Protocol(_Strict):
    id: str
    title: str
    version: str
    note: str | None = None
    settings: Settings = Settings()
    reagents: list[Reagent]
    steps: list[Step] = Field(min_length=1)

    @model_validator(mode="after")
    def _references(self) -> "Protocol":
        reagent_ids = [r.id for r in self.reagents]
        if len(set(reagent_ids)) != len(reagent_ids):
            raise ValueError("duplicate reagent id")
        seen: set[str] = set()
        cp_ids: set[str] = set()
        for step in self.steps:
            if step.id in seen:
                raise ValueError(f"duplicate step id {step.id}")
            for p in step.prerequisites:
                if p not in seen:
                    raise ValueError(f"step {step.id}: prerequisite {p} must be an earlier step")
            for r in step.allowed_reagents:
                if r not in reagent_ids:
                    raise ValueError(f"step {step.id}: unknown reagent {r}")
            for cp in step.checkpoints:
                if cp.id in cp_ids:
                    raise ValueError(f"duplicate checkpoint id {cp.id}")
                cp_ids.add(cp.id)
            seen.add(step.id)
        return self

    def step_index(self, step_id: str) -> int:
        return next(i for i, s in enumerate(self.steps) if s.id == step_id)


def load_protocol(path: str | Path) -> Protocol:
    with open(path, encoding="utf-8") as f:
        return Protocol.model_validate(yaml.safe_load(f))
