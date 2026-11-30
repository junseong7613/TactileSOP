"""Generate printable demo labels: QR (docs/QR_SPEC.md) + human-readable text.

Reads protocols/demo_labels.yaml and writes one PNG per label to data/props/labels/:
reagent bottles, operator badges, instrument calibration labels and product label samples.
Every label is marked as a demo. No real company names or real people.

Usage: python scripts/make_labels.py [--inventory protocols/demo_labels.yaml] [--out data/props/labels]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tactilesop.perception.reagent.payload import PayloadError, parse_payload  # noqa: E402
from tactilesop.simulation import label_payload, load_inventory  # noqa: E402

W, H = 1200, 480     # ~100 x 40 mm at 300 dpi
QR_PX = 400


def _font(name: str, size: int) -> ImageFont.ImageFont:
    try:
        return ImageFont.truetype(name, size)
    except OSError:
        return ImageFont.load_default()


def _text(entry: dict) -> tuple[str, list[str], str, str, str]:
    """(title, detail lines, emphasized line, footer line 1, footer line 2) for each label type."""
    kind = entry.get("type", "reagent")
    if kind == "reagent":
        spec = [f"ID {entry['id']}"] + ([f"Grade {entry['grade']}"] if entry.get("grade") else []) \
            + ([str(entry["conc"])] if entry.get("conc") else [])
        return (entry["name"], ["   ".join(spec), f"LOT {entry['lot']}"], f"EXP {entry['exp']}",
                f"DEMO SUBSTITUTE: {entry['substitute']}", "Not a real reagent. Not for lab use.")
    if kind == "operator":
        return ("OPERATOR BADGE", [entry.get("name", ""), ""], entry["operator"],
                "DEMO BADGE", "Fictional operator for testing.")
    if kind == "calibration":
        return ("CALIBRATION", [f"{entry['equipment_id']}   ({entry['equipment_type']})",
                                f"Calibrated {entry['cal_date']}"], f"DUE {entry['cal_due']}",
                "DEMO LABEL", "Not a real calibration record.")
    if kind == "product":
        return (entry["product"], [f"Batch {entry['batch']}   Op {entry['operator']}",
                                   f"Prepared {entry['prep_date']}"], f"USE BY {entry['use_by']}",
                "DEMO PRODUCT LABEL", "Contains safe substitutes only.")
    raise ValueError(f"unknown label type {kind}")


def render_label(entry: dict) -> tuple[np.ndarray, str]:
    payload = label_payload(entry)
    qr = cv2.QRCodeEncoder.create().encode(payload)
    scale = QR_PX // qr.shape[0]  # integer scale keeps every module the same size
    qr = cv2.resize(qr, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)

    img = Image.new("L", (W, H), 255)
    img.paste(Image.fromarray(qr), (30 + (QR_PX - qr.shape[1]) // 2, (H - qr.shape[0]) // 2))
    d = ImageDraw.Draw(img)
    d.rectangle([4, 4, W - 5, H - 5], outline=0, width=4)
    title, lines, emph, foot1, foot2 = _text(entry)
    x = QR_PX + 70
    d.text((x, 40), title, fill=0, font=_font("arialbd.ttf", 48 if len(title) < 24 else 38))
    small = _font("arial.ttf", 34)
    d.text((x, 120), lines[0], fill=0, font=small)
    d.text((x, 175), lines[1], fill=0, font=small)
    d.text((x, 230), emph, fill=0, font=_font("arialbd.ttf", 40))
    d.rectangle([x - 10, 330, W - 30, 440], fill=0)
    d.text((x, 340), foot1, fill=255, font=_font("arialbd.ttf", 30))
    d.text((x, 390), foot2, fill=255, font=_font("arial.ttf", 28))
    return np.array(img), payload


def decode_qr(img: np.ndarray) -> str:
    """Decode with the ArUco-based detector (used by the live pipeline), falling back to the classic one."""
    for det in (cv2.QRCodeDetectorAruco(), cv2.QRCodeDetector()):
        text = det.detectAndDecode(img)[0]
        if text:
            return text
    return ""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--inventory", default=str(ROOT / "protocols" / "demo_labels.yaml"))
    ap.add_argument("--out", default=str(ROOT / "data" / "props" / "labels"))
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for key, entry in load_inventory(args.inventory).items():
        img, payload = render_label(entry)
        decoded = decode_qr(img)  # self-check: the printed QR must round-trip
        if decoded != payload or isinstance(parse_payload(decoded), PayloadError):
            raise SystemExit(f"{key}: QR self-check failed")
        path = out / f"{key}.png"
        Image.fromarray(img).save(path, dpi=(300, 300))
        print(f"{path.relative_to(ROOT)}  {payload}")


if __name__ == "__main__":
    main()
