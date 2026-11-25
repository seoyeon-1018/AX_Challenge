"""Build a manual-check sheet for facts whose quote could not be verified automatically.

Usage: .venv/bin/python code/eval/make_check_sheet.py A-split
Writes evaluation/manual_check_<tag>.xlsx with three sheets:
  안내      how to judge (one question per row)
  확인표    rows a person must judge
  자동처리  rows removed automatically, kept for transparency:
            - quote/raw found once brackets, symbols and spaces are ignored
            - fragments with no claim ("문구 없음", "필요", ...)
Each row to judge shows the model's fact next to a wide window of the most similar source text
(for PDF page images, the text layer of that same page first), so most rows can be judged
without opening any file. Poster/scan images without a text layer list the image path.

The manual check answers only: "Is what this fact says present in the source with the same
meaning?" Missing context (target group, either/or relations) is NOT judged here; it is graded
later against the gold table (EXPERIMENT_PLAN.md 7.2).
"""
import re
import sys
from collections import OrderedDict

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "extract"))  # pipeline, extract_v2
from extract_v2 import BULLET, CRITICAL_FIELDS, DEV_CASES, QUOTE_SPLIT, load_sources
from pipeline import ROOT, load

VERDICTS = ["맞음", "틀림", "무의미", "모름"]
STATUS_KO = {"quote_not_found": "인용 미확인", "unverifiable": "이미지라 대조 불가"}
NO_CLAIM = re.compile(r"^(문구없음|없음|필요|불필요|에세이|해당없음|미기재|제출서류|기타|참고)$")


def strip_symbols(s):
    return re.sub(r"[^0-9A-Za-z가-힣]", "", s or "")


def found_ignoring_symbols(quote, text):
    """Same idea as the automatic quote check, but brackets, symbols and spaces are ignored."""
    nt, nq = strip_symbols(text), strip_symbols(quote)
    if not nt:
        return False
    if len(nq) >= 4 and nq in nt:
        return True
    segs = [strip_symbols(BULLET.sub("", s.strip())) for s in QUOTE_SPLIT.split(quote or "")]
    segs = [s for s in segs if len(s) >= 2]
    return bool(segs) and all(s in nt for s in segs)


def bigrams(s):
    s = re.sub(r"\s+", "", s)
    return {s[i:i + 2] for i in range(len(s) - 1)}


def best_window(probe, text):
    if not text.strip() or not probe.strip():
        return 0.0, 0, 0
    q = bigrams(probe)
    size = min(max(len(probe) + 20, 40), 300)
    best, best_i = -1.0, 0
    for i in range(0, max(1, len(text) - size + 1), 5):
        score = len(q & bigrams(text[i:i + size])) / (len(q) or 1)
        if score > best:
            best, best_i = score, i
    return best, best_i, best_i + size


def context(probes, texts, pad=150):
    """Most similar window over several candidate texts, widened by `pad` characters each side."""
    best = (0.0, "", 0, 0)
    for text in texts:
        for probe in probes:
            score, a, b = best_window(probe or "", text or "")
            if score > best[0]:
                best = (score, text, a, b)
    score, text, a, b = best
    if not text:
        return "", 0.0
    a2, b2 = max(0, a - pad), min(len(text), b + pad)
    snippet = text[a2:b2].strip()
    snippet = re.sub(r"[ \t]+", " ", snippet)
    snippet = re.sub(r"\n\s*\n+", "\n", snippet)
    return ("…" if a2 > 0 else "") + snippet + ("…" if b2 < len(text) else ""), round(score, 2)


def page_texts(case_dir, src):
    """Text layer per PDF page, so facts read from a page image are compared with that page first."""
    import pymupdf
    raw = (case_dir / src["local_path"]).read_bytes()
    if not raw.startswith(b"%PDF"):
        return {}
    with pymupdf.open(stream=raw, filetype="pdf") as doc:
        return {f"PDF page {i + 1}": p.get_text("text", sort=True) for i, p in enumerate(doc)}


