"""Tally the B-method verdicts (evaluation/skeleton/compare/*.xlsx) per real config. No API calls.

  .venv/bin/python code/eval/aggregate_skeleton.py            # progress only (no per-model numbers, keeps the grader blind)
  .venv/bin/python code/eval/aggregate_skeleton.py --reveal   # per-model results, once all notices are graded

Writes evaluation/skeleton/verdicts_long.csv (one row per notice x gold item / group / unmatched output x model).
"""
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[2]  # repo root (code/<dir>/this.py)
SK = ROOT / "evaluation" / "skeleton"


def main():
    reveal = "--reveal" in sys.argv
    rows, progress = [], []
    for x in sorted((SK / "compare").glob("*.xlsx")):
        case = x.stem.split("_", 1)[1]
        key = json.loads(Path(str(x) + ".key.json").read_text(encoding="utf-8"))
        names = list(key)
        tiers = {r["gold_id"]: r["tier"] for r in csv.DictReader(open(SK / "gold" / f"{case}_gold.csv", encoding="utf-8-sig"))}
        wb = load_workbook(x, data_only=True)
        graded = 0
        for r in wb["정답별 비교"].iter_rows(min_row=2, values_only=True):
            for k, n in enumerate(names):
                v, d = r[4 + 3 * k], r[5 + 3 * k]
                graded += v is not None
                rows.append(dict(case=case, kind="item", id=r[0], tier=tiers.get(r[0], ""), config=key[n],
                                 verdict=v or "", direction=d or ""))
        for r in wb["관계 비교"].iter_rows(min_row=2, values_only=True):
            gid = str(r[0]).split(":")[0]
            for k, n in enumerate(names):
                v, d = r[2 + 3 * k], r[3 + 3 * k]
                v = {"맞음": "같음"}.get(v, v)
                rows.append(dict(case=case, kind="group", id=gid, tier="", config=key[n], verdict=v or "",
                                 direction=(d or "") if v == "다름" else ""))
        name_to_cfg = key
        for r in wb["정답에 없는 출력"].iter_rows(min_row=2, values_only=True):
            if r[0]:
                rows.append(dict(case=case, kind="unmatched", id=str(r[1]).split()[0], tier="",
                                 config=name_to_cfg.get(r[0], r[0]), verdict=r[3] or "", direction=""))
        total = sum(1 for _ in wb["정답별 비교"].iter_rows(min_row=2)) * len(names)
        progress.append((x.stem, graded, total))

    with open(SK / "verdicts_long.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["case", "kind", "id", "tier", "config", "verdict", "direction"])
        w.writeheader()
        w.writerows(rows)

    done = [p for p in progress if p[1] == p[2]]
    print(f"판정 완료 공지 {len(done)}/{len(progress)} (비교표 기준)")
    for stem, g, t in progress:
        if g < t:
            print(f"  미완료: {stem} {g}/{t}")
    if not reveal:
        return
    by = defaultdict(Counter)
    for r in rows:
        c = by[r["config"]]
        if r["kind"] == "item" and r["tier"] == "1":
            c["tier1_" + r["verdict"]] += 1
            if r["direction"] == "제외 방향":
                c["tier1_exclusion_dir"] += 1
        elif r["kind"] == "group":
            c["group_" + r["verdict"]] += 1
            if r["direction"] == "제외 방향":
                c["group_exclusion_dir"] += 1
        elif r["kind"] == "unmatched":
            c["unmatched_" + r["verdict"]] += 1
    for cfg, c in sorted(by.items()):
        print(cfg, dict(c))


if __name__ == "__main__":
    main()
