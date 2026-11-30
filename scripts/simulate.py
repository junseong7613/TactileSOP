"""Run event scenarios through the rule engine (no camera).

Usage:
  python scripts/simulate.py tests/scenarios/wrong_reagent.yaml [more.yaml ...] [--json]
  python scripts/simulate.py tests/scenarios/*.yaml

Prints each verdict and checks it against the scenario's `expected` list.
Exit code 1 if any scenario does not match.
"""
from __future__ import annotations

import argparse
import glob
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tactilesop.simulation import compare, load_scenario, run_scenario  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("scenarios", nargs="+")
    ap.add_argument("--json", action="store_true", help="print full verdicts as JSON lines")
    args = ap.parse_args()
    paths = [p for pat in args.scenarios for p in (sorted(glob.glob(pat)) or [pat])]
    failed = 0
    for path in paths:
        sc = load_scenario(path)
        verdicts = run_scenario(sc)
        print(f"== {sc.name}: {sc.description}")
        for v in verdicts:
            if args.json:
                print(v.to_json())
            else:
                print(f"  t={v.ts:7.1f}  {v.level.value:<4} {v.reason_code:<22} step={v.step_id:<16} "
                      f"{v.rule_id}  [{v.guidance}]")
        problems = compare(verdicts, sc.expected)
        if problems:
            failed += 1
            print("  MISMATCH:")
            for p in problems:
                print(f"    {p}")
        else:
            print(f"  match ({len(verdicts)} verdicts)")
    print(f"\n{len(paths) - failed}/{len(paths)} scenarios match")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
