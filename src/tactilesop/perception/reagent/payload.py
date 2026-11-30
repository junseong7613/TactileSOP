"""TactileSOP QR payloads: encode, parse and validate (see docs/QR_SPEC.md).

One format for every printed code in the demo: reagent bottles, operator badges,
instrument calibration labels and product labels.

    TSOP1|id=NACL|name=Sodium chloride|lot=L2611|exp=2027-06-30|grade=ACS|ck=1A2B3C4D       (reagent; no type)
    TSOP1|type=operator|operator=OP-0001|name=Demo Operator A|ck=...
    TSOP1|type=calibration|equipment_id=PHM-01|equipment_type=ph_meter|cal_date=...|cal_due=...|ck=...
    TSOP1|type=product|product=1X PBS|batch=...|prep_date=...|use_by=...|operator=OP-0001|ck=...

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
CHECKSUM_KEY = "ck"
TYPE_KEY = "type"

# Reason codes (also listed in docs/RULES.md under R-QR-01).
QR_PARSE_ERROR = "QR_PARSE_ERROR"
QR_CHECKSUM_MISMATCH = "QR_CHECKSUM_MISMATCH"
QR_FIELD_MISSING = "QR_FIELD_MISSING"


@dataclass(frozen=True)
class _Kind:
    required: tuple[str, ...]
    optional: tuple[str, ...] = ()
    dates: tuple[str, ...] = ()
    ids: tuple[str, ...] = ()        # fields that must match the ID pattern


KINDS: dict[str, _Kind] = {
    "reagent": _Kind(("id", "name", "lot", "exp"), ("grade", "conc"), dates=("exp",), ids=("id",)),
    "operator": _Kind(("operator",), ("name",), ids=("operator",)),
    "calibration": _Kind(("equipment_id", "equipment_type", "cal_date", "cal_due"),
                         dates=("cal_date", "cal_due"), ids=("equipment_id",)),
    "product": _Kind(("product", "batch", "prep_date", "use_by", "operator"),
                     dates=("prep_date", "use_by"), ids=("operator",)),
}

_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,15}$")
_ID_RE = re.compile(r"^[A-Z0-9][A-Z0-9_-]{0,31}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CK_RE = re.compile(r"^[0-9A-F]{8}$")
_ESCAPES = {"%": "%25", "|": "%7C", "=": "%3D"}


@dataclass(frozen=True)
class _Payload:
    version: int
    extra: dict[str, str] = field(default_factory=dict, kw_only=True)  # unknown keys, kept for audit

    kind = ""

    def to_dict(self) -> dict:
        d: dict = {"kind": self.kind, "version": self.version}
        for k, v in self.__dict__.items():
            if k in ("version", "extra") or v is None:
                continue
            d[k] = v.isoformat() if isinstance(v, date) else v
        if self.extra:
            d["extra"] = dict(sorted(self.extra.items()))
        return d


@dataclass(frozen=True)
class ReagentPayload(_Payload):
    reagent_id: str
    name: str
    lot: str
    expiry: date
    grade: str | None = None
    conc: str | None = None
    kind = "reagent"


@dataclass(frozen=True)
class OperatorPayload(_Payload):
    operator: str
    name: str | None = None
    kind = "operator"


@dataclass(frozen=True)
class CalibrationPayload(_Payload):
    equipment_id: str
    equipment_type: str
    cal_date: date
    cal_due: date
    kind = "calibration"


@dataclass(frozen=True)
class ProductPayload(_Payload):
    product: str
    batch: str
    prep_date: date
    use_by: date
    operator: str
    kind = "product"


Payload = ReagentPayload | OperatorPayload | CalibrationPayload | ProductPayload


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


def encode_record(kind: str, fields: dict[str, object]) -> str:
    """Encode a payload of any kind. Reagent payloads omit `type` (it is the default kind)."""
    spec = KINDS[kind]
    allowed = set(spec.required) | set(spec.optional)
    parts = [f"{PREFIX}{CURRENT_VERSION}"]
    if kind != "reagent":
        parts.append(f"{TYPE_KEY}={kind}")
    for k in spec.required:
        if fields.get(k) in (None, ""):
            raise ValueError(f"{kind}: missing field {k}")
    for k, v in fields.items():
        if v is None or v == "":
            continue
        if k not in allowed:
            raise ValueError(f"{kind}: unknown field {k}")
        s = v.isoformat() if isinstance(v, date) else str(v)
        if k in spec.dates:
            date.fromisoformat(s)
        if k in spec.ids and not _ID_RE.match(s):
            raise ValueError(f"{kind}: invalid {k} {s!r}")
        parts.append(f"{k}={_escape(s)}")
    body = "|".join(parts)
    return f"{body}|{CHECKSUM_KEY}={checksum(body)}"


def encode_payload(reagent_id: str, name: str, lot: str, expiry: date | str,
                   grade: str | None = None, conc: str | None = None) -> str:
    """Encode a reagent payload."""
    return encode_record("reagent", {"id": reagent_id, "name": name, "lot": lot, "exp": expiry,
                                     "grade": grade, "conc": conc})


def parse_payload(raw: str) -> Payload | PayloadError:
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

    kind = fields.get(TYPE_KEY, "reagent")
    if kind not in KINDS:
        return PayloadError(QR_PARSE_ERROR, f"unknown type {kind[:20]!r}")
    spec = KINDS[kind]
    missing = [k for k in spec.required if not fields.get(k)]
    if missing:
        return PayloadError(QR_FIELD_MISSING, "missing field: " + ",".join(missing))
    for k in spec.ids:
        if not _ID_RE.match(fields[k]):
            return PayloadError(QR_PARSE_ERROR, f"invalid {k} {fields[k][:32]!r}")
    dates: dict[str, date] = {}
    for k in spec.dates:
        if not _DATE_RE.match(fields[k]):
            return PayloadError(QR_PARSE_ERROR, f"{k} must be YYYY-MM-DD")
        try:
            dates[k] = date.fromisoformat(fields[k])
        except ValueError:
            return PayloadError(QR_PARSE_ERROR, f"invalid date {k}={fields[k]!r}")

    known = set(spec.required) | set(spec.optional) | {CHECKSUM_KEY, TYPE_KEY}
    extra = {k: v for k, v in fields.items() if k not in known}
    opt = {k: (fields.get(k) or None) for k in spec.optional}
    if kind == "reagent":
        return ReagentPayload(version, reagent_id=fields["id"], name=fields["name"], lot=fields["lot"],
                              expiry=dates["exp"], extra=extra, **opt)
    if kind == "operator":
        return OperatorPayload(version, operator=fields["operator"], extra=extra, **opt)
    if kind == "calibration":
        return CalibrationPayload(version, equipment_id=fields["equipment_id"],
                                  equipment_type=fields["equipment_type"], cal_date=dates["cal_date"],
                                  cal_due=dates["cal_due"], extra=extra)
    return ProductPayload(version, product=fields["product"], batch=fields["batch"],
                          prep_date=dates["prep_date"], use_by=dates["use_by"], operator=fields["operator"],
                          extra=extra)
