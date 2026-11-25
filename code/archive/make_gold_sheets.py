"""Gold-writing workbooks for 4 writers on the 30 evaluation notices (EXPERIMENT_PLAN.md 5.5). No API calls.
(Changed 2026-11-23 from 3 writers to 4 at the user's request; 3-writer files in logs/gold_3writers_backup/.)

  .venv/bin/python code/archive/make_gold_sheets.py

Reads evaluation/test_candidates.csv (set20 + set30 rows = 30 notices) and corpus/<id>/.
Writes:
  evaluation/gold_assignment.csv            who writes / double-writes / cross-reviews each notice
  evaluation/gold_sheets/gold_<A|B|C|D>.xlsx  one workbook per writer (rules, my notices, gold rows)
  evaluation/gold_sheets/gold_calibration.xlsx  dev-6 workbook for step 1 (calibration, done together)
  evaluation/gold_sources/<article_id>/     original body + attachments renamed R000n_<title>,
                                            plus the converted text for convenience

Assignment: 20% double-written (one notice per information-location type, each of the 6 pairs once:
AB/CD/AC/BD/AD/BC, so everyone double-writes 3), the other 24 split 6/6/6/6 balanced by type,
cross-review A<->C, B<->D (tier-1 rows and deadlines in full, tier 2 skimmed).
No model output is copied anywhere: writers must not see model results before the gold is locked.
"""
import csv
import json
import random
import re
import shutil
from collections import defaultdict

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

import sys as _sys
from pathlib import Path as _P

_sys.path.insert(0, str(_P(__file__).resolve().parents[1] / "extract"))  # pipeline, extract_v2
from pipeline import ROOT

EVAL = ROOT / "evaluation"
CORPUS = ROOT / "corpus"
OUT = EVAL / "gold_sheets"
SRC = EVAL / "gold_sources"
SEED = 20261124
WRITERS = ["A", "B", "C", "D"]
PAIRS = [("A", "B"), ("C", "D"), ("A", "C"), ("B", "D"), ("A", "D"), ("B", "C")]
REVIEWER = {"A": "C", "C": "A", "B": "D", "D": "B"}
TYPES = ["본문 중심", "HWP", "HWPX·DOCX", "텍스트 PDF", "이미지·스캔", "여러 자료 혼합"]

FIELDS = ["eligibility", "exclusions", "preferences", "overlap_policy", "benefit", "application_period",
          "internal_deadline", "application_method", "required_documents", "document_issue_rule",
          "recommendation", "prerequisite", "selection", "scholarship_name", "organization", "target_term",
          "campus", "contact", "other"]
LISTS = {
    "field": FIELDS,
    "group_logic": ["all", "any", "branch", "list"],
    "tier": ["1", "2", "-"],
    "filter_attr": ["학년·학기", "학적", "성적", "소득", "거주", "출신지역", "국적", "캠퍼스", "특수사정", "마감"],
    "availability": ["원문에 있음", "외부 확인 필요", "처리 실패로 원본 직접 확인"],
    "type": TYPES,
    "yesno": ["예", "아니오"],
}
GOLD_COLS = [  # (column, width, help shown in the header comment row)
    ("case_id", 10, "공지 번호"),
    ("gold_id", 8, "사실 ID (예: T04a)"),
    ("group_id", 8, "함께 판단할 묶음 (예: T04)"),
    ("group_logic", 9, "all/any/branch/list"),
    ("scope", 16, "적용 대상 (기본: 전체)"),
    ("field", 18, "대표 필드"),
    ("alt_fields", 14, "허용 대체 필드"),
    ("gold_item", 50, "사실 내용 (한 조건·한 서류)"),
    ("tier", 6, "1/2/-"),
    ("filter_attr", 11, "1단계만"),
    ("rule", 36, "1단계만: 속성 비교 값 (기준)"),
    ("source_id", 8, "R0001 등"),
    ("location", 12, "쪽·항목 번호"),
    ("source_quote", 50, "원문 근거 문장 (그대로 복사)"),
    ("availability", 16, "원문에 있음 등"),
    ("notes", 30, "판단 메모"),
]
VALIDATED = {"group_logic": "group_logic", "field": "field", "alt_fields": "field", "tier": "tier",
             "filter_attr": "filter_attr", "availability": "availability"}
HEAD = PatternFill("solid", fgColor="DDEBF7")
WRAP = Alignment(wrap_text=True, vertical="top")

