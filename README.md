# TactileSOP
Offline, real-time assistant that helps hands-busy lab workers follow protocols:
PPE compliance, correct reagent, and protocol adherence. Research prototype, under development.
See docs/DECISIONS.md and docs/RELATED_WORK.md.

## Quick start (no camera needed)

```
python -m venv .venv && .venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m pytest                                   # unit + scenario tests
.venv\Scripts\python scripts/simulate.py "tests/scenarios/*.yaml"  # print verdicts per scenario
.venv\Scripts\python scripts/make_labels.py                       # demo reagent labels -> data/props/labels
```

Specs: docs/QR_SPEC.md (reagent QR payload), docs/RULES.md (rule table), protocols/pbs_1x_1L.yaml (first protocol).
Demos use safe substitutes only (salt, sugar, water) with printed labels.
