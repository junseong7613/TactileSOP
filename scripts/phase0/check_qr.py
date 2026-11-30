"""Phase 0: QR / barcode decoding check on synthetic images (no webcam).

Generates a QR code and an EAN-13 barcode in memory, applies simple
degradations (scale, rotation, blur, perspective, noise), and reports
decode success and latency. Nothing is written to disk.
"""
from __future__ import annotations

import statistics
import time

import cv2
import numpy as np

QR_PAYLOAD = "TSOP1|id=NACL-001|name=Sodium chloride (demo: table salt)|lot=L2611|exp=2027-06-30"
EAN13 = "880123456789"  # 12 digits; check digit is computed

# --- EAN-13 renderer (OpenCV has a barcode decoder but no encoder) ---------
_L = ["0001101", "0011001", "0010011", "0111101", "0100011",
      "0110001", "0101111", "0111011", "0110111", "0001011"]
_G = ["0100111", "0110011", "0011011", "0100001", "0011101",
      "0111001", "0000101", "0010001", "0001001", "0010111"]
_R = ["1110010", "1100110", "1101100", "1000010", "1011100",
      "1001110", "1010000", "1000100", "1001000", "1110100"]
_PARITY = ["LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG",
           "LGGLLG", "LGGGLL", "LGLGLG", "LGLGGL", "LGGLGL"]


def ean13_check_digit(d12: str) -> str:
    s = sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(d12))
    return str((10 - s % 10) % 10)


def render_ean13(d12: str, module_px: int = 3, height: int = 120) -> tuple[np.ndarray, str]:
    code = d12 + ean13_check_digit(d12)
    first, left, right = int(code[0]), code[1:7], code[7:]
    bits = "101"
    for c, p in zip(left, _PARITY[first]):
        bits += (_L if p == "L" else _G)[int(c)]
    bits += "01010"
    for c in right:
        bits += _R[int(c)]
    bits += "101"
    quiet = 11
    row = np.array([1] * quiet + [0 if b == "1" else 1 for b in bits] + [1] * quiet, np.uint8) * 255
    row = np.repeat(row, module_px)
    img = np.tile(row, (height, 1))
    return cv2.copyMakeBorder(img, 20, 20, 0, 0, cv2.BORDER_CONSTANT, value=255), code


def render_qr(payload: str, px: int = 300) -> np.ndarray:
    qr = cv2.QRCodeEncoder.create().encode(payload)
    qr = cv2.resize(qr, (px, px), interpolation=cv2.INTER_NEAREST)
    return cv2.copyMakeBorder(qr, 40, 40, 40, 40, cv2.BORDER_CONSTANT, value=255)


# --- degradations ------------------------------------------------------------
def on_canvas(img: np.ndarray, size: int = 640) -> np.ndarray:
    canvas = np.full((size, size), 200, np.uint8)
    h, w = img.shape
    s = min(1.0, (size - 20) / max(h, w))
    img = cv2.resize(img, (int(w * s), int(h * s)))
    h, w = img.shape
    y, x = (size - h) // 2, (size - w) // 2
    canvas[y:y + h, x:x + w] = img
    return canvas


def variants(img: np.ndarray) -> dict[str, np.ndarray]:
    base = on_canvas(img)
    n = base.shape[0]
    out = {"clean": base}
    for s in (0.5, 0.3):
        small = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
        out[f"scale{s}"] = on_canvas(small)
    for a in (15, 45):
        m = cv2.getRotationMatrix2D((n / 2, n / 2), a, 0.8)
        out[f"rot{a}"] = cv2.warpAffine(base, m, (n, n), borderValue=200)
    out["blur5"] = cv2.GaussianBlur(base, (5, 5), 0)
    out["blur9"] = cv2.GaussianBlur(base, (9, 9), 0)
    src = np.float32([[0, 0], [n, 0], [n, n], [0, n]])
    dst = np.float32([[n * .15, n * .05], [n * .9, n * .15], [n * .85, n * .9], [n * .1, n * .95]])
    out["perspective"] = cv2.warpPerspective(base, cv2.getPerspectiveTransform(src, dst), (n, n), borderValue=200)
    rng = np.random.default_rng(0)
    out["noise"] = np.clip(base.astype(np.int16) + rng.normal(0, 25, base.shape), 0, 255).astype(np.uint8)
    out["dark"] = (base * 0.35).astype(np.uint8)
    return out


def timed(fn, img, reps: int = 5):
    times, result = [], None
    for _ in range(reps):
        t = time.perf_counter()
        result = fn(img)
        times.append((time.perf_counter() - t) * 1000)
    return result, statistics.median(times)


def main() -> None:
    qr_det = cv2.QRCodeDetector()
    qr_aruco = cv2.QRCodeDetectorAruco()
    bc_det = cv2.barcode.BarcodeDetector()

    def dec_qr(d):
        return lambda im: d.detectAndDecode(im)[0]

    def dec_bc(im):
        ok, infos, _types, _pts = bc_det.detectAndDecodeWithType(im)
        return infos[0] if ok and infos else ""

    print(f"OpenCV {cv2.__version__}")
    print(f"{'variant':<12} {'QR':>14} {'QR(aruco)':>14} {'EAN-13':>14}")
    qr_img = render_qr(QR_PAYLOAD)
    bc_img, code = render_ean13(EAN13)
    qv, bv = variants(qr_img), variants(bc_img)
    totals = [0, 0, 0]
    for name in qv:
        cells = []
        for i, (fn, img, want) in enumerate((
            (dec_qr(qr_det), qv[name], QR_PAYLOAD),
            (dec_qr(qr_aruco), qv[name], QR_PAYLOAD),
            (dec_bc, bv[name], code),
        )):
            got, ms = timed(fn, img)
            ok = got == want
            totals[i] += ok
            cells.append(f"{'OK' if ok else 'FAIL':>4} {ms:6.1f}ms")
        print(f"{name:<12} " + " ".join(f"{c:>14}" for c in cells))
    n = len(qv)
    print(f"{'total':<12} {totals[0]:>11}/{n} {totals[1]:>11}/{n} {totals[2]:>11}/{n}")


if __name__ == "__main__":
    main()
