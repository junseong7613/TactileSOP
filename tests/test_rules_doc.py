"""docs/RULES.md must list exactly the rules and reason codes implemented in the engine."""
import re
from pathlib import Path

from tactilesop.rules.engine import REASONS, RULES

DOC = Path(__file__).resolve().parents[1] / "docs" / "RULES.md"
ROW = re.compile(r"^\| (R-[A-Z]+-\d+) \| (\S+) \| .+ \| ([A-Z_]+) \| (OK|WARN|STOP) \| ([a-z_]+) \|$")


def test_rules_doc_matches_engine():
    rows = [m.groups() for line in DOC.read_text(encoding="utf-8").splitlines() if (m := ROW.match(line))]
    documented = {code: (rule, ver, level, guidance) for rule, ver, code, level, guidance in rows}
    implemented = {code: (rule, RULES[rule], level.value, guidance) for code, (rule, level, guidance) in REASONS.items()}
    assert len(rows) == len(documented), "duplicate reason codes in RULES.md"
    assert documented == implemented
    assert {r for r, *_ in rows} == set(RULES)
