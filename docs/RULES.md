# Rule Table (engine 0.2.0)

Source: `src/tactilesop/rules/engine.py` (`RULES`, `REASONS`). `tests/test_rules_doc.py` checks that this table
and the code list the same rule ids, versions, reason codes, levels and guidance classes.
`tests/test_scenarios.py` checks that every rule and every reason code is exercised by at least one scenario
in `tests/scenarios/`.

## Verdict

Each verdict has the fields `{ts, level, reason_code, step_id, operator, rule_id, rule_version, guidance, evidence}`.

- `level`: `OK` (confirmation or record), `WARN` (correctable; the user can continue after fixing it), or `STOP` (stop now; the step transition is refused).
- `step_id`: the step the engine was in when the event arrived, before any transition the event causes.
- `operator`: the operator identified by badge in this session (`null` until the badge is scanned). It is part of every verdict, so it is part of every audit record.
- `guidance`: the guidance class the feedback layer maps to a haptic or voice pattern (Phase 4). `silent` means audit record only, with no feedback.
- `evidence`: the values the decision was based on (the payload, the reading, the target and tolerance, missing items, and so on).
- The engine has no clock of its own and no randomness. Expiry and calibration use an injected `today`; times use the event `ts`.
  The same protocol, `today` and event sequence always produce the same verdicts.

## Rules