RULES = [
    "이 파일은 정답 작성용입니다. 모델 실행 결과는 정답을 잠그기 전까지 보지 않습니다.",
    "원문 자료는 evaluation/gold_sources/<공지번호>/ 폴더에 있습니다. 파일 이름 앞의 R0001·R0002가 source_id입니다.",
    "  '변환본_참고.txt'는 자동 변환본이라 빠진 내용이 있을 수 있습니다. 판단은 원본 파일로 합니다.",
    "자세한 기준은 evaluation/GOLD_GUIDE.md를 봅니다. 요약:",
    "1. 한 행 = 한 조건 또는 한 서류. 관계(그리고/또는/대상별 분기/서류 목록)는 group_id·group_logic으로 적습니다.",
    "2. 적용 대상이 일부(예: 신입생만)면 scope에 적습니다. 전체면 비워 둡니다.",
    "3. tier: 1 = 자동 제외·마감에 쓰는 조건(학년·학적·성적·소득·거주·출신지역·국적·캠퍼스·특수사정 필요 여부·마감)",
    "          2 = 사용자에게 보여 줄 정보(금액·중복수혜·서류·발급일·추천서·사전 준비·신청 경로 등)",
    "          - = 비치명(문의처·배점·이름·기관 등)",
    "4. tier 1이면 filter_attr와 rule을 씁니다. 예: 평점 >= 3.0 (4.5 만점, 직전 학기) / 학년 IN {2,3} / 소득구간 <= 8",
    "5. source_quote는 원문 문장을 그대로 복사합니다.",
    "6. 넣지 않는 것: 홍보 문구, 프로그램 소개, 서식의 빈칸·작성 예시, 일반 안내. 단, 자격·접수 유효성에 영향을 주면 넣습니다.",
    "7. '내 공지' 시트에 공지마다 정보 위치 유형 확인, 외부 확인 필요 여부, 작성 시간(분)을 적어 주세요.",
]


def clean_title(t):
    return re.sub(r"\s+", " ", t).strip()


def safe_name(t):
    return re.sub(r'[\\/:*?"<>|\n\r\t]+', "_", t).strip()[:80]


def copy_sources(case):
    dest = SRC / case
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    man = json.loads((CORPUS / case / "manifest.json").read_text(encoding="utf-8"))
    listed = []
    for s in man["sources"]:
        lp = s.get("local_path")
        src = CORPUS / case / lp if lp else None
        if s["kind"] == "body":
            name = f"{s['id']}_본문.txt"
            html = CORPUS / case / "raw" / "notice.html"
            if html.exists():
                shutil.copy(html, dest / f"{s['id']}_본문_원본.html")
        else:
            name = f"{s['id']}_{safe_name(s.get('title') or 'attachment')}"
        if src and src.exists():
            shutil.copy(src, dest / name)
            listed.append(f"{s['id']}: {clean_title(s.get('title') or '본문')}")
        else:
            listed.append(f"{s['id']}: {clean_title(s.get('title') or '')} (내려받기 실패: 원문 링크에서 확인)")
    ft = CORPUS / case / "fulltext.txt"
    if ft.exists():
        shutil.copy(ft, dest / "변환본_참고.txt")
    return man, listed


def add_lists_sheet(wb):
    ws = wb.create_sheet("목록")
    refs = {}
    for col, (key, vals) in enumerate(LISTS.items(), 1):
        letter = ws.cell(row=1, column=col).column_letter
        ws.cell(row=1, column=col, value=key)
        for i, v in enumerate(vals, 2):
            ws.cell(row=i, column=col, value=v)
        refs[key] = f"=목록!${letter}$2:${letter}${len(vals) + 1}"
    ws.sheet_state = "hidden"
    return refs


def gold_sheet(wb, refs, title="정답", prefill=None):
    ws = wb.create_sheet(title)
    for c, (name, width, help_) in enumerate(GOLD_COLS, 1):
        ws.cell(row=1, column=c, value=name).font = Font(bold=True)
        ws.cell(row=1, column=c).fill = HEAD
        ws.cell(row=2, column=c, value=help_).font = Font(italic=True, color="808080")
        ws.column_dimensions[ws.cell(row=1, column=c).column_letter].width = width
    ws.freeze_panes = "A3"
    for c, (name, _, _) in enumerate(GOLD_COLS, 1):
        if name in VALIDATED:
            dv = DataValidation(type="list", formula1=refs[VALIDATED[name]], allow_blank=True)
            letter = ws.cell(row=1, column=c).column_letter
            dv.add(f"{letter}3:{letter}2000")
            ws.add_data_validation(dv)
    for r, row in enumerate(prefill or [], 3):
        for c, (name, _, _) in enumerate(GOLD_COLS, 1):
            ws.cell(row=r, column=c, value=row.get(name, ""))
    return ws


def rules_sheet(wb, extra=()):
    ws = wb.active
    ws.title = "작성 규칙"
    ws.column_dimensions["A"].width = 120
    for i, line in enumerate(list(extra) + RULES, 1):
        ws.cell(row=i, column=1, value=line).alignment = Alignment(wrap_text=True)
    ws.cell(row=1, column=1).font = Font(bold=True)


