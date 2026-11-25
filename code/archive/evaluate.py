"""Aggregate manually adjudicated atomic facts; does not use Sol as ground truth."""
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

VALID = {"correct", "partial", "wrong", "missing", "unsupported"}


def calculate(rows):
    if not rows:
        raise ValueError("No evaluation rows")
    for row in rows:
        if row["verdict"] not in VALID:
            raise ValueError(f"Unreviewed/invalid verdict: {row['verdict']}")
        if not row.get("case_id") or not row.get("field"):
            raise ValueError("case_id and field required")
        if row.get("critical") not in {"yes", "no"}:
            raise ValueError("critical must be yes or no")
        gold, prediction = row.get("gold_item", "").strip(), row.get("predicted_item", "").strip()
        v = row["verdict"]
        if v == "missing" and (not gold or prediction):
            raise ValueError("missing needs gold_item only")
        if v == "unsupported" and (gold or not prediction):
            raise ValueError("unsupported needs predicted_item only")
        if v in {"correct", "partial", "wrong"} and (not gold or not prediction):
            raise ValueError("matched verdicts need both gold and prediction")
    counts = Counter(r["verdict"] for r in rows)
    tp = counts["correct"]
    fp = counts["partial"] + counts["wrong"] + counts["unsupported"]
    fn = counts["partial"] + counts["wrong"] + counts["missing"]
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = (2 * precision * recall / (precision + recall)
          if precision is not None and recall is not None and precision + recall else 0.0)
    cases = defaultdict(list)
    for row in rows:
        cases[row["case_id"]].append(row)
    return {"counts": dict(counts), "tp": tp, "fp": fp, "fn": fn,
            "precision": precision, "recall": recall, "f1": f1,
            "critical_error_rows": sum(r["critical"] == "yes" and r["verdict"] != "correct" for r in rows),
            "case_count": len(cases),
            "fully_correct_cases": sum(all(r["verdict"] == "correct" for r in rs) for rs in cases.values()),
            "definition": "partial and wrong count as both FP and FN; every gold fact and extra prediction must be adjudicated"}


if __name__ == "__main__":
    with Path(sys.argv[1]).open(encoding="utf-8-sig", newline="") as f:
        print(json.dumps(calculate(list(csv.DictReader(f))), ensure_ascii=False, indent=2))
