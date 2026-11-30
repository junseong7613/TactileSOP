# TactileSOP QR Payload Specification (schema version 1)

Every printed code in the demo uses one format. That covers reagent bottles, operator badges, instrument calibration labels
and product labels. For a reagent, the QR payload alone is enough to check identity and expiry. The printed text is read by OCR only
as a cross-check against the QR (Phase 2).

Implementation: `src/tactilesop/perception/reagent/payload.py`. Demo labels: `protocols/demo_labels.yaml` →
`scripts/make_labels.py` → `data/props/labels/`.

## Format

```
TSOP1|id=NACL|name=Sodium chloride|lot=L2611|exp=2027-06-30|grade=ACS|ck=85E01D89
TSOP1|type=operator|operator=OP-0001|name=Demo Operator A|ck=F1134F9E
TSOP1|type=calibration|equipment_id=PHM-01|equipment_type=ph_meter|cal_date=2026-11-15|cal_due=2026-12-15|ck=EBEA49DF
TSOP1|type=product|product=1X PBS|batch=PBS-261130-01|prep_date=2026-11-30|use_by=2026-12-30|operator=OP-0001|ck=A7B9F6AE
```

- The payload is UTF-8 text made of fields separated by `|`.
- The first field is `TSOP<version>`. Only version `1` is supported.
- Every other field is `key=value`. Keys are lowercase (`[a-z][a-z0-9_]{0,15}`), and each key may appear only once.
- Inside values, `%`, `|` and `=` are escaped as `%25`, `%7C` and `%3D`. No other escapes are allowed.
- `type` selects the payload kind. If `type` is absent, the payload is a reagent, so reagent labels printed before
  `type` existed stay valid. The encoder omits `type` for reagents.
- `ck` must be the last field.

## Fields by type

Dates are `YYYY-MM-DD` and must be valid calendar dates. IDs match `[A-Z0-9][A-Z0-9_-]{0,31}`.

| type | required | optional | dates | IDs |
|---|---|---|---|---|
| reagent (default) | `id`, `name`, `lot`, `exp` | `grade`, `conc` | `exp` | `id` |
| operator | `operator` | `name` | | `operator` |
| calibration | `equipment_id`, `equipment_type`, `cal_date`, `cal_due` | | `cal_date`, `cal_due` | `equipment_id` |
| product | `product`, `batch`, `prep_date`, `use_by`, `operator` | | `prep_date`, `use_by` | `operator` |

Meaning of the date fields: a reagent may be used up to and including `exp`. An instrument's calibration is valid up to and including `cal_due`.
A product label must carry this session's operator and date (`operator`, `prep_date`); see rule R-LBL-01.

Unknown keys are accepted, which leaves room for later versions. They are covered by the checksum and kept for the audit log,
but the rules ignore them.

## Checksum

`ck` is the CRC-32 (`zlib.crc32`) of the UTF-8 bytes of everything before `|ck=`, written as 8 uppercase hex digits.
It catches truncated, hand-edited or mistyped payloads. It is **not** a security feature: anyone can compute it.
QR error correction already protects the optical channel.

## Validation order and reason codes

Parsing never raises an exception. It returns either a parsed payload or an error with one of three reason codes:

1. Prefix or version missing or unsupported → `QR_PARSE_ERROR`
2. Malformed segment (no `=`), invalid key, duplicate key or invalid escape → `QR_PARSE_ERROR`
3. No `ck` field → `QR_FIELD_MISSING`
4. `ck` not the last field, or not 8 uppercase hex digits → `QR_PARSE_ERROR`
5. CRC mismatch → `QR_CHECKSUM_MISMATCH`
6. Unknown `type` → `QR_PARSE_ERROR`
7. A required field for the type missing or empty → `QR_FIELD_MISSING`
8. Invalid ID format or invalid date → `QR_PARSE_ERROR`

The rule engine turns each of these into a `WARN` verdict telling the user to rescan (rule `R-QR-01`, see `docs/RULES.md`).
Content rules (expiry, calibration, operator, product label) are judged only after a payload parses correctly.

## Size and decoding

Keep payloads under about 150 characters so the QR stays small (version 6–8 at error correction level M) and decodes
reliably from a webcam at arm's length. The longest demo payload is about 125 characters.
The label generator checks every label by decoding it with OpenCV's ArUco-based detector (`QRCodeDetectorAruco`), the one the live pipeline will use,
and falls back to the classic detector. On one product label the classic detector failed to locate the QR, while the ArUco-based detector
decoded it.

## Note

The Phase 0 test label (`data/props/phase0_test_label.png`) predates this spec and has no checksum.