def notices_sheet(wb, refs, notices, title="내 공지"):
    ws = wb.create_sheet(title)
    cols = [("order", 6), ("article_id", 10), ("역할", 12), ("제목", 50), ("원문 링크", 30), ("자료 (source_id)", 60),
            ("추정 정보 위치 유형", 14), ("확인한 정보 위치 유형", 16), ("외부 확인 필요", 10), ("작성 시간(분)", 10),
            ("메모", 30)]
    for c, (name, w) in enumerate(cols, 1):
        ws.cell(row=1, column=c, value=name).font = Font(bold=True)
        ws.cell(row=1, column=c).fill = HEAD
        ws.column_dimensions[ws.cell(row=1, column=c).column_letter].width = w
    for r, n in enumerate(notices, 2):
        vals = [n["order"], n["article_id"], n["role"], n["title"], n["url"], "\n".join(n["sources"]),
                n["auto_type"], "", "", "", ""]
        for c, v in enumerate(vals, 1):
            ws.cell(row=r, column=c, value=v).alignment = WRAP
    for col, key in (("H", "type"), ("I", "yesno")):
        dv = DataValidation(type="list", formula1=refs[key], allow_blank=True)
        dv.add(f"{col}2:{col}200")
        ws.add_data_validation(dv)
    ws.freeze_panes = "C2"


def main():
    cands = [r for r in csv.DictReader(open(EVAL / "test_candidates.csv", encoding="utf-8-sig"))
             if r["set"] in ("set20", "set30")]
    assert len(cands) == 30, len(cands)
    rng = random.Random(SEED)
    by_type = defaultdict(list)
    for r in cands:
        by_type[r["confirmed_type"] or r["auto_type"]].append(r)
    double = [rng.choice(by_type[t]) for t in TYPES if by_type[t]]
    assign = {}
    for i, r in enumerate(double):
        a, b = PAIRS[i % len(PAIRS)]
        assign[r["article_id"]] = {"writers": [a, b], "role": "독립 작성(2인)", "reviewer": ""}
    rest = [r for t in TYPES for r in sorted(by_type[t], key=lambda x: int(x["order"]))
            if r["article_id"] not in assign]
    for i, r in enumerate(rest):
        w = WRITERS[i % len(WRITERS)]
        assign[r["article_id"]] = {"writers": [w], "role": "분담 작성", "reviewer": REVIEWER[w]}

    OUT.mkdir(parents=True, exist_ok=True)
    notices = {}
    for r in cands:
        man, listed = copy_sources(r["article_id"])
        notices[r["article_id"]] = {**r, "title": clean_title(r["title"]), "sources": listed}

    with open(EVAL / "gold_assignment.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["order", "article_id", "title", "auto_type", "role", "writers", "cross_reviewer"])
        for r in sorted(cands, key=lambda x: int(x["order"])):
            a = assign[r["article_id"]]
            w.writerow([r["order"], r["article_id"], notices[r["article_id"]]["title"], r["auto_type"], a["role"],
                        "+".join(a["writers"]), a["reviewer"]])

    for writer in WRITERS:
        wb = Workbook()
        rules_sheet(wb, [f"작성자 {writer}의 정답 작성 파일"])
        refs = add_lists_sheet(wb)
        mine = [{**notices[c], "role": a["role"]} for c, a in assign.items() if writer in a["writers"]]
        mine.sort(key=lambda n: (n["role"] != "독립 작성(2인)", int(n["order"])))
        notices_sheet(wb, refs, mine)
        gold_sheet(wb, refs)
        review = [{**notices[c], "role": f"검수 (작성자 {a['writers'][0]})"} for c, a in assign.items()
                  if a["reviewer"] == writer]
        notices_sheet(wb, refs, sorted(review, key=lambda n: int(n["order"])), title="교차 검수할 공지")
        wb.move_sheet("목록", offset=10)
        wb.save(OUT / f"gold_{writer}.xlsx")
        n2 = sum(n["role"] == "독립 작성(2인)" for n in mine)
        print(f"작성자 {writer}: 독립 작성 {n2}건 + 분담 작성 {len(mine) - n2}건, 교차 검수 {len(review)}건")

    # calibration workbook on the dev 6 (step 1, written together). Claude's draft is a separate reference sheet.
    wb = Workbook()
    rules_sheet(wb, ["1단계 지침 맞추기: 개발용 6건 중 최소 2건을 네 사람이 함께 v2 형식으로 다시 씁니다.",
                     "'참고_Claude초안' 시트는 Claude가 쓴 초안(필드·내용·치명 여부만)입니다. 틀릴 수 있으니 원문으로 확인합니다.",
                     "개발용 6건 원문: cases/<공지>/ 폴더 (평가 공지와 달리 이미 모델 결과를 본 공지입니다).", ""])
    refs = add_lists_sheet(wb)
    gold_sheet(wb, refs)
    ref = wb.create_sheet("참고_Claude초안")
    rows = list(csv.reader(open(EVAL / "gold_draft_v0.csv", encoding="utf-8-sig")))
    for r, row in enumerate(rows, 1):
        for c, v in enumerate(row, 1):
            ref.cell(row=r, column=c, value=v)
    ref.column_dimensions["D"].width = 70
    wb.move_sheet("목록", offset=10)
    wb.save(OUT / "gold_calibration.xlsx")
    print(f"→ {(EVAL / 'gold_assignment.csv').relative_to(ROOT)}, {OUT.relative_to(ROOT)}/, "
          f"{SRC.relative_to(ROOT)}/ ({len(cands)}건)")


if __name__ == "__main__":
    main()
