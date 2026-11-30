"""Phase 0: Tesseract OCR check on a synthetic reagent label (no webcam).

Renders a printed-style label in memory, applies degradations, runs Tesseract,
and reports character error rate (CER) and latency. Nothing is written to disk.
"""
from __future__ import annotations

import os
import shutil
import statistics
import time

import cv2
import numpy as np
import pytesseract
from PIL import Image, ImageDraw, ImageFont

DEFAULT_TESSERACT = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
LABEL_LINES = [
    "SODIUM CHLORIDE",
    "Demo substitute: table salt",
    "LOT L2611   EXP 2027-06-30",
    "ID NACL-001",
]


def find_tesseract() -> str:
    path = os.environ.get("TESSERACT_CMD") or shutil.which("tesseract") or DEFAULT_TESSERACT
    if not os.path.exists(path) and not shutil.which(path):
        raise SystemExit(f"Tesseract not found (tried {path}). Set TESSERACT_CMD.")
    return path


def render_label() -> np.ndarray:
    w, h = 900, 300
    img = Image.new("L", (w, h), 255)
    d = ImageDraw.Draw(img)
    try:
        big = ImageFont.truetype("arialbd.ttf", 56)
        small = ImageFont.truetype("arial.ttf", 34)
    except OSError:
        big = small = ImageFont.load_default()
    d.rectangle([5, 5, w - 6, h - 6], outline=0, width=4)
    y = 25
    for i, line in enumerate(LABEL_LINES):
        f = big if i == 0 else small
        d.text((30, y), line, fill=0, font=f)
        y += 75 if i == 0 else 55
    return np.array(img)


def variants(img: np.ndarray) -> dict[str, np.ndarray]:
    out = {"clean": img}
    out["scale0.5"] = cv2.resize(img, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    out["scale0.35"] = cv2.resize(img, None, fx=0.35, fy=0.35, interpolation=cv2.INTER_AREA)
    h, w = img.shape
    m = cv2.getRotationMatrix2D((w / 2, h / 2), 5, 1.0)
    out["rot5"] = cv2.warpAffine(img, m, (w, h), borderValue=255)
    out["blur3"] = cv2.GaussianBlur(img, (3, 3), 0)
    out["blur7"] = cv2.GaussianBlur(img, (7, 7), 0)
    rng = np.random.default_rng(0)
    out["noise"] = np.clip(img.astype(np.int16) + rng.normal(0, 30, img.shape), 0, 255).astype(np.uint8)
    grad = np.linspace(0.35, 1.0, w)[None, :]
    out["uneven_light"] = (img * grad).astype(np.uint8)
    return out


def cer(ref: str, hyp: str) -> float:
    ref, hyp = " ".join(ref.split()), " ".join(hyp.split())
    prev = list(range(len(hyp) + 1))
    for i, rc in enumerate(ref, 1):
        cur = [i]
        for j, hc in enumerate(hyp, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (rc != hc)))
        prev = cur
    return prev[-1] / max(1, len(ref))


def preprocess(img: np.ndarray) -> np.ndarray:
    # Upscale small text and binarize; typical cheap pipeline for printed labels.
    if img.shape[1] < 1200:
        img = cv2.resize(img, None, fx=1200 / img.shape[1], fy=1200 / img.shape[1], interpolation=cv2.INTER_CUBIC)
    return cv2.adaptiveThreshold(img, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 15)


def main() -> None:
    pytesseract.pytesseract.tesseract_cmd = find_tesseract()
    print(f"Tesseract {pytesseract.get_tesseract_version()}")
    ref = "\n".join(LABEL_LINES)
    cfg = "--oem 1 --psm 6"
    print(f"{'variant':<14} {'raw CER':>8} {'raw ms':>8} {'prep CER':>9} {'prep ms':>8}")
    for name, im in variants(render_label()).items():
        row = []
        for f in (lambda x: x, preprocess):
            times = []
            for _ in range(3):
                t = time.perf_counter()
                txt = pytesseract.image_to_string(f(im), lang="eng", config=cfg)
                times.append((time.perf_counter() - t) * 1000)
            row += [cer(ref, txt), statistics.median(times)]
        print(f"{name:<14} {row[0]:8.3f} {row[1]:8.0f} {row[2]:9.3f} {row[3]:8.0f}")
    print("\nSample (clean):")
    print(pytesseract.image_to_string(render_label(), lang="eng", config=cfg).strip())


if __name__ == "__main__":
    main()
