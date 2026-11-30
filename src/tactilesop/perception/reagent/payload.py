"""Reagent QR payload: encode, parse and validate (see docs/QR_SPEC.md).

Format (schema version 1):
    TSOP1|id=NACL|name=Sodium chloride|lot=L2611|exp=2027-06-30|grade=ACS|ck=1A2B3C4D

Parsing never raises on bad input; it returns a PayloadError with a reason code.
"""
from __future__ import annotations

import re
import zlib
from dataclasses import dataclass, field
from datetime import date

PREFIX = "TSOP"
SUPPORTED_VERSIONS = (1,)
CURRENT_VERSION = 1

REQUIRED_FIELDS = ("id", "name", "lot", "exp")
OPTIONAL_FIELDS = ("grade", "conc")
CHECKSUM_KEY = "ck"

# Reason codes (also listed in docs/RULES.md under R-QR-01).
QR_PARSE_ERROR = "QR_PARSE_ERROR"
QR_CHECKSUM_MISMATCH = "QR_CHECKSUM_MISMATCH"
QR_FIELD_MISSING = "QR_FIELD_MISSING"

_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,15}$")
_ID_RE = re.compile(r"^[A-Z0-9][A-Z0-9_-]{0,31}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CK_RE = re.compile(r"^[0-9A-F]{8}$")
_ESCAPES = {"%": "%25", "|": "%7C", "=": "%3D"}


@dataclass(frozen=True)
class ReagentPayload:
    version: int
    reagent_id: str
    name: str
    lot: str
    expiry: date
    grade: str | None = None
    conc: str | None = None
    extra: dict[str, str] = field(default_factory=dict)  # unknown keys, kept for audit

    def to_dict(self) -> dict:
        d = {"version": self.version, "reagent_id": self.reagent_id, "name": self.name,
             "lot": self.lot, "expiry": self.expiry.isoformat()}
        if self.grade is not None:
            d["grade"] = self.grade
        if self.conc is not None:
            d["conc"] = self.conc
        if self.extra:
            d["extra"] = dict(sorted(self.extra.items()))
        return d


@dataclass(frozen=True)
class PayloadError:
    reason_code: str
    detail: str


def checksum(body: str) -> str:
    """CRC-32 of the UTF-8 body (everything before '|ck='), 8 uppercase hex digits."""
    return f"{zlib.crc32(body.encode('utf-8')) & 0xFFFFFFFF:08X}"


def _escape(value: str) -> str:
    return "".join(_ESCAPES.get(c, c) for c in value)


def _unescape(value: str) -> str:
    out, i = [], 0
    while i < len(value):
        c = value[i]
        if c == "%":
            code = value[i:i + 3]
            match = next((k for k, v in _ESCAPES.items() if v == code.upper()), None)
            if match is None:
                raise ValueError(f"invalid escape {code!r}")
            out.append(match)
            i += 3
        else:
            out.append(c)
            i += 1
    return "".join(out)


def encode_payload(reagent_id: str, name: str, lot: str, expiry: date | str,
                   grade: str | None = None, conc: str | None = None) -> str:
    exp = expiry if isinstance(expiry, str) else expiry.isoformat()
    if not _ID_RE.match(reagent_id):
        raise ValueError(f"invalid reagent_id {reagent_id!r}")
    date.fromisoformat(exp)
    parts = [f"{PREFIX}{CURRENT_VERSION}", f"id={reagent_id}", f"name={_escape(name)}",
             f"lot={_escape(lot)}", f"exp={exp}"]
    if grade:
        parts.append(f"grade={_escape(grade)}")
    if conc:
        parts.append(f"conc={_escape(conc)}")
    body = "|".join(parts)
    return f"{body}|{CHECKSUM_KEY}={checksum(body)}"


def parse_payload(raw: str) -> ReagentPayload | PayloadError:
    if not isinstance(raw, str) or not raw:
        return PayloadError(QR_PARSE_ERROR, "empty payload")
    segments = raw.split("|")
    head = segments[0]
    if not head.startswith(PREFIX) or not head[len(PREFIX):].isdigit():
        return PayloadError(QR_PARSE_ERROR, "missing TSOP<version> prefix")
    version = int(head[len(PREFIX):])
    if version not in SUPPORTED_VERSIONS:
        return PayloadError(QR_PARSE_ERROR, f"unsupported schema version {version}")

    fields: dict[str, str] = {}
    keys_in_order: list[str] = []
    for seg in segments[1:]:
        if "=" not in seg:
            return PayloadError(QR_PARSE_ERROR, f"segment without '=': {seg[:20]!r}")
        key, value = seg.split("=", 1)
        if not _KEY_RE.match(key):
            return PayloadError(QR_PARSE_ERROR, f"invalid key {key[:20]!r}")
        if key in fields:
            return PayloadError(QR_PARSE_ERROR, f"duplicate key {key!r}")
        try:
            fields[key] = _unescape(value)
        except ValueError as e:
            return PayloadError(QR_PARSE_ERROR, f"{key}: {e}")
        keys_in_order.append(key)

    if CHECKSUM_KEY not in fields:
        return PayloadError(QR_FIELD_MISSING, "missing field: ck")
    if keys_in_order[-1] != CHECKSUM_KEY:
        return PayloadError(QR_PARSE_ERROR, "ck must be the last field")
    if not _CK_RE.match(fields[CHECKSUM_KEY]):
        return PayloadError(QR_PARSE_ERROR, "ck must be 8 uppercase hex digits")
    body = raw[: raw.rindex(f"|{CHECKSUM_KEY}=")]
    if checksum(body) != fields[CHECKSUM_KEY]:
        return PayloadError(QR_CHECKSUM_MISMATCH, f"expected {checksum(body)}, got {fields[CHECKSUM_KEY]}")

    missing = [k for k in REQUIRED_FIELDS if not fields.get(k)]
    if missing:
        return PayloadError(QR_FIELD_MISSING, "missing field: " + ",".join(missing))
    if not _ID_RE.match(fields["id"]):
        return PayloadError(QR_PARSE_ERROR, f"invalid id {fields['id'][:32]!r}")
    if not _DATE_RE.match(fields["exp"]):
        return PayloadError(QR_PARSE_ERROR, "exp must be YYYY-MM-DD")
    try:
        expiry = date.fromisoformat(fields["exp"])
    except ValueError:
        return PayloadError(QR_PARSE_ERROR, f"invalid date {fields['exp']!r}")

    known = set(REQUIRED_FIELDS) | set(OPTIONAL_FIELDS) | {CHECKSUM_KEY}
    return ReagentPayload(
        version=version, reagent_id=fields["id"], name=fields["name"], lot=fields["lot"],
        expiry=expiry, grade=fields.get("grade") or None, conc=fields.get("conc") or None,
        extra={k: v for k, v in fields.items() if k not in known},
    )
