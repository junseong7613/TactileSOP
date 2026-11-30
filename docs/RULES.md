# Rule Table (engine 0.1.0)

Source: `src/tactilesop/rules/engine.py` (`RULES`, `REASONS`). `tests/test_rules_doc.py` checks that this table
and the code list the same rule ids, versions, reason codes, levels and guidance classes.

## Verdict

Each verdict has the fields `{ts, level, reason_code, step_id, rule_id, rule_version, guidance, evidence}`.

- `level`: `OK` (confirmation), `WARN` (correctable; the user can continue after fixing it), or `STOP` (stop now; the step transition is refused).
- `step_id`: the step the engine was in when the event arrived, before any transition the event causes.
- `guidance`: the guidance class the feedback layer maps to a haptic or voice pattern (Phase 4).
- `evidence`: the values the decision was based on (the payload, the reading, the target and tolerance, missing items, and so on).
- The engine has no clock of its own and no randomness. Expiry uses an injected `today`; times use the event `ts`.
  The same protocol, `today` and event sequence always produce the same verdicts.

## Rules

| rule_id | ver | logic | reason_code | level | guidance |
|---|---|---|---|---|---|
| R-QR-01 | 1 | Scanned QR payload fails parsing (bad prefix or version, malformed field, bad `id` or `exp` format) | QR_PARSE_ERROR | WARN | rescan |
| R-QR-01 | 1 | Payload CRC-32 does not match `ck` | QR_CHECKSUM_MISMATCH | WARN | rescan |
| R-QR-01 | 1 | `ck` or a required field (`id`, `name`, `lot`, `exp`) is missing | QR_FIELD_MISSING | WARN | rescan |
| R-REA-01 | 1 | Payload `exp` < `today` (the expiry day itself is still valid) | REAGENT_EXPIRED | STOP | replace_reagent |
| R-REA-02 | 1 | `reagent_id` is not allowed in the current step and no later step uses it | WRONG_REAGENT | STOP | replace_reagent |
| R-REA-02 | 1 | Allowed in the current step and not expired; becomes the active reagent and counts as scanned | REAGENT_ACCEPTED | OK | confirm |
| R-SEQ-01 | 1 | A scanned reagent or a reading's quantity belongs only to a later, incomplete step (skipping or reversing steps) | STEP_OUT_OF_ORDER | STOP | return_to_step |
| R-SEQ-02 | 1 | `user_next` while required scans or checkpoints of the current step are incomplete; the transition is refused | CHECKPOINT_INCOMPLETE | STOP | complete_step |
| R-SEQ-02 | 1 | `user_next` with all gates passed; the engine moves to the next step | STEP_ADVANCED | OK | confirm |
| R-SEQ-02 | 1 | `user_next` with all gates passed on the last step | PROTOCOL_COMPLETE | OK | confirm |
| R-SEQ-03 | 1 | `user_back`: return to the previous step and reopen it (its earlier results are kept) | STEP_BACK | OK | confirm |
| R-SEQ-03 | 1 | `user_back` on the first step | NO_PREVIOUS_STEP | WARN | info |
| R-PPE-01 | 1 | A required item for the current step is observed absent (confidence >= threshold, on state change), or is absent at a `user_next` gate (current and next step's PPE) | PPE_MISSING | STOP | fix_ppe |
| R-PPE-01 | 1 | At a `user_next` gate, a required item has never been confidently observed | PPE_UNCONFIRMED | STOP | fix_ppe |
| R-PPE-01 | 1 | An item is observed present (confidence >= threshold) after being absent or unknown | PPE_CONFIRMED | OK | confirm |
| R-VAL-01 | 1 | Reading in the checkpoint's unit and within target ± tolerance | CHECKPOINT_MET | OK | confirm |
| R-VAL-01 | 1 | Reading in the checkpoint's unit but outside target ± tolerance; the checkpoint is not met | VALUE_OUT_OF_RANGE | WARN | adjust_value |
| R-VAL-02 | 1 | Reading unit is unknown, or differs from the matching checkpoint's unit (no silent conversion, e.g. mg vs g) | UNIT_MISMATCH | WARN | check_unit |
| R-VAL-03 | 1 | Reading cannot be assigned to a checkpoint: a reagent-bound checkpoint with no matching active reagent, or the quantity only appears in earlier steps | READING_UNATTRIBUTED | WARN | scan_reagent |
| R-TIME-01 | 1 | `user_next` before the step's `min_wait_s` has elapsed since entering it; the transition is refused | MIN_WAIT_NOT_MET | STOP | wait |
| R-TIME-02 | 1 | Time since entering the step exceeds `max_hold_s` (checked on every event incl. `timer_tick`; reported once per entry) | MAX_HOLD_EXCEEDED | WARN | proceed_now |

## Evaluation details

- **Reagent scan order:** parse the payload (R-QR-01), then check expiry (R-REA-01), then check identity or sequence (R-REA-02 / R-SEQ-01).
  All violations that apply are reported. Any rejected scan clears the active reagent, so a weight reading after a wrong bottle is not counted.
- **Reading attribution:** the reading's unit decides its dimension (mass, volume, pH). Within the current step,
  a reagent-bound checkpoint is matched by the active reagent and an unbound one by dimension. The schema makes sure each
  dimension is unambiguous within a step. The latest reading wins, so an out-of-range reading clears an earlier `CHECKPOINT_MET`.
- **Readings are assumed stable.** The perception layer emits a reading only after the display has settled.
- **user_next gate:** all failing gates are reported in the order CHECKPOINT_INCOMPLETE, MIN_WAIT_NOT_MET, PPE_MISSING,
  PPE_UNCONFIRMED. The step changes only if every gate passes.
- **PPE:** observations below `settings.ppe_min_confidence` are ignored. Only state changes produce verdicts,
  so repeated per-frame observations do not flood the output.
- **Step order:** between steps the order is strict (prerequisites must be earlier steps). Inside a step, scans and checkpoints can happen in any order.
- **After PROTOCOL_COMPLETE** the engine ignores further events. Events with a decreasing `ts` raise an error.
