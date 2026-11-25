"""Virtual-student test (EXPERIMENT_PLAN 7.9): the same engine on gold-based rules vs model-based rules.

  .venv/bin/python code/eval/persona_test.py            # writes evaluation/persona_test.csv and prints the summary

gold  = locked human skeletons (evaluation/skeleton/gold) → structured with Haiku (evaluation/rules/gold10-haiku)
model = Opus extraction (D-medium-eval) → structured with Haiku (evaluation/rules/s1-haiku)
Deadlines are ignored here (today = 2000-01-01) so only eligibility decides.
missed       = gold not 제외, model 제외   (the costly error: an eligible student loses the scholarship)
over         = gold 제외, model not 제외   (shown although not eligible; recall-first service tolerates it)
"""
import csv
import json
from collections import Counter
from datetime import date
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))  # rule_engine
import rule_engine as E  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]  # repo root (code/<dir>/this.py)
TODAY = date(2000, 1, 1)


def run(rules, sources, prof):
    p = dict(prof)
    answers = p.pop("answers", {})
    return {case: E.evaluate(res, st, p, answers, TODAY) for case, res, st in E.load(sources, rules)}


def main():
    personas = json.loads((ROOT / "evaluation/personas.json").read_text(encoding="utf-8"))
    rows = []
    for p in personas:
        prof = {k: v for k, v in p.items() if k not in ("id", "설명")}
        g = run(ROOT / "evaluation/rules/gold10-haiku", ROOT / "evaluation/judged10_gold_sources.csv", prof)
        m = run(ROOT / "evaluation/rules/s1-haiku", ROOT / "evaluation/judged10_sources.csv", prof)
        for case in sorted(g):
            gs, ms = g[case]["status"], m.get(case, {}).get("status", "없음")
            kind = ("missed" if gs != "제외" and ms == "제외" else "over" if gs == "제외" and ms != "제외"
                    else "same" if gs == ms else "differs")
            rows.append(dict(persona=p["id"], case=case, title=E.title_of(case)[:40], gold=gs, model=ms, kind=kind,
                             gold_reasons=" / ".join(f["raw"][:50] for f, _ in g[case]["reasons"][:2]),
                             model_reasons=" / ".join(f["raw"][:50] for f, _ in m.get(case, {}).get("reasons", [])[:2])))
    out = ROOT / "evaluation/persona_test.csv"
    with open(out, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    c = Counter(r["kind"] for r in rows)
    eligible = sum(1 for r in rows if r["gold"] != "제외")
    print(f"pairs {len(rows)}: same {c['same']}, differs(추천↔확인 필요) {c['differs']}, missed {c['missed']}, over {c['over']}")
    print(f"놓친 장학금 비율 = {c['missed']}/{eligible} (정답 기준 제외되지 않는 쌍)")
    print("gold status:", Counter(r["gold"] for r in rows), "| model status:", Counter(r["model"] for r in rows))
    for r in rows:
        if r["kind"] in ("missed", "over"):
            print(f"  [{r['kind']}] {r['persona']} {r['title']} gold={r['gold']} model={r['model']}"
                  f"\n      gold 이유: {r['gold_reasons']}\n      model 이유: {r['model_reasons']}")
    print("→", out.relative_to(ROOT))


if __name__ == "__main__":
    main()