def main(tag):
    todo, auto = [], []
    for case in DEV_CASES:
        base = ROOT / "cases" / case / "outputs_v2" / tag
        if not base.exists():
            continue
        run = sorted(base.iterdir())[-1]
        result = load(run / "result.json")
        case_dir = ROOT / "cases" / case
        manifest = load(case_dir / "manifest.json")
        sources = {s["id"]: s for s in load_sources(case_dir, manifest)}
        pages = {s["id"]: page_texts(case_dir, s) for s in manifest["sources"] if s["status"] == "downloaded"}
        units = {u["unit_id"]: u for u in load(case_dir / "units.json")["units"]}
        all_text = "\n".join(s["text"] for s in sources.values())
        grouped = OrderedDict()
        for f in result["facts"]:
            if f["evidence_status"] not in STATUS_KO:
                continue
            key = (" ".join(f["raw"].split()), " ".join(f["quote"].split()), f["field"])
            if key in grouped:
                grouped[key]["count"] += 1
                continue
            unit = units.get(f["request_id"].split(".")[0], {})
            src = sources.get(f["source_id"], {})
            row = {"priority": 1 if f["field"] in CRITICAL_FIELDS else 2, "case": case, "field": f["field"],
                   "raw": f["raw"], "quote": f["quote"], "status": STATUS_KO[f["evidence_status"]],
                   "source": f"{f['source_id']} {src.get('title', '')}", "location": unit.get("location", ""),
                   "count": 1, "run": f"cases/{case}/outputs_v2/{tag}/{run.name}"}
            if NO_CLAIM.match(strip_symbols(f["raw"])):
                row["auto"] = "무의미 (주장이 없는 조각)"
            elif found_ignoring_symbols(f["quote"], all_text) or found_ignoring_symbols(f["raw"], all_text):
                row["auto"] = "맞음으로 처리 (기호·괄호·띄어쓰기를 무시하면 원문에 있음)"
            else:
                page = pages.get(f["source_id"], {}).get(unit.get("location", "").split(";")[0], "")
                cands = [t for t in (page, src.get("text", ""), all_text) if t]
                row["passage"], row["similarity"] = context([f["quote"], f["raw"]], cands)
                text_less = unit.get("kind") == "image" and not page
                row["image"] = f"cases/{case}/{unit['path']}" if unit.get("kind") == "image" else ""
                row["how"] = "이미지를 열어 확인" if text_less else (
                    "원문 칸으로 판단" if row["similarity"] >= 0.5 else "원문 칸에 없으면 이미지/원본 확인")
            grouped[key] = row
        for row in grouped.values():
            (auto if "auto" in row else todo).append(row)
    order = lambda r: (DEV_CASES.index(r["case"]), r["priority"], r["field"])
    todo.sort(key=order)
    auto.sort(key=order)

    wb = Workbook()
    guide = wb.active
    guide.title = "안내"
    n1 = sum(r["priority"] == 1 for r in todo)
    lines = [
        (f"수동 확인표: 구성 {tag} (Qwen3-VL 4B, 개발용 6건)", True),
        ("", False),
        ("한 행에서 묻는 것은 하나다", True),
        ("'모델이 뽑은 사실'에 적힌 내용이 원문에 같은 뜻으로 있는가?", False),
        ("- 사실에 적히지 않은 맥락(누구에게 적용되는지, 택일 관계 등)이 빠진 것은 보지 않는다. 그건 나중에 정답표 채점에서 본다.", False),
        ("- 필드가 맞는지, 서비스에 쓸모가 있는지도 보지 않는다.", False),
        ("", False),
        ("보는 법", True),
        ("1. '모델이 뽑은 사실'을 읽는다.", False),
        ("2. 바로 옆 '원문 (비슷한 부분과 앞뒤)' 칸에서 같은 내용을 찾는다. 대부분 여기서 끝난다.", False),
        ("3. '확인 방법' 칸이 '이미지를 열어 확인'이면 '이미지 경로'의 PNG를 VS Code에서 연다. 원문 칸에 내용이 없을 때만 이미지나 원본을 연다.", False),
        ("4. '판정'을 고른다. 틀림이면 메모에 무엇이 다른지 짧게 쓴다.", False),
        ("", False),
        ("판정 (4개 중 하나)", True),
        ("맞음: 사실에 적힌 숫자·날짜·이름·조건이 원문에 같은 뜻으로 있다. 글자·괄호·순서 차이, 의미가 같은 OCR 오타는 상관없다.", False),
        ("틀림: 사실에 적힌 것 중 하나라도 원문과 다르거나 원문에 없다 (숫자·날짜 다름, '또는'을 '및'으로, 지어낸 문장, 프롬프트 문장 복사).", False),
        ("무의미: 주장이 담기지 않은 조각이다 (예: '필요', '문구 없음').", False),
        ("모름: 봐도 판단할 수 없다.", False),
        ("", False),
        ("분량", True),
        (f"확인표 {len(todo)}행 (우선순위 1: {n1}행). 사람이 볼 필요가 없는 {len(auto)}행은 '자동처리' 시트에 따로 두었다.", False),
        ("우선순위 1 = 마감·자격·제외·금액·중복수혜·서류·발급일·추천서·사전조건·신청방법 필드. 먼저 본다.", False),
        ("'같은 사실 반복 수'가 2 이상이면 한 번만 판정한다. 같은 문장이 여러 행에 있으면 같은 판정을 준다.", False),
    ]
    for text, bold in lines:
        guide.append([text])
        if bold:
            guide.cell(guide.max_row, 1).font = Font(bold=True)
    guide.column_dimensions["A"].width = 140

    ws = wb.create_sheet("확인표")
    headers = [("check_id", 9), ("우선순위", 8), ("공지", 11), ("모델이 뽑은 사실", 50),
               ("원문 (비슷한 부분과 앞뒤)", 70), ("유사도", 7), ("확인 방법", 18), ("이미지 경로", 34),
               ("판정", 10), ("메모", 30), ("같은 사실 반복 수", 8), ("필드", 16), ("모델이 댄 인용문", 40),
               ("상태", 12), ("출처 자료", 28), ("위치", 26), ("실행 폴더", 36)]
    ws.append([h for h, _ in headers])
    for i, (_, width) in enumerate(headers, 1):
        c = ws.cell(1, i)
        ws.column_dimensions[c.column_letter].width = width
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="DDEBF7")
    for n, r in enumerate(todo, 1):
        ws.append([f"C{n:03d}", r["priority"], r["case"], r["raw"], r["passage"], r["similarity"], r["how"],
                   r["image"], "", "", r["count"], r["field"], r["quote"], r["status"], r["source"], r["location"],
                   r["run"]])
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
        if row[1].value == 1:
            row[1].fill = PatternFill("solid", fgColor="FCE4D6")
        row[8].fill = PatternFill("solid", fgColor="FFF2CC")
    dv = DataValidation(type="list", formula1='"' + ",".join(VERDICTS) + '"', allow_blank=True)
    ws.add_data_validation(dv)
    dv.add(f"I2:I{len(todo) + 1}")
    ws.freeze_panes = "E2"
    ws.auto_filter.ref = f"A1:Q{len(todo) + 1}"

    wa = wb.create_sheet("자동처리")
    wa.append(["공지", "필드", "모델이 뽑은 사실", "모델이 댄 인용문", "자동 판정", "같은 사실 반복 수", "실행 폴더"])
    for i, w in enumerate([11, 16, 60, 50, 40, 8, 36], 1):
        wa.column_dimensions[wa.cell(1, i).column_letter].width = w
        wa.cell(1, i).font = Font(bold=True)
    for r in auto:
        wa.append([r["case"], r["field"], r["raw"], r["quote"], r["auto"], r["count"], r["run"]])
    for row in wa.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")

    out = ROOT / "evaluation" / f"manual_check_{tag}.xlsx"
    wb.save(out)
    hows = {}
    for r in todo:
        hows[r["how"]] = hows.get(r["how"], 0) + 1
    print(f"{out}: to judge {len(todo)} (priority 1: {n1}), auto {len(auto)}; {hows}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "A-split")
