"""Regression check for the junk filter (extract_v2.junk_reason). Run after every filter change.

Usage: .venv/bin/python code/eval/check_junk_filter.py [--tags A-split,F-medium-pilot ...]

Re-applies the CURRENT junk_reason to every fact (kept and dropped) of the latest run of each tag in
cases/<case>/outputs_v2/<tag>/, without calling any model. A fact the current filter would drop is
flagged when either
  - a person judged it 맞음 / 맞음(불필요) in evaluation/manual_check_A-split_final.csv, or
  - it looks like a gold item of the same notice (evaluation/gold_draft_v0.csv; text similarity, so a
    flag is a candidate for a person to look at, not a verdict).
Writes logs/junk_filter_check.csv (every fact the current filter drops) and exits 1 if anything is flagged.
Read-only for extract_v2.py and the run folders.
"""
import csv
import difflib
import json
import sys
from collections import Counter, defaultdict

from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "extract"))  # pipeline, extract_v2
from extract_v2 import junk_reason, load_sources, normalize, quote_in
from pipeline import ROOT

CASES = ROOT / "cases"
OK_VERDICTS = {"맞음", "맞음(불필요)"}
GOLD_RATIO = 0.75


def latest_runs(tags):
    for case_dir in sorted(p for p in CASES.iterdir() if (p / "outputs_v2").is_dir()):
        for tag_dir in sorted((case_dir / "outputs_v2").iterdir()):
            if tags and tag_dir.name not in tags:
                continue
            runs = sorted(r for r in tag_dir.iterdir() if (r / "result.json").exists())
            if runs:
                yield case_dir, tag_dir.name, runs[-1]


def gold_match(raw, golds):
    """Best (gold_id, ratio) by normalized text; containment of a gold item of 4+ chars counts as 1.0."""
    r = normalize(raw)
    best = ("", 0.0)
    for gid, g in golds:
        ratio = 1.0 if len(g) >= 4 and g in r else difflib.SequenceMatcher(None, r, g).ratio()
        if ratio > best[1]:
            best = (gid, ratio)
    return best


def main():
    tags = set(sys.argv[sys.argv.index("--tags") + 1].split(",")) if "--tags" in sys.argv else set()
    human = {}
    for r in csv.DictReader((ROOT / "evaluation" / "manual_check_A-split_final.csv").open(encoding="utf-8-sig")):
        human[(r["case"], normalize(r["raw"]))] = r["final"]
    golds = defaultdict(list)
    for r in csv.DictReader((ROOT / "evaluation" / "gold_draft_v0.csv").open(encoding="utf-8-sig")):
        golds[r["case_id"]].append((r["gold_id"], normalize(r["gold_item"])))

    sources_cache, rows, per_tag = {}, [], defaultdict(Counter)
    for case_dir, tag, run in latest_runs(tags):
        case = case_dir.name
        if case not in sources_cache:
            manifest = json.loads((case_dir / "manifest.json").read_text(encoding="utf-8"))
            sources_cache[case] = load_sources(case_dir, manifest)
        sources = sources_cache[case]
        result = json.loads((run / "result.json").read_text(encoding="utf-8"))
        facts = [(f, "") for f in result["facts"]] + [(d["fact"], d["reason"]) for d in result["dropped"]]
        for fact, old_reason in facts:
            now = junk_reason(fact, None, sources)
            c = per_tag[tag]
            c["facts"] += 1
            c["dropped_at_run"] += bool(old_reason)
            if not now:
                c["newly_kept"] += bool(old_reason)
                continue
            c["dropped_now"] += 1
            c["newly_dropped"] += not old_reason
            verdict = human.get((case, normalize(fact["raw"])), "") if tag == "A-split" else ""
            gid, ratio = gold_match(fact["raw"], golds[case])
            flag = []
            if verdict in OK_VERDICTS:
                flag.append(f"사람 판정 {verdict}")
            if ratio >= GOLD_RATIO:
                flag.append(f"정답 {gid}와 비슷 ({ratio:.2f})")
            c["flagged"] += bool(flag)
            rows.append({"tag": tag, "case": case, "run": run.name, "reason_now": now, "reason_at_run": old_reason,
                         "flag": "; ".join(flag), "human_verdict": verdict, "gold_id": gid, "gold_ratio": round(ratio, 2),
                         "quote_in_source": any(quote_in(fact["quote"], s["text"]) for s in sources),
                         "field": fact["field"], "raw": fact["raw"], "quote": fact["quote"]})

    out = ROOT / "logs" / "junk_filter_check.csv"
    with out.open("w", newline="", encoding="utf-8-sig") as f:
        keys = ["tag", "case", "run", "reason_now", "reason_at_run", "flag", "human_verdict", "gold_id", "gold_ratio",
                "quote_in_source", "field", "raw", "quote"]
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)
    print(f"{'tag':<22}{'facts':>7}{'drop@run':>9}{'drop now':>9}{'new drop':>9}{'new keep':>9}{'FLAGGED':>8}")
    for tag, c in sorted(per_tag.items()):
        print(f"{tag:<22}{c['facts']:>7}{c['dropped_at_run']:>9}{c['dropped_now']:>9}{c['newly_dropped']:>9}"
              f"{c['newly_kept']:>9}{c['flagged']:>8}")
    flagged = [r for r in rows if r["flag"]]
    for r in flagged:
        print(f"FLAG {r['tag']} {r['case']} [{r['reason_now']}] {r['raw'][:60]!r} <- {r['flag']}")
    print(f"{out}: {len(rows)} facts dropped by the current filter, {len(flagged)} flagged")
    sys.exit(1 if flagged else 0)


if __name__ == "__main__":
    main()
