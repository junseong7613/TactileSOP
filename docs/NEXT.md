# Next Steps (written 2026-11-30, end of Phase 1.1)

## Phase 2a — reagent module, live

Goal: turn the webcam into the event source for the reagent rules, and close the known limitation
"scanned bottle ≠ bottle actually used" (docs/RULES.md, Known limitations).

1. **Live QR → events** (`src/tactilesop/perception/reagent/`)
   - Capture loop with `cv2.QRCodeDetectorAruco` (the decoder measured in Phase 0 and used for the label self-check).
     Use multi-code decoding so several bottles can be in view at once.
   - Debounce: emit `reagent_scanned` / `qr_scanned` only after the same payload is seen in N consecutive frames,
     and do not re-emit the same payload within a hold-off window. Timestamps come from a monotonic session clock.
   - Frames stay in memory; nothing is written to disk unless data collection is explicitly started (data/captures, git-ignored).
2. **Hand detection → bottle in hand**
   - Pick a hand detector with an Apache-2.0 or MIT license that runs offline (candidate: MediaPipe Hand Landmarker, Apache-2.0;
     check the license of both the model file and the runtime before use, and record it in DECISIONS). Ultralytics models are excluded (AGPL).
   - A QR counts as "in hand" when its box overlaps or adjoins a detected hand for several frames.
     Labels are printed on 2–3 sides of each bottle so that one face stays visible while the bottle is held.
   - New event, e.g. `source_observed{reagent_id, payload, in_hand, confidence}`.
   - Measure latency on CPU, iGPU and NPU (OpenVINO) where the model allows.
3. **New rules (R-SRC-01)**, with scenarios and an updated RULES.md (rule table, Known limitations):
   - `SOURCE_UNVERIFIED` (WARN): a weighing value arrives, but no bottle matching the active reagent was seen in hand
     during the weighing.
   - `WRONG_SOURCE` (STOP): the bottle seen in hand during weighing is not the active (scanned) reagent.
   - Decide the time window and the evidence fields. As always: deterministic, `today` injected, every reason code covered by a scenario.
4. **Demo `scripts/live_reagent.py`**: webcam → QR/hand events → rule engine → verdicts on screen and console.
   Start with the `reagent_check` and `weigh` steps of `protocols/pbs_1x_1L.yaml`; scale readings may be typed in by hand
   until the display module (Phase 2b) exists.
5. **`docs/EVAL_REAGENT.md`**: evaluation protocol for the reagent module, written before measuring.
   - Conditions: distance (e.g. 30 / 50 / 80 cm), label angle, lighting, gloved hands, bottle moving or still, several bottles in view.
   - Metrics: decode rate per condition, time to first decode, wrong-identity rate (target 0), in-hand attribution
     precision/recall, end-to-end latency from bottle shown to verdict.
   - Trials per condition, how ground truth is logged (scripted sequence), and how any collected frames are stored (data/captures only).
6. Carried over: live webcam OCR measurement (deferred from Phase 0) and the OCR cross-check of printed text against the QR.

## Props to prepare

- 4 or more bottles, each with its printed label (`data/props/labels/`) attached on 2–3 sides
- Kitchen scale with 0.01 g resolution
- Gloves, safety glasses, a white outer garment (stand-in for a lab coat)
- Table salt, sugar, water (safe substitutes only)

## Measured numbers so far (for the CV / write-ups)

Use them only with their conditions. They are latency figures, not accuracy claims.

| Figure | Value | Conditions |
|---|---|---|
| QR decode time per frame | 21.5 ms median (max 33.3 ms) | OpenCV 5.1 `QRCodeDetectorAruco`, 1280x720 webcam frames, CPU (Intel Core Ultra 5 226V), 60 s live session with one test label; every decoded payload was correct, 0 wrong decodes |
| Small VLM answer time | about 0.6 s per request | llama.cpp (Vulkan) on Intel Arc 130V iGPU, model already loaded: SmolVLM2-500M Q8_0 0.56–0.61 s, Qwen3-VL-2B Q4_K_M 0.62–0.68 s; questions about a clean synthetic label; first request about 3 s; CPU 2.8–4.0 s |
| Automated tests | 133 passing | pytest, including 18 event scenarios that match expected verdicts exactly |
| Rule engine size | 19 rules, 34 reason codes (11 OK, 12 WARN, 11 STOP) | docs/RULES.md, engine 0.2.0; table checked against the code by tests |

Other measurements (webcam 30.1 fps, OCR about 140 ms per label, OpenVINO MobileNetV2 CPU 3.06 / iGPU 0.52 / NPU 0.76 ms)
are in docs/DECISIONS.md.
