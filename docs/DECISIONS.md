# Decisions Log

## 2026-11-30 — Restart
1. Scope changed from post-hoc batch-record checking to real-time assistance during lab work.
   Detect three things: PPE compliance, correct reagent (identity + expiry), protocol adherence (order, values, timing).
2. Fully offline. Competing systems (LabOS, Viture Helix) send video to server/cloud models.
3. Perception is split into small task-specific modules; verdicts come from a deterministic rule engine
   (auditable, aligned with the direction of EU GMP Annex 22 draft). A small VLM is used only for ambiguous cases.
4. Reagent identity: QR/barcode first, OCR second (transparent/identical containers are hard to tell apart visually; cf. BioVL-QR).
5. First target procedure: buffer preparation. Demos use safe substitutes (water, salt, sugar; kitchen scale).
6. Feedback modality (haptic / voice / mixed) is decided by a user study, informed by docs/RELATED_WORK.md.
7. Python env: venv (conda-forge metadata fetch stalled previously).

## 2026-11-30 — Phase 0: environment and hardware check
Scripts: `scripts/phase0/` (check_qr, check_ocr, check_openvino, check_vlm, check_webcam). No frames are saved.
Measured on Intel Core Ultra 5 226V, 16 GB RAM, Windows 11. Synthetic = generated label images, not real scenes.

Results
- Webcam: one camera (index 0, DirectShow/MSMF). 1280x720 at 30.1 fps over 60 s; opens in ~1.3 s.
- QR (OpenCV 5.1 built-in): synthetic 10/10 variants (scale, rotation, blur, perspective, noise, dark), 11-17 ms.
  Live webcam: payload decoded correctly in every hit, no wrong decodes, median 21.5 ms / max 33 ms per 720p frame.
- EAN-13 (OpenCV barcode): synthetic 8/10; fails at very small scale and heavy blur. QR stays primary.
- Tesseract 5.4 (eng): clean synthetic label CER 0.000, ~140 ms. Rotation (5 deg) CER 0.087 -> needs deskew;
  adaptive threshold fixes uneven light but breaks on noise -> preprocessing must be chosen per condition (Phase 2).
  Live webcam OCR not yet measured.
- OpenVINO 2026.5 sees CPU, GPU (Arc 130V iGPU), NPU (AI Boost). MobileNetV2 224x224 latency (median):
  CPU 3.06 ms, GPU 0.52 ms, NPU 0.76 ms. Compile: CPU 0.1 s, GPU 2.0 s, NPU 1.0 s.
- llama.cpp b12855 (winget) has Vulkan backend; sees Arc 130V. Small VLMs via llama-server, synthetic label, 2 questions:
  - SmolVLM2-500M-Video-Instruct Q8_0: all correct. Warm request CPU ~2.8 s, Vulkan ~0.6 s.
  - Qwen3-VL-2B-Instruct Q4_K_M: all correct. Warm request CPU ~4.0 s, Vulkan ~0.65 s.
  - First Vulkan request ~3 s (warm-up) -> send a warm-up request at startup.

Decisions
1. Acceleration: small detectors (PPE etc.) via OpenVINO on iGPU or NPU; VLM via llama.cpp Vulkan on iGPU.
   NPU is a candidate for always-on detectors so the iGPU stays free for the VLM; to be measured in Phase 2.
2. VLM is too slow for per-frame use (~0.6 s); use it only for ambiguous scenes, as planned.
   Start with SmolVLM2-500M (smaller, same accuracy on the easy test); keep Qwen3-VL-2B as the stronger fallback.
3. Reagent ID: QR primary (fast and robust on webcam); OCR as secondary for expiry/name cross-check.
4. The QR payload carries reagent name, lot and expiry date, so reagent identity and expiry checks need only the QR.
   OCR is used only to cross-check the printed text against the QR (detects a wrong or swapped label).
   Live webcam OCR measurement is deferred to Phase 2 (reagent module).

Licenses
- OpenCV: Apache-2.0. Tesseract: Apache-2.0. pytesseract: Apache-2.0. llama.cpp/ggml: MIT. OpenVINO: Apache-2.0.
- SmolVLM2-500M-Video-Instruct: Apache-2.0. Qwen3-VL-2B-Instruct: Apache-2.0.
- MobileNetV2 ONNX (onnx/models), benchmark only: Apache-2.0.
- Caution: Ultralytics YOLO (v5/v8/11) is AGPL-3.0. Prefer Apache/MIT detectors for PPE (e.g. YOLOX, RT-DETR, PicoDet);
  decide in Phase 2.

## 2026-11-30 — Phase 1: protocol schema, rule engine, simulator
1. QR payload `TSOP1|key=value|...|ck=<CRC-32>` (docs/QR_SPEC.md). The CRC catches truncation and editing, not forgery.
   Three distinct reason codes: QR_PARSE_ERROR, QR_CHECKSUM_MISMATCH, QR_FIELD_MISSING (all WARN, rescan).
2. Protocol YAML validated by pydantic (`extra=forbid`). Steps are strictly ordered via prerequisites that must be
   earlier steps; inside a step, scans and checkpoints are unordered (fine-grained order varies, cf. FineBio).
3. Readings are attributed by unit dimension; mass checkpoints are bound to the reagent scanned last in the step.
   The schema rejects steps where this would be ambiguous. Units must match exactly (mg vs g -> UNIT_MISMATCH),
   no silent conversion, so the operator fixes the display instead of the system guessing.
4. Levels: OK / WARN (correctable, continue after fixing) / STOP (stop now; `user_next` is refused).
   The `user_next` gate reports every failing condition at once in a fixed order.
5. PPE verdicts only on state change and above `ppe_min_confidence` (0.5), to avoid per-frame floods.
6. The engine has no clock: `today` is injected (expiry) and times come from event `ts`. Verified by running each
   scenario three times and comparing the JSON output (tests/test_scenarios.py).
7. Rule metadata (rule_id, version, reason code, level, guidance class) lives in one table in engine.py;
   docs/RULES.md is checked against it by tests/test_rules_doc.py.
8. PBS tolerances (e.g. NaCl 8.00 ± 0.05 g, pH 7.40 ± 0.05) are demo values for a 0.01 g kitchen scale,
   not validated lab limits. Demo labels say "DEMO SUBSTITUTE" and "Not a real reagent"; no company names.
9. Readings are assumed to be stable values; detecting a settled display is the display module's job (Phase 2).

Result: 8 scenarios (normal, wrong reagent, expired lot, missing gloves, overweight, step skip, pH out of range,
short wait) match their expected verdicts exactly; 80 pytest tests pass.
