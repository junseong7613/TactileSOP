"""Generated labels must carry a spec-conformant QR that round-trips through the OpenCV decoder."""
from pathlib import Path

import pytest

from make_labels import decode_qr, render_label
from tactilesop.perception.reagent.payload import PayloadError, ReagentPayload, parse_payload
from tactilesop.simulation import load_inventory

INVENTORY = load_inventory(Path(__file__).resolve().parents[1] / "protocols" / "demo_labels.yaml")


@pytest.mark.parametrize("key", sorted(INVENTORY))
def test_label_qr_roundtrip(key):
    entry = INVENTORY[key]
    img, payload = render_label(entry)
    decoded = decode_qr(img)
    assert decoded == payload
    p = parse_payload(decoded)
    assert not isinstance(p, PayloadError)
    assert p.kind == entry.get("type", "reagent")
    if isinstance(p, ReagentPayload):
        assert (p.reagent_id, p.lot, p.expiry.isoformat()) == (entry["id"], str(entry["lot"]), str(entry["exp"]))


def test_inventory_has_valid_and_expired_items():
    from datetime import date
    today = date(2026, 11, 30)
    exps = [e["exp"] for e in INVENTORY.values() if e.get("type", "reagent") == "reagent"]
    dues = [e["cal_due"] for e in INVENTORY.values() if e.get("type") == "calibration"]
    assert any(x < today for x in exps) and any(x >= today for x in exps)
    assert any(x < today for x in dues) and any(x >= today for x in dues)
    assert {e.get("type", "reagent") for e in INVENTORY.values()} == {"reagent", "operator", "calibration", "product"}
