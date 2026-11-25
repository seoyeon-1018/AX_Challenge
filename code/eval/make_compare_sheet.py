"""Blind comparison sheet: one locked gold file vs the extraction results of several configs, for human grading.

  .venv/bin/python code/eval/make_compare_sheet.py --root corpus --case 127108 \
      --gold evaluation/trial/127108_gold_v1.csv --tags D-medium-trial E-low-trial F-medium-trial \
      --out evaluation/trial/127108_compare.xlsx

Configs are shown as 모델 X/Y/Z in a seeded random order; the key goes to <out>.key.json (do not open
before grading is finished). No API calls.

Sheets:
  정답별 비교   one row per gold item: for each model, the top candidate facts (character-bigram overlap)
                with field, group(logic), scope; verdict columns 맞음 / 일부 / 없음 + 방향 (제외/포함) for tier 1
  관계 비교     each gold group next to each model's eligibility/exclusion facts with their groups
  관계 비교     one row per gold group; per model, the groups holding the first candidates of its members
  정답에 없는 출력  critical-field model facts that are no gold row's first candidate and not strongly similar
                (>= --strong-match) to any gold row: one question per row, "원문에 같은 뜻으로 있는가?"
  모델 확인필요 메모  each model's issues (source conflicts it noticed)
"""
import argparse
import csv
import json
import random
import re
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

ROOT = Path(__file__).resolve().parents[2]  # repo root (code/<dir>/this.py)
CRITICAL = {"eligibility", "exclusions", "application_period", "internal_deadline", "preferences"}
HEAD = PatternFill("solid", fgColor="DDEBF7")
WRAP = Alignment(wrap_text=True, vertical="top")


def bigrams(t):
    t = re.sub(r"\s+", "", t)
    return {t[i:i + 2] for i in range(len(t) - 1)}


def latest(root, case, tag):
    base = ROOT / root / case / "outputs_v2" / tag
    runs = sorted(p for p in base.iterdir() if (p / "result.json").exists())
    return json.loads((runs[-1] / "result.json").read_text(encoding="utf-8"))


def fact_text(i, f, groups):
    g = ""
    if f.get("group"):
        logic, parent = groups.get(f["group"], ("?", ""))
        g = f" [{f['group']}:{logic}{'←' + parent if parent else ''}]"
    sc = f" (대상: {f['scope']})" if f.get("scope") not in ("", "전체", None) else ""
    return f"#{i} {f['field']}{g}{sc}\n{f['raw']}"


def header(ws, cols):
    for c, (name, w) in enumerate(cols, 1):
        ws.cell(row=1, column=c, value=name).font = Font(bold=True)
        ws.cell(row=1, column=c).fill = HEAD
        ws.column_dimensions[ws.cell(row=1, column=c).column_letter].width = w
    ws.freeze_panes = "B2"