| rule_id | ver | logic | reason_code | level | guidance |
|---|---|---|---|---|---|
| R-QR-01 | 1 | Scanned QR payload fails parsing (bad prefix, version or type, malformed field, bad id or date format) | QR_PARSE_ERROR | WARN | rescan |
| R-QR-01 | 1 | Payload CRC-32 does not match `ck` | QR_CHECKSUM_MISMATCH | WARN | rescan |
| R-QR-01 | 1 | `ck` or a field required for the payload type is missing | QR_FIELD_MISSING | WARN | rescan |
| R-QR-02 | 1 | A calibration or product label is scanned in a step that does not need it, and no later step needs it | UNEXPECTED_QR | WARN | info |
| R-OP-01 | 1 | First operator badge in the session; the operator is attached to every later verdict | OPERATOR_IDENTIFIED | OK | confirm |
| R-OP-01 | 1 | A badge with a different operator is scanned after identification (the same badge again is ignored) | OPERATOR_MISMATCH | STOP | fix_operator |
| R-REA-01 | 1 | Reagent `exp` < `today` (the expiry day itself is still valid) | REAGENT_EXPIRED | STOP | replace_reagent |
| R-REA-02 | 1 | `reagent_id` is not allowed in the current step and no later step uses it | WRONG_REAGENT | STOP | replace_reagent |
| R-REA-02 | 1 | Allowed in the current step and not expired; becomes the active reagent and counts as scanned | REAGENT_ACCEPTED | OK | confirm |
| R-CAL-01 | 1 | Calibration label for the step's equipment type with `cal_due` >= `today` | CALIBRATION_CONFIRMED | OK | confirm |
| R-CAL-01 | 1 | Calibration label with `cal_due` < `today` | CALIBRATION_EXPIRED | STOP | replace_equipment |
| R-CAL-01 | 1 | Calibration label for a different equipment type than the step requires | CALIBRATION_WRONG_EQUIPMENT | STOP | rescan |
| R-LBL-01 | 1 | Product label whose `operator` equals the session operator and whose `prep_date` equals `today` | PRODUCT_LABEL_CONFIRMED | OK | confirm |
| R-LBL-01 | 1 | Product label whose `operator` or `prep_date` differs from this session | PRODUCT_LABEL_MISMATCH | STOP | relabel |
| R-SEQ-01 | 2 | A scanned reagent, calibration or product label, or a reading's quantity, belongs only to a later, incomplete step (skipping or reversing steps) | STEP_OUT_OF_ORDER | STOP | return_to_step |
| R-SEQ-02 | 2 | `user_next` while required scans, records (operator, calibration, product) or checkpoints of the current step are incomplete; the transition is refused | CHECKPOINT_INCOMPLETE | STOP | complete_step |
| R-SEQ-02 | 2 | `user_next` with all gates passed; the engine moves to the next step | STEP_ADVANCED | OK | confirm |
| R-SEQ-02 | 2 | `user_next` with all gates passed on the last step | PROTOCOL_COMPLETE | OK | confirm |
| R-SEQ-03 | 2 | `user_back`: return to the previous step and reopen it; its results are kept but its checkpoints are unlocked | STEP_BACK | OK | confirm |
| R-SEQ-03 | 2 | `user_back` on the first step | NO_PREVIOUS_STEP | WARN | info |
| R-PPE-01 | 2 | A required item for the current step is observed absent (confidence >= threshold, on state change), or is absent at a `user_next` gate (current and next step's PPE) | PPE_MISSING | STOP | fix_ppe |
| R-PPE-01 | 2 | At a `user_next` gate, a required item has never been confidently observed | PPE_UNCONFIRMED | STOP | fix_ppe |
| R-PPE-01 | 2 | An item is observed present (confidence >= threshold) after being absent or unknown | PPE_CONFIRMED | OK | confirm |
| R-VAL-01 | 2 | Reading in the checkpoint's unit and within target ± tolerance (after tare, if required) | CHECKPOINT_MET | OK | confirm |
| R-VAL-01 | 2 | Reading in the checkpoint's unit but outside target ± tolerance; an unlocked checkpoint is no longer met | VALUE_OUT_OF_RANGE | WARN | adjust_value |
| R-VAL-02 | 1 | Reading unit is unknown, or differs from the matching checkpoint's unit (no silent conversion, e.g. mg vs g) | UNIT_MISMATCH | WARN | check_unit |
| R-VAL-03 | 2 | A non-zero reading cannot be assigned to a checkpoint: a reagent-bound checkpoint with no matching active reagent, or the quantity only appears in earlier steps | READING_UNATTRIBUTED | WARN | scan_reagent |
| R-VAL-04 | 1 | A non-zero reading for a locked checkpoint; the locked value is kept and the reading is ignored | CHECKPOINT_LOCKED | WARN | info |
| R-VAL-05 | 1 | Near-zero reading (\|v\| < `zero_threshold_g`) for a tare-required checkpoint not weighed since its latest scan | TARE_CONFIRMED | OK | confirm |
| R-VAL-05 | 1 | Non-zero reading for a tare-required checkpoint with no tare since the latest scan; the value is not counted | TARE_NOT_CONFIRMED | WARN | tare_scale |
| R-VAL-05 | 1 | Near-zero reading after the checkpoint was met (material moved off the scale; the checkpoint is locked), or with no active reagent; recorded only | TRANSFER_RECORDED | OK | silent |
| R-OVS-01 | 1 | In a step with `overshoot_guard`, use switches between the guarded reagents (e.g. HCl and NaOH) more than `max_switches` times | PH_OVERSHOOT_REPEATED | WARN | slow_down |
| R-TIME-01 | 1 | `user_next` before the step's `min_wait_s` has elapsed since entering it; the transition is refused | MIN_WAIT_NOT_MET | STOP | wait |
| R-TIME-02 | 1 | Time since entering the step exceeds `max_hold_s` (checked on every event incl. `timer_tick`; reported once per entry) | MAX_HOLD_EXCEEDED | WARN | proceed_now |

## Evaluation details

- **Scans:** `reagent_scanned` and `qr_scanned` are handled the same way. The payload is parsed (R-QR-01), then
  dispatched on its type: reagent, operator, calibration or product.
- **Reagent scan order:** expiry (R-REA-01) is checked first, then identity or sequence (R-REA-02 / R-SEQ-01). All violations that apply
  are reported. Any rejected scan clears the active reagent, so a weight reading after a wrong bottle is not counted.
- **Checkpoint locking (R-VAL-04):** a met checkpoint is locked when (a) a different reagent is scanned
  (reagent-bound checkpoints only), (b) `user_next` is pressed (all checkpoints of the step, even if the gate fails),
  or (c) a transfer is recorded for it. A locked checkpoint keeps its value. Re-scanning the same reagent before it is
  locked lets the user weigh it again. `user_back` unlocks the reopened step.
- **Tare and transfer (R-VAL-05):** for tare-required checkpoints, a near-zero reading after a scan is a tare, and a
  near-zero reading after a pass is a transfer. Only values read after a tare count. Every scan requires a new tare.
- **Reading attribution:** the reading's unit decides its dimension (mass, volume, pH). Within the current step,
  a reagent-bound checkpoint is matched by the active reagent and an unbound one by dimension. The schema makes sure each
  dimension is unambiguous within a step. Readings are assumed stable: the display module emits a reading only once the display has settled.
- **PPE check timing:** `settings.ppe_check` sets each item to `start_only` or `continuous`. A `start_only` item
  (lab coat, goggles) is checked until it is first confirmed. After that, observations of it are ignored and gates treat it as present.
  A `continuous` item (gloves) is checked for the whole procedure. Observations below `ppe_min_confidence` are
  ignored, and only state changes produce verdicts.
- **user_next gate:** all failing gates are reported in the order CHECKPOINT_INCOMPLETE, MIN_WAIT_NOT_MET, PPE_MISSING,
  PPE_UNCONFIRMED. The step changes only if every gate passes.
- **Records:** for calibration and product labels, the last label scanned in the step is the one that counts. A rejected label
  clears an earlier confirmation.
- **Step order:** between steps the order is strict (prerequisites must be earlier steps). Inside a step, scans and checkpoints can happen in any order.
- **After PROTOCOL_COMPLETE** the engine ignores further events. Events with a decreasing `ts` raise an error.

## Known limitations

- **Scanned bottle ≠ bottle actually used.** The engine knows which bottle was *scanned* last, not which bottle the
  material on the scale actually came from. A user could scan the NaCl bottle and then pour from another bottle.
  Planned fix (Phase 2, reagent module): keep reading the QR of the bottle in the user's hand while the material is
  being taken out, and emit a scan event when the bottle in hand changes. The current rules (rejected scans clear the
  active reagent; each scan needs a new tare) already react to such events once perception provides them.
- **Start-only PPE is not re-checked.** Removing the lab coat or goggles after the start check is not detected, on purpose
  (see DECISIONS: camera placement).
- **Stable readings are assumed.** Fluctuating values before the display settles must be filtered by the display module.
