"""Generate printable demo reagent labels (QR per docs/QR_SPEC.md + human-readable text).

Reads protocols/demo_reagents.yaml and writes one PNG per label to data/props/labels/.
Every label states that the bottle holds a safe demo substitute. No real company names.

Usage: python scripts/make_labels.py [--inventory protocols/demo_reagents.yaml] [--out data/props/labels]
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

from tactilesop.perception.reagent.payload import ReagentPayload, parse_payload  # noqa: E402
from tactilesop.simulation import label_payload, load_inventory  # noqa: E402

W, H = 1200, 480     # ~100 x 40 mm at 300 dpi
QR_PX = 400


def _font(name: str, size: int) -> ImageFont.ImageFont:
    try:
        return ImageFont.truetype(name, size)
    except OSError:
        return ImageFont.load_default()


def render_label(entry: dict) -> tuple[np.ndarray, str]:
    payload = label_payload(entry)
    qr = cv2.QRCodeEncoder.create().encode(payload)
    scale = QR_PX // qr.shape[0]  # integer scale keeps every module the same size
    qr = cv2.resize(qr, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)

    img = Image.new("L", (W, H), 255)
    img.paste(Image.fromarray(qr), (30 + (QR_PX - qr.shape[1]) // 2, (H - qr.shape[0]) // 2))
    d = ImageDraw.Draw(img)
    d.rectangle([4, 4, W - 5, H - 5], outline=0, width=4)
    x = QR_PX + 70
    d.text((x, 40), entry["name"], fill=0, font=_font("arialbd.ttf", 48 if len(entry["name"]) < 24 else 38))
    small = _font("arial.ttf", 34)
    spec = [f"ID {entry['id']}"]
    if entry.get("grade"):
        spec.append(f"Grade {entry['grade']}")
    if entry.get("conc"):
        spec.append(entry["conc"])
    d.text((x, 120), "   ".join(spec), fill=0, font=small)
    d.text((x, 175), f"LOT {entry['lot']}", fill=0, font=small)
    d.text((x, 230), f"EXP {entry['exp']}", fill=0, font=_font("arialbd.ttf", 40))
    d.rectangle([x - 10, 330, W - 30, 440], fill=0)
    d.text((x, 340), f"DEMO SUBSTITUTE: {entry['substitute']}", fill=255, font=_font("arialbd.ttf", 30))
    d.text((x, 390), "Not a real reagent. Not for lab use.", fill=255, font=_font("arial.ttf", 28))
    return np.array(img), payload


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--inventory", default=str(ROOT / "protocols" / "demo_reagents.yaml"))
    ap.add_argument("--out", default=str(ROOT / "data" / "props" / "labels"))
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    det = cv2.QRCodeDetector()
    for key, entry in load_inventory(args.inventory).items():
        img, payload = render_label(entry)
        decoded, _, _ = det.detectAndDecode(img)  # self-check: the printed QR must round-trip
        if decoded != payload or not isinstance(parse_payload(decoded), ReagentPayload):
            raise SystemExit(f"{key}: QR self-check failed")
        path = out / f"{key}.png"
        Image.fromarray(img).save(path, dpi=(300, 300))
        print(f"{path.relative_to(ROOT)}  {payload}")


if __name__ == "__main__":
    main()