def validate(ws, col_letters, options, last):
    dv = DataValidation(type="list", formula1='"' + ",".join(options) + '"', allow_blank=True)
    for L in col_letters:
        dv.add(f"{L}2:{L}{last}")
    ws.add_data_validation(dv)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="corpus")
    ap.add_argument("--case", required=True)
    ap.add_argument("--gold", required=True)
    ap.add_argument("--tags", nargs="+", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=20261124)
    ap.add_argument("--top", type=int, default=2)
    ap.add_argument("--strong-match", type=float, default=0.6,
                    help="a critical fact that is nobody's first candidate still counts as matched above this overlap")
    ap.add_argument("--out-of-scope", help="regex: unmatched outputs matching it are pre-marked '범위 밖' (not graded)")
    ap.add_argument("--lockfile", help="refuse unless this lock log lists the gold file with its current sha256")
    a = ap.parse_args()
    if a.lockfile:
        import hashlib
        digest = hashlib.sha256(Path(a.gold).read_bytes()).hexdigest()
        log = Path(a.lockfile).read_text(encoding="utf-8") if Path(a.lockfile).exists() else ""
        if f"sha256={digest}" not in log:
            raise SystemExit(f"gold {a.gold} is not locked in {a.lockfile} (sha256 {digest[:12]}…): lock it first")

    gold = [r for r in csv.DictReader(open(a.gold, encoding="utf-8-sig")) if r["case_id"] == a.case]
    tags = list(a.tags)
    random.Random(a.seed).shuffle(tags)
    names = [f"모델 {x}" for x in "XYZWV"[:len(tags)]]
    results = {n: latest(a.root, a.case, t) for n, t in zip(names, tags)}
    groups = {n: {g["id"]: (g.get("logic", ""), g.get("parent", "")) for g in r.get("groups", [])}
              for n, r in results.items()}

    wb = Workbook()
    ws = wb.active
    ws.title = "정답별 비교"
    cols = [("ID", 5), ("tier", 5), ("정답 (묶음·대상)", 40)]
    for n in names:
        cols += [(f"{n} 후보", 48), (f"{n} 판정", 8), (f"{n} 방향", 8)]
    cols += [("메모", 30)]
    header(ws, cols)
    best = {n: [0.0] * len(r["facts"]) for n, r in results.items()}
    best_gold = {n: [""] * len(r["facts"]) for n, r in results.items()}
    top1 = {n: {} for n in names}  # gold_id -> fact index used as the first candidate
    for r_i, g in enumerate(gold, 2):
        grp = f" [{g['group_id']}:{g['group_logic']}{'←' + g['parent_group'] if g.get('parent_group') else ''}]" \
            if g["group_id"] else ""
        sc = f" (대상: {g['scope']})" if g["scope"] else ""
        vals = [g["gold_id"], g["tier"], f"{g['field']}{grp}{sc}\n{g['gold_item']}"]
        gb = bigrams(g["gold_item"] + " " + g["source_quote"])
        for n in names:
            facts = results[n]["facts"]
            scored = []
            for i, f in enumerate(facts):
                s = len(gb & bigrams(f["raw"] + " " + f["quote"])) / max(1, len(gb))
                if s > best[n][i]:
                    best[n][i], best_gold[n][i] = s, g["gold_id"]
                scored.append((s, i, f))
            top = sorted(scored, key=lambda x: -x[0])[:a.top]
            if top and top[0][0] > 0.1:
                top1[n][g["gold_id"]] = top[0][1]
            vals += ["\n\n".join(fact_text(i, f, groups[n]) for s, i, f in top if s > 0.1) or "(후보 없음)", "", ""]
        vals += [""]
        if g["tier"] == "범위밖":
            for k in range(len(names)):
                vals[3 + 3 * k + 1] = "범위 밖"
            vals[-1] = "대학생이 신청할 수 없는 부분 (판정 불필요)"
        for c, v in enumerate(vals, 1):
            ws.cell(row=r_i, column=c, value=v).alignment = WRAP
    last = len(gold) + 1
    vcols = [ws.cell(row=1, column=4 + 3 * k + 1).column_letter for k in range(len(names))]
    dcols = [ws.cell(row=1, column=4 + 3 * k + 2).column_letter for k in range(len(names))]
    validate(ws, vcols, ["맞음", "일부", "없음", "범위 밖"], last)
    validate(ws, dcols, ["제외 방향", "포함 방향", "-"], last)

    ws2 = wb.create_sheet("관계 비교")
    cols2 = [("정답 묶음", 45)]
    for n in names:
        cols2 += [(f"{n} 표현", 55), (f"{n} 같은 관계인가", 10), (f"{n} 방향", 9)]
    cols2 += [("메모", 30)]
    header(ws2, cols2)
    gold_groups = {}
    for g in gold:
        if g["group_id"]:
            gold_groups.setdefault(g["group_id"], []).append(g)
    LOGIC = {"all": "모두 충족", "any": "하나만 충족", "branch": "대상별", "list": "목록", "unknown": "관계 모름"}
    row = 2
    for gid, members in gold_groups.items():
        par = members[0].get("parent_group", "")
        txt = f"{gid}: {LOGIC.get(members[0]['group_logic'], members[0]['group_logic'])}" + \
              (f" (상위 {par})" if par else "") + "\n" + "\n".join(
                  f"- {m['gold_id']} {m['gold_item']}" + (f" (대상: {m['scope']})" if m["scope"] else "") for m in members)
        vals = [txt]
        for n in names:
            facts = results[n]["facts"]
            idx = sorted({top1[n][m["gold_id"]] for m in members if m["gold_id"] in top1[n]})
            mgroups = {facts[i].get("group") for i in idx if facts[i].get("group")}
            lines = []
            for mg in sorted(mgroups):
                lg, pa = groups[n].get(mg, ("?", ""))
                lines.append(f"[{mg}: {LOGIC.get(lg, lg)}{' (상위 ' + pa + ')' if pa else ''}]")
                lines += [f"  - #{i} {f['raw']}" + (f" (대상: {f['scope']})" if f.get('scope') not in ('', '전체', None) else "")
                          for i, f in enumerate(facts) if f.get("group") == mg]
            loose = [i for i in idx if not facts[i].get("group")]
            if loose:
                lines.append("[묶음 없음]")
                lines += [f"  - #{i} {facts[i]['raw']}" for i in loose]
            vals += ["\n".join(lines) or "(대응 출력 없음)", "", ""]
        vals += [""]
        for c, v in enumerate(vals, 1):
            ws2.cell(row=row, column=c, value=v).alignment = WRAP
        row += 1
    validate(ws2, [ws2.cell(row=1, column=2 + 3 * k + 1).column_letter for k in range(len(names))],
             ["같음", "다름", "모름"], max(row, 2))
    validate(ws2, [ws2.cell(row=1, column=2 + 3 * k + 2).column_letter for k in range(len(names))],
             ["제외 방향", "포함 방향", "-"], max(row, 2))

    ws3 = wb.create_sheet("정답에 없는 출력")
    header(ws3, [("모델", 8), ("출력", 70), ("인용", 50), ("원문에 같은 뜻으로 있는가", 14), ("메모", 30)])
    row = 2
    for n in names:
        for i, f in enumerate(results[n]["facts"]):
            if f["field"] in CRITICAL and i not in set(top1[n].values()) and best[n][i] < a.strong_match:
                hint = f"참고: 정답 {best_gold[n][i]}행과 비슷함 (조각일 수 있음)" if best[n][i] >= 0.35 else ""
                verdict = ""
                txt = f["raw"] + " " + (f.get("scope") or "") + " " + f["quote"]
                if a.out_of_scope and re.search(a.out_of_scope, txt) and "대학생" not in txt:
                    verdict, hint = "범위 밖", "대학생이 신청할 수 없는 부분 (판정 불필요)"
                for c, v in enumerate([n, fact_text(i, f, groups[n]), f["quote"], verdict, hint], 1):
                    ws3.cell(row=row, column=c, value=v).alignment = WRAP
                row += 1
    validate(ws3, ["D"], ["있음", "없음", "모름", "범위 밖"], max(row, 2))

    ws4 = wb.create_sheet("모델 확인필요 메모")
    header(ws4, [("모델", 8), ("모델이 남긴 확인 필요 메모 (issues)", 110)])
    row4 = 2
    for n in names:
        for it in results[n].get("issues", []):
            ws4.cell(row=row4, column=1, value=n)
            ws4.cell(row=row4, column=2, value=it.get("issue", str(it)) if isinstance(it, dict) else str(it)).alignment = WRAP
            row4 += 1

    out = Path(a.out)
    wb.save(out)
    Path(str(out) + ".key.json").write_text(json.dumps(dict(zip(names, tags)), ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"→ {out}  (정답 {len(gold)}행, 모델 {len(names)}개, 정답에 없는 치명 출력 {row - 2}행)")


if __name__ == "__main__":
    main()
