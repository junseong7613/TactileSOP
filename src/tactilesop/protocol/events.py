"""Observation events fed to the rule engine.

`ts` is seconds on a monotonic session clock (non-decreasing within a session).
Calendar checks (expiry) use the engine's injected `today`, not `ts`.
"""
from __future__ import annotations

from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter


class _Event(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    ts: float = Field(ge=0)


class PpeObserved(_Event):
    type: Literal["ppe_observed"] = "ppe_observed"
    item: str
    present: bool
    confidence: float = Field(ge=0, le=1)


class ReagentScanned(_Event):
    type: Literal["reagent_scanned"] = "reagent_scanned"
    payload: str  # raw QR text; parsed and validated by the engine


class DisplayReading(_Event):
    """A stable reading (the perception layer emits a reading only once the display has settled)."""
    type: Literal["display_reading"] = "display_reading"
    value: float
    unit: str
    source: str  # e.g. "scale", "ph_meter", "manual"


class UserNext(_Event):
    type: Literal["user_next"] = "user_next"


class UserBack(_Event):
    type: Literal["user_back"] = "user_back"


class TimerTick(_Event):
    type: Literal["timer_tick"] = "timer_tick"


Event = Annotated[
    Union[PpeObserved, ReagentScanned, DisplayReading, UserNext, UserBack, TimerTick],
    Field(discriminator="type"),
]
EVENT_ADAPTER: TypeAdapter[Event] = TypeAdapter(Event)


def parse_event(data: dict) -> Event:
    return EVENT_ADAPTER.validate_python(data)
