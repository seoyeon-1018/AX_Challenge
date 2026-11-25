"""Candidate facts per draft-gold item, to speed up the direction-only recall judgment.

  .venv/bin/python code/archive/recall_candidates.py F-low-pilot [--top 4] > /tmp/x.txt

For each gold item in evaluation/gold_draft_v0.csv prints the top-N output facts of the latest
run under the tag, ranked by character-bigram overlap (after removing whitespace). The judge
(correct / partial / missing) is written by hand; this script only proposes candidates.
"""
import csv
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # repo root (code/<dir>/this.py)


def bigrams(text):
    t = re.sub(r"\s+", "", text)
    return {t[i:i + 2] for i in range(len(t) - 1)}


def latest(case, tag):
    base = ROOT / "cases" / case / "outputs_v2" / tag
    runs = sorted(p for p in base.iterdir() if (p / "result.json").exists()) if base.exists() else []
    return json.loads((runs[-1] / "result.json").read_text(encoding="utf-8")) if runs else None


def main():
    tag = sys.argv[1]
    top = int(sys.argv[sys.argv.index("--top") + 1]) if "--top" in sys.argv else 4
    gold = list(csv.DictReader(open(ROOT / "evaluation" / "gold_draft_v0.csv", encoding="utf-8-sig")))
    cache = {}
    for g in gold:
        case = g["case_id"]
        if case not in cache:
            cache[case] = latest(case, tag)
        r = cache[case]
        print(f"\n## {g['gold_id']} [{g['field']}{' *' if g['critical'] == 'yes' else ''}] {g['gold_item']}")
        if r is None:
            print("   (no run)")
            continue
        gb = bigrams(g["gold_item"])
        scored = []
        for i, f in enumerate(r["facts"]):
            fb = bigrams(f["raw"] + " " + f["quote"])
            score = len(gb & fb) / max(1, len(gb))
            scored.append((score, i, f))
        for score, i, f in sorted(scored, key=lambda x: -x[0])[:top]:
            ev = {"auto_confirmed": "ok", "auto_confirmed_other_source": "ok*"}.get(f["evidence_status"], "??")
            grp = f" g={f['group']}({f['group_logic']})" if f["group"] else ""
            sc = f" scope={f['scope']}" if f["scope"] not in ("", "전체") else ""
            print(f"   {score:.2f} #{i} [{f['field']}] {ev}{grp}{sc} | {f['raw'][:160]}")


if __name__ == "__main__":
    main()
