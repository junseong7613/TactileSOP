"""Phase 0: webcam capture check with live QR decoding and on-demand OCR.

Frames are processed in memory only; nothing is saved to disk.

Usage:
  python check_webcam.py --list                 # probe camera indices
  python check_webcam.py [--index 0] [--seconds 60]
Keys in the preview window: o = OCR the center box, q / Esc = quit.
"""
from __future__ import annotations

import argparse
import statistics
import time

import cv2
import pytesseract

from check_ocr import find_tesseract

BACKENDS = {"dshow": cv2.CAP_DSHOW, "msmf": cv2.CAP_MSMF}


def probe(max_index: int = 4) -> None:
    for name, be in BACKENDS.items():
        for i in range(max_index):
            cap = cv2.VideoCapture(i, be)
            ok, frame = cap.read() if cap.isOpened() else (False, None)
            if ok:
                print(f"{name} index {i}: {frame.shape[1]}x{frame.shape[0]}")
            cap.release()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--index", type=int, default=0)
    ap.add_argument("--backend", choices=BACKENDS, default="dshow")
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=720)
    ap.add_argument("--seconds", type=float, default=60)
    args = ap.parse_args()
    if args.list:
        probe()
        return

    pytesseract.pytesseract.tesseract_cmd = find_tesseract()
    t_open = time.perf_counter()
    cap = cv2.VideoCapture(args.index, BACKENDS[args.backend])
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, args.width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, args.height)
    ok, frame = cap.read()
    if not ok:
        raise SystemExit(f"Cannot read from camera index {args.index} ({args.backend})")
    print(f"opened in {time.perf_counter() - t_open:.2f}s, frame {frame.shape[1]}x{frame.shape[0]}, "
          f"reported fps {cap.get(cv2.CAP_PROP_FPS):.0f}")

    det = cv2.QRCodeDetectorAruco()
    frame_ts, qr_ms, decoded = [], [], {}
    n_frames = n_hits = 0
    last_text, ocr_runs = "", []
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < args.seconds:
        ok, frame = cap.read()
        if not ok:
            break
        frame_ts.append(time.perf_counter())
        n_frames += 1
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        t = time.perf_counter()
        text, pts, _ = det.detectAndDecode(gray)
        qr_ms.append((time.perf_counter() - t) * 1000)
        view = frame.copy()
        if text:
            n_hits += 1
            decoded[text] = decoded.get(text, 0) + 1
            last_text = text
            cv2.polylines(view, [pts.astype(int).reshape(-1, 1, 2)], True, (0, 255, 0), 3)
        h, w = gray.shape
        box = (w // 4, h // 3, 3 * w // 4, 2 * h // 3)
        cv2.rectangle(view, box[:2], box[2:], (255, 200, 0), 1)
        fps = (len(frame_ts) - 1) / (frame_ts[-1] - frame_ts[0]) if len(frame_ts) > 1 else 0
        cv2.putText(view, f"fps {fps:4.1f}  qr {qr_ms[-1]:4.0f}ms  hits {n_hits}/{n_frames}",
                    (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 255), 2)
        cv2.putText(view, f"QR: {last_text[:70]}", (10, 65), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
        cv2.putText(view, "o: OCR center box   q: quit", (10, h - 15), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
        cv2.imshow("TactileSOP phase0 webcam", view)
        key = cv2.waitKey(1) & 0xFF
        if key in (ord("q"), 27):
            break
        if key == ord("o"):
            roi = gray[box[1]:box[3], box[0]:box[2]]
            t = time.perf_counter()
            txt = pytesseract.image_to_string(roi, lang="eng", config="--oem 1 --psm 6").strip()
            ms = (time.perf_counter() - t) * 1000
            ocr_runs.append(ms)
            print(f"OCR ({ms:.0f}ms): {txt!r}")
    cap.release()
    cv2.destroyAllWindows()

    dur = frame_ts[-1] - frame_ts[0] if len(frame_ts) > 1 else 0
    print(f"\nframes {n_frames} in {dur:.1f}s -> {((n_frames - 1) / dur) if dur else 0:.1f} fps")
    if qr_ms:
        print(f"QR decode median {statistics.median(qr_ms):.1f}ms, max {max(qr_ms):.1f}ms; "
              f"frames with QR {n_hits}/{n_frames}")
    for k, v in decoded.items():
        print(f"  decoded {v}x: {k}")
    if ocr_runs:
        print(f"OCR runs {len(ocr_runs)}, median {statistics.median(ocr_runs):.0f}ms")


if __name__ == "__main__":
    main()
