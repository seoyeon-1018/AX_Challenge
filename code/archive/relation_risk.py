"""Structural risk of exclusion-direction errors per run tag (no model calls, no human verdicts).

Usage: .venv/bin/python code/archive/relation_risk.py

The rule engine applies tier-1 facts (eligibility, exclusions, campus, target_term, prerequisite, selection)
to a student. A fact whose text carries an exception or alternative ("단", "또는", "~도 가능", "한하여", ...)
but has no machine-usable relation (group logic all/any/branch, or a scope other than 전체) can only be
applied as a stand-alone requirement, which is how a student who qualifies through the exception gets
excluded (e.g. munurim "2·3학년" + "휴학 중인 자" + "5·6년제 2~4학년" all required -> nobody qualifies).
Counts are candidates, not verified errors: a sentence can state the relation inside its own text, which
graders accept (plan 7.2) but the rule engine cannot use without parsing it.

Writes evaluation/relation_risk.csv.
"""
import csv
import json
import re
from collections import defaultdict

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "extract"))  # pipeline, extract_v2
from extract_v2 import normalize
from pipeline import ROOT

TIER1 = {"eligibility", "exclusions", "campus", "target_term", "prerequisite", "selection"}
BRANCH = re.compile(r"(?<![가-힣])단[,\s)]|또는|가능|포함|예외|한하여|한함|경우|제외하고|에도|이거나|혹은")
RELATION = {"all", "any", "branch"}


def main():
    per_tag = defaultdict(lambda: defaultdict(int))
    cases = defaultdict(set)
    for path in sorted((ROOT / "cases").glob("*/outputs_v2/*")):
        runs = sorted(r for r in path.iterdir() if (r / "result.json").exists())
        if not runs:
            continue
        tag, case = path.name, path.parent.parent.name
        cases[tag].add(case)
        result = json.loads((runs[-1] / "result.json").read_text(encoding="utf-8"))
        seen, c = set(), per_tag[tag]
        for f in result["facts"]:
            if f["field"] not in TIER1:
                continue
            key = normalize(f["raw"])
            if key in seen:
                continue
            seen.add(key)
            related = f["group_logic"] in RELATION or (f["scope"] or "전체") != "전체"
            branch = bool(BRANCH.search(f["raw"]))
            c["tier1_unique"] += 1
            c["with_relation"] += related
            c["branch_worded"] += branch
            c["branch_without_relation"] += branch and not related
    rows = []
    for tag, c in sorted(per_tag.items()):
        rows.append({"tag": tag, "notices": len(cases[tag]), "tier1_unique": c["tier1_unique"],
                     "with_relation_pct": round(100 * c["with_relation"] / max(1, c["tier1_unique"]), 1),
                     "branch_worded": c["branch_worded"], "branch_without_relation": c["branch_without_relation"],
                     "branch_without_relation_pct": round(100 * c["branch_without_relation"] / max(1, c["branch_worded"]), 1)})
    with (ROOT / "evaluation" / "relation_risk.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"{'tag':<22}{'tier1':>6}{'관계%':>7}{'분기문구':>8}{'관계없음':>8}{'%':>7}")
    for r in rows:
        print(f"{r['tag']:<22}{r['tier1_unique']:>6}{r['with_relation_pct']:>7}{r['branch_worded']:>8}"
              f"{r['branch_without_relation']:>8}{r['branch_without_relation_pct']:>7}")


if __name__ == "__main__":
    main()
