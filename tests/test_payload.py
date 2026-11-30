from datetime import date

import pytest

from tactilesop.perception.reagent.payload import (QR_CHECKSUM_MISMATCH, QR_FIELD_MISSING, QR_PARSE_ERROR,
                                                   PayloadError, ReagentPayload, checksum, encode_payload,
                                                   parse_payload)


def _with_ck(body: str) -> str:
    return f"{body}|ck={checksum(body)}"


def test_roundtrip_all_fields():
    raw = encode_payload("HCL", "Hydrochloric acid", "L2608", date(2027, 2, 28), grade="ACS", conc="1 M")
    p = parse_payload(raw)
    assert isinstance(p, ReagentPayload)
    assert (p.reagent_id, p.name, p.lot, p.expiry, p.grade, p.conc) == (
        "HCL", "Hydrochloric acid", "L2608", date(2027, 2, 28), "ACS", "1 M")


def test_escaping_of_separators():
    raw = encode_payload("X1", "a|b=c%d", "L|1", "2027-01-01")
    assert "a%7Cb%3Dc%25d" in raw
    p = parse_payload(raw)
    assert isinstance(p, ReagentPayload) and p.name == "a|b=c%d" and p.lot == "L|1"


def test_unknown_keys_are_kept_and_covered_by_checksum():
    p = parse_payload(_with_ck("TSOP1|id=NACL|name=N|lot=L|exp=2027-01-01|site=bench3"))
    assert isinstance(p, ReagentPayload) and p.extra == {"site": "bench3"}


@pytest.mark.parametrize("raw, code", [
    ("", QR_PARSE_ERROR),
    ("hello world", QR_PARSE_ERROR),
    ("TSOP|id=A", QR_PARSE_ERROR),                                         # no version number
    (_with_ck("TSOP2|id=NACL|name=N|lot=L|exp=2027-01-01"), QR_PARSE_ERROR),  # unsupported version
    (_with_ck("TSOP1|id=NACL|name|lot=L|exp=2027-01-01"), QR_PARSE_ERROR),    # segment without '='
    (_with_ck("TSOP1|ID=NACL|name=N|lot=L|exp=2027-01-01"), QR_PARSE_ERROR),  # bad key
    (_with_ck("TSOP1|id=NACL|id=KCL|name=N|lot=L|exp=2027-01-01"), QR_PARSE_ERROR),  # duplicate key
    (_with_ck("TSOP1|id=NACL|name=a%41|lot=L|exp=2027-01-01"), QR_PARSE_ERROR),      # invalid escape
    ("TSOP1|id=NACL|ck=00000000|name=N|lot=L|exp=2027-01-01", QR_PARSE_ERROR),        # ck not last
    ("TSOP1|id=NACL|name=N|lot=L|exp=2027-01-01|ck=xyz", QR_PARSE_ERROR),             # bad ck format
    (_with_ck("TSOP1|id=nacl|name=N|lot=L|exp=2027-01-01"), QR_PARSE_ERROR),  # bad id
    (_with_ck("TSOP1|id=NACL|name=N|lot=L|exp=2027/01/01"), QR_PARSE_ERROR),  # bad date format
    (_with_ck("TSOP1|id=NACL|name=N|lot=L|exp=2027-02-30"), QR_PARSE_ERROR),  # impossible date
    ("TSOP1|id=NACL|name=N|lot=L|exp=2027-01-01", QR_FIELD_MISSING),          # no ck
    (_with_ck("TSOP1|id=NACL|name=N|exp=2027-01-01"), QR_FIELD_MISSING),      # no lot
    (_with_ck("TSOP1|id=NACL|name=|lot=L|exp=2027-01-01"), QR_FIELD_MISSING), # empty name
])
def test_error_codes(raw, code):
    r = parse_payload(raw)
    assert isinstance(r, PayloadError), r
    assert r.reason_code == code, r.detail


def test_checksum_mismatch_on_tampering():
    raw = encode_payload("NACL", "Sodium chloride", "L2402", "2026-10-31")
    tampered = raw.replace("2026-10-31", "2027-10-31")  # someone "extends" the expiry date
    r = parse_payload(tampered)
    assert isinstance(r, PayloadError) and r.reason_code == QR_CHECKSUM_MISMATCH


def test_truncated_payload_is_rejected():
    raw = encode_payload("NACL", "Sodium chloride", "L2611", "2027-06-30")
    r = parse_payload(raw[:-3])
    assert isinstance(r, PayloadError) and r.reason_code == QR_PARSE_ERROR
