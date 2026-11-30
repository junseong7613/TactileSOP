"""Generated labels must carry a spec-conformant QR that round-trips through the OpenCV decoder."""
from pathlib import Path

import cv2
import pytest

from make_labels import render_label
from tactilesop.perception.reagent.payload import ReagentPayload, parse_payload
from tactilesop.simulation import load_inventory

INVENTORY = load_inventory(Path(__file__).resolve().parents[1] / "protocols" / "demo_reagents.yaml")


@pytest.mark.parametrize("key", sorted(INVENTORY))
def test_label_qr_roundtrip(key):
    entry = INVENTORY[key]
    img, payload = render_label(entry)
    decoded, _, _ = cv2.QRCodeDetector().detectAndDecode(img)
    assert decoded == payload
    p = parse_payload(decoded)
    assert isinstance(p, ReagentPayload)
    assert (p.reagent_id, p.lot, p.expiry.isoformat()) == (entry["id"], str(entry["lot"]), str(entry["exp"]))


def test_inventory_has_valid_and_expired_lots():
    from datetime import date
    exps = [e["exp"] for e in INVENTORY.values()]
    today = date(2026, 11, 30)
    assert any(x < today for x in exps) and any(x >= today for x in exps)
