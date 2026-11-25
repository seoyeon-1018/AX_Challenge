"""Which eligibility attributes appear most often in recent scholarship notices? (EXPERIMENT_PLAN.md 1.3 ②, RQ6)

Usage: .venv/bin/python code/eval/feature_stats.py          # all tables + review sheets
       .venv/bin/python code/eval/feature_stats.py score    # tally filled-in review sheets
Reads evaluation/corpus_index.csv and corpus/<id>/fulltext.txt (built by collect_population.py).
Writes:
  evaluation/notice_population_2y.csv   recent notices with category (scholarship application / work-study / other)
  evaluation/feature_frequency.csv      attribute -> share of scholarship-application notices (full text vs body only)
  evaluation/feature_hits.csv           notice x attribute with the matched sentence, for spot checks
  evaluation/input_coverage_curve.csv   core inputs added in frequency order -> share of applications fully decidable
  evaluation/notice_monthly.csv         notices per month by category
  evaluation/feature_spotcheck.xlsx     5 matched sentences per attribute for a one-question human check
  evaluation/category_review.xlsx       notices whose category was not clear from the title

Counting rule: an attribute counts for a notice when a condition-shaped pattern matches anywhere in
its text (body + converted attachments). Patterns favour condition wording ("평점 3.0 이상",
"8구간 이내", "주민등록상 … 거주") over bare words, so "성적증명서" alone does not count as a grade
condition. Text inside images is not read; notices whose attachments are image-only are counted separately.
"""
import csv
import random
import re
import sys
from collections import Counter

from pathlib import Path as _P

sys.path.insert(0, str(_P(__file__).resolve().parents[1] / "extract"))  # pipeline, extract_v2
from pipeline import ROOT

CORPUS = ROOT / "corpus"
EVAL = ROOT / "evaluation"

# ---------------------------------------------------------------- notice category
NOT_APPLICATION = re.compile(
    r"결과|발표|합격|명단|선발자\s*(안내|공고)|최종\s*선발|지급\s*(안내|일정|완료|예정)|입금|설문|만족도|특강|교육\s*안내|행사|"
    r"오리엔테이션|간담회|수여식|반환|환수|이자|대출|상환|등록금\s*(납부|고지)|근무|출근|근로\s*(시간|일지|시작)|계속근로|"
    r"서류\s*(보완|미제출)|정정|일정\s*변경|시스템\s*점검|유의사항\s*안내$")
APPLICATION = re.compile(r"신청|선발|모집|추천|공모|지원\s*(안내|공고|사업)|접수")
WORK_STUDY = re.compile(r"근로")
SCHOLARSHIP_WORD = re.compile(r"장학|학자금|등록금\s*지원|생활비\s*지원")


# Application procedure wording in the text; lets "○○ 장학사업 안내" titles (no 신청/모집 word) count.
APPLY_CUE = re.compile(r"신청\s*(?:기간|방법|자격|대상|서류|기한)|접수\s*(?:기간|방법|기한)|제출\s*서류|"
                       r"모집\s*(?:인원|기간|대상)|선발\s*(?:인원|대상|기준|인원)|지원\s*자격")
CLEARLY_NOT = re.compile(r"결과|명단|선발자|합격|발표")


def category(title, text):
    """(category, reason, ambiguous). ambiguous rows go to the team review list."""
    if WORK_STUDY.search(title):
        ok = APPLICATION.search(title) and not NOT_APPLICATION.search(title)
        return ("근로장학", "제목: 근로 + 신청 단어", False) if ok else ("기타", "근로장학 운영 공지", False)
    t_sch, t_app, t_not = SCHOLARSHIP_WORD.search(title), APPLICATION.search(title), NOT_APPLICATION.search(title)
    cue = APPLY_CUE.search(text[:8000])
    if t_not:
        if t_sch and cue and not CLEARLY_NOT.search(title):
            return "기타", f"제목 제외 단어 '{t_not.group(0)}'이 있으나 본문에 신청 절차 문구 '{cue.group(0)}'", True
        return "기타", f"제목 제외 단어 '{t_not.group(0)}'", False
    if t_app:
        if t_sch:
            return "장학금 신청형", "제목: 신청 단어 + 장학 단어", False
        b_sch = SCHOLARSHIP_WORD.search(text[:3000])
        if b_sch:
            return "장학금 신청형", f"제목에 장학 단어 없음, 본문 '{b_sch.group(0)}'로 판정", True
        return "기타", "제목에 신청 단어는 있으나 장학 단어가 본문에도 없음", True
    if t_sch and cue:
        return "장학금 신청형", f"제목에 신청 단어 없음, 본문 신청 절차 문구 '{cue.group(0)}'로 판정", True
    return "기타", "제목에 신청 단어 없음", False


# ---------------------------------------------------------------- attribute dictionary
# (attribute, group, pattern). group: 핵심입력 후보 / 특수사정 / 절차·기타
N = r"\d+(?:\.\d+)?"
ATTRS = [
    ("학년·학기", "핵심입력 후보",
     rf"[1-6]\s*(?:~|-|∼|,)\s*[1-6]\s*학년|[1-6]\s*학년\s*(?:이상|재학|학생)|신입생|\d+\s*개?\s*학기\s*(?:이상|이내|이수|미만)|이수\s*학기|초과\s*학기|정규\s*학기\s*\d|최종\s*학년|졸업\s*학년"),
    ("학적 상태(재학·휴학·졸업)", "핵심입력 후보",
     r"재학\s*중인|재학생(?:에\s*한함|만|으로)?|휴학생|휴학\s*중|등록\s*휴학|졸업\s*(?:예정자|유예)|복학생|편입생|재입학"),
    ("성적(평점)", "핵심입력 후보",
     rf"(?:평점|평균\s*평점|학점\s*평균|평균\s*학점|성적|백분율|평점평균)[^\n]{{0,25}}{N}[^\n]{{0,15}}(?:이상|이하|초과|미만)|[A-D][+0]?\s*학점\s*이상|{N}\s*/\s*4\.[35]\s*(?:이상)?"),
    ("이수 학점", "핵심입력 후보", rf"{N}\s*학점\s*이상\s*(?:이수|취득|등록)|이수\s*학점\s*{N}"),
    ("소득분위·지원구간", "핵심입력 후보",
     rf"소득\s*(?:분위|구간)|학자금\s*지원\s*구간|{N}\s*구간\s*(?:이내|이하)|{N}\s*분위\s*(?:이내|이하)|중위\s*소득|건강보험료\s*(?:기준|납부액)"),
    ("거주지(주민등록)", "핵심입력 후보",
     r"주민등록(?!\s*번호)(?:상|\s*기준|\s*등본상)?[^\n]{0,30}(?:거주|주소|두고)|[가-힣]{2,}(?:시|군|구|도)\s*(?:에\s*)?(?:거주(?:하는|하고|중인|자)|주소를\s*둔)|관내\s*(?:거주|주소)|거주\s*(?:기간|하고\s*있는|중인)|계속\s*거주"),
    ("출신 고교·지역", "핵심입력 후보",
     r"고등학교(?:를)?\s*졸업(?:한|자)|출신\s*(?:고교|고등학교|학교|학생)|관내\s*(?:고등)?학교|[가-힣]+(?:시|군|도)\s*소재\s*고등학교"),
    ("국적·외국인", "핵심입력 후보", r"외국인\s*(?:유학생|학생|전형)|순수\s*외국인|대한민국\s*국적|국적\s*(?:을\s*)?(?:보유|소지|취득)|외국\s*국적|대한민국\s*국민|북한\s*이탈|새터민"),
    ("전공·계열", "핵심입력 후보",
     r"이공계|인문\s*사회\s*계|예체능\s*계|자연\s*계열|(?:전공|학과|계열)\s*(?:제한(?!\s*(?:없|무))|소속\s*학생\s*대상|재학생\s*대상|해당자)|[가-힣]+(?:학과|전공)\s*(?:재학생|학생)\s*(?:대상|에\s*한함)"),
    ("캠퍼스", "핵심입력 후보", r"(?:글로벌|메디컬)\s*캠퍼스\s*(?:재학생|소속\s*학생|학생)\s*(?:대상|만|에\s*한함|을\s*대상)"),  # plus title tag, see main()
    ("나이", "핵심입력 후보", r"만\s*\d{2}\s*세(?![^\n]{0,12}(?:아동|법정\s*대리인))|\d{4}\s*[.년]\s*\d{1,2}\s*[.월]\s*\d{1,2}\s*일?\s*이후\s*출생|연령\s*(?:제한|기준)"),
    ("성별", "핵심입력 후보", r"여학생\s*(?:대상|에\s*한함|만)|여성\s*(?:과학|공학)\s*인재|남학생\s*(?:대상|만)|여성\s*(?:인재|지도자|리더)|여성\s*장학\s*재단|의\s*딸로서"),
    ("기초수급·차상위", "특수사정", r"기초\s*생활\s*수급|기초\s*수급|차상위|생계\s*급여|의료\s*급여"),
    ("장애", "특수사정", r"장애\s*(?:인|학생|등록)|장애인\s*증명"),
    ("다문화", "특수사정", r"다문화"),
    ("국가유공자·보훈", "특수사정", r"국가\s*유공자|보훈|독립\s*유공자|5\s*[.·]\s*18|참전"),
    ("한부모·가족 형태", "특수사정", r"한\s*부모|조손|다자녀|소년\s*소녀\s*가장|가정\s*위탁|아동\s*(?:복지\s*)?시설|보호\s*종료|자립\s*준비\s*청년"),
    ("재난·가계 급변", "특수사정", r"재난|재해|화재\s*피해|가계\s*(?:곤란|급변)|실직|폐업|긴급\s*(?:지원|가사)|중대한\s*질병"),
    ("부모 직업", "특수사정", r"농어업|농업인|어업인|(?:군인|경찰|소방|공무원|교직원)\s*(?:의\s*)?자녀|직원\s*자녀"),
    ("봉사활동", "절차·기타", r"봉사\s*(?:시간|활동|실적)\s*[^\n]{0,15}\d+\s*시간|봉사\s*\d+\s*시간|1365|VMS"),
    ("어학 성적", "절차·기타", r"TOPIK|토픽|TOEIC|토익|TOEFL|토플|OPIc|어학\s*성적|공인\s*어학"),
    ("기수혜·수혜 이력", "절차·기타", r"기수혜|수혜\s*이력|\d\s*회\s*이상\s*수혜|수혜자\s*(?:는\s*)?제외|동일\s*장학금"),
    ("중복수혜 제한", "절차·기타", r"중복\s*(?:수혜|지원|지급)|이중\s*수혜|(?<!기)타\s*장학금|초과\s*(?:금액|지급분)\s*반납|차액\s*지급"),
    ("추천 필요", "절차·기타", r"추천서|(?:학과장|지도\s*교수|총장|학교장|기관장)\s*(?:의\s*)?추천|추천\s*(?:인원|대상자|명단)|학교\s*추천"),
    ("학과·단과대 경유(내부 마감)", "절차·기타", r"학과\s*(?:사무실|행정실)?\s*(?:로|에)\s*제출|단과\s*대학\s*경유|학과\s*(?:를\s*)?(?:통해|경유)|학과\s*마감"),
    ("서류 발급일 조건", "절차·기타", r"이후\s*발급|발급일\s*(?:기준|로부터)|최근\s*\d+\s*개월\s*이내\s*발급"),
]
COMPILED = [(name, group, re.compile(pat)) for name, group, pat in ATTRS]




def snippet(text, m, pad=40, mark=False):
    a, b = max(0, m.start() - pad), min(len(text), m.end() + pad)
    if mark:
        return " ".join((text[a:m.start()] + "【" + m.group(0) + "】" + text[m.end():b]).split())
    return " ".join(text[a:b].split())


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


# ---------------------------------------------------------------- spreadsheets for people
SPOT_VERDICTS = ["예", "우대만", "아니오", "모름"]
CAT_VERDICTS = ["신청형", "아님", "모름"]


def has_verdicts(path, col):
    """True when a sheet already holds human verdicts; never overwrite those."""
    if not path.exists():
        return False
    from openpyxl import load_workbook
    ws = load_workbook(path, read_only=True).worksheets[1]
    return any(row[col - 1] not in (None, "") for row in ws.iter_rows(min_row=2, values_only=True))


def sheet(wb, title, headers, rows, verdict_col, verdicts):
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation
    ws = wb.create_sheet(title)
    ws.append([h for h, _ in headers])
    for i, (_, width) in enumerate(headers, 1):
        c = ws.cell(1, i)
        ws.column_dimensions[c.column_letter].width = width
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="DDEBF7")
    for r in rows:
        ws.append(r)
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
        row[verdict_col - 1].fill = PatternFill("solid", fgColor="FFF2CC")
    dv = DataValidation(type="list", formula1='"' + ",".join(verdicts) + '"', allow_blank=True)
    ws.add_data_validation(dv)
    letter = ws.cell(1, verdict_col).column_letter
    dv.add(f"{letter}2:{letter}{len(rows) + 1}")
    ws.freeze_panes = "B2"
    ws.auto_filter.ref = f"A1:{ws.cell(1, len(headers)).column_letter}{len(rows) + 1}"
    return ws


def guide_sheet(wb, lines):
    from openpyxl.styles import Font
    g = wb.active
    g.title = "안내"
    for text, bold in lines:
        g.append([text])
        if bold:
            g.cell(g.max_row, 1).font = Font(bold=True)
    g.column_dimensions["A"].width = 130


CORE_SPOT = {"학적 상태(재학·휴학·졸업)", "학년·학기", "성적(평점)", "소득분위·지원구간", "국적·외국인", "거주지(주민등록)"}


def spotcheck_sheet(hits, per_core=12, per_other=3, seed=42):
    """Matched sentences per attribute (scholarship applications, one per notice): 12 for the six
    candidate required inputs, whose rates drive the input decision, 3 for the rest."""
    from openpyxl import Workbook
    out = EVAL / "feature_spotcheck.xlsx"
    if has_verdicts(out, 5):
        print(f"{out.name}: verdicts already filled in, not overwritten")
        return
    rng = random.Random(seed)
    rows = []
    for name, group, _ in COMPILED:
        pool = sorted((h for h in hits if h["attribute"] == name and h["category"] == "장학금 신청형"),
                      key=lambda h: h["article_id"])
        by_notice = {}
        for h in pool:
            by_notice.setdefault(h["article_id"], h)
        n = per_core if name in CORE_SPOT else per_other
        picked = rng.sample(list(by_notice.values()), min(n, len(by_notice)))
        for h in picked:
            rows.append([f"S{len(rows) + 1:03d}", name, f"이 문장이 '{name}' 조건·규칙을 정하고 있는가?",
                         h["context_long"], "", "", h["title"], h["article_id"], group,
                         "본문" if h["in_body"] else "첨부", h["url"]])
    wb = Workbook()
    guide_sheet(wb, [
        ("조건 감지 정확도 점검표", True),
        ("질문은 하나다: 이 문장이 그 조건·규칙을 정하고 있는가? 【 】 안이 자동으로 찾은 부분이다.", False),
        ("", False),
        ("판정 (4개 중 하나, 노란 칸)", True),
        ("예: 못 갖추거나 안 지키면 신청할 수 없거나 불이익이 있다고 읽힌다. (예: '평점 3.0 이상인 자', '타 장학금과 중복 수혜 불가', '공고일 이후 발급분만 인정')", False),
        ("우대만: 조건이 맞으면 가산점·우선 선발이지만, 못 갖춰도 신청은 된다. (예: '기초수급자 가산점 부여')", False),
        ("아니오: 조건이 아니다. 서식의 빈칸·체크박스, 개인정보 동의 문구, 혜택 설명, 다른 장학금 이야기 등.", False),
        ("모름: 문장만 보고는 판단할 수 없다. 원문을 열지 말고 모름으로 둔다.", False),
        ("", False),
        ("분량", True),
        (f"{len(rows)}행. 필수 입력 후보 6개 조건(학적·학년·성적·소득·국적·거주지)은 {per_core}개씩, 나머지 {len(COMPILED) - 6}개 조건은 {per_other}개씩. "
         f"한 공지에서 하나씩, 무작위 표본(seed {seed}).", False),
        ("앞의 6개 조건이 입력 항목 결정에 쓰이므로 먼저 본다. 나머지는 조건이 맞게 잡혔는지만 대략 본다.", False),
        ("결과는 '.venv/bin/python code/eval/feature_stats.py score'로 집계한다. 조건별로 '예' 비율이 빈도표 숫자를 얼마나 믿을지 알려 준다.", False),
    ])
    sheet(wb, "점검표", [("번호", 7), ("조건", 16), ("질문", 30), ("문장 (【 】 = 찾은 부분)", 80), ("판정", 9),
                         ("메모", 24), ("공지 제목", 40), ("공지ID", 9), ("조건 묶음", 11), ("위치", 6), ("링크", 30)],
          rows, 5, SPOT_VERDICTS)
    wb.save(out)
    print(f"{out.name}: {len(rows)} rows")


def category_review_sheet(pop, bodies):
    from openpyxl import Workbook
    out = EVAL / "category_review.xlsx"
    if has_verdicts(out, 6):
        print(f"{out.name}: verdicts already filled in, not overwritten")
        return
    amb = [p for p in pop if p["category_ambiguous"]]
    rows = [[f"K{n:03d}", p["date"], p["title"], p["category"], p["category_reason"], "", "",
             bodies[p["article_id"]], p["article_id"], p["url"]] for n, p in enumerate(amb, 1)]
    wb = Workbook()
    guide_sheet(wb, [
        ("애매한 공지 분류 확인표", True),
        ("질문은 하나다: 학생이 이 공지를 보고 장학금·지원금을 신청할 수 있는가? (대출은 아님)", False),
        ("대부분 제목만 보고 판단할 수 있다. 본문 앞부분은 참고용이다.", False),
        ("", False),
        ("판정 (노란 칸)", True),
        ("신청형: 신청·지원할 수 있는 장학금·지원금 공지다. 활동형(멘토·봉사 후 장학금)도 신청형이다.", False),
        ("아님: 결과 발표, 지급·운영 안내, 대출, 장학금이 아닌 행사·공모전 등이다.", False),
        ("모름: 판단할 수 없다.", False),
        ("", False),
        (f"분량: {len(rows)}행. 자동 분류가 제목만으로 확실하지 않았던 공지만 모았다.", False),
    ])
    sheet(wb, "확인표", [("번호", 7), ("날짜", 11), ("공지 제목", 55), ("자동 분류", 12), ("애매한 이유", 40),
                         ("판정", 9), ("메모", 20), ("본문 앞부분", 60), ("공지ID", 9), ("링크", 30)],
          rows, 6, CAT_VERDICTS)
    wb.save(out)
    print(f"{out.name}: {len(rows)} rows")


# ---------------------------------------------------------------- derived tables
def coverage_curve(target, freq_rows, body_hits):
    """Add core-input candidates one at a time; share of applications whose detected core
    conditions are all among the inputs (= decidable without a '확인 필요' core condition).
    Two orders: by frequency, and greedy (each step adds the input that raises the full-text share most,
    ties by frequency). Greedy answers "how many inputs are enough". Full text over-counts conditions
    (forms, consent text in attachments); body only under-counts. Both shares are given."""
    freq_order = [r["attribute"] for r in freq_rows if r["group"] == "핵심입력 후보"]
    full = {p["article_id"]: {a for a in freq_order if p[a]} for p in target}
    body = {p["article_id"]: {a for a in freq_order if body_hits[(p["article_id"], a)]} for p in target}
    count = lambda present, chosen: sum(1 for s in present.values() if s <= chosen)
    share = lambda present, chosen: round(100 * count(present, chosen) / len(target), 1)
    greedy, chosen = [], set()
    while len(greedy) < len(freq_order):
        best = max((a for a in freq_order if a not in chosen),
                   key=lambda a: (count(full, chosen | {a}), -freq_order.index(a)))
        greedy.append(best)
        chosen.add(best)
    rows = []
    for label, order in [("빈도순", freq_order), ("한계이득순", greedy)]:
        chosen = set()
        for k, attr in enumerate([None] + order):
            if attr:
                chosen.add(attr)
            rows.append({"order": label, "inputs": k, "added_attribute": attr or "(입력 없음)",
                         "attribute_share": next((r["share_full_text"] for r in freq_rows if r["attribute"] == attr), ""),
                         "covered_share_full_text": share(full, chosen), "covered_share_body_only": share(body, chosen)})
    return rows, Counter(len(s) for s in full.values()), Counter(len(s) for s in body.values())


def monthly(pop):
    cats = ["장학금 신청형", "근로장학", "기타"]
    months = sorted({p["date"][:7] for p in pop})
    rows = []
    for m in months:
        c = Counter(p["category"] for p in pop if p["date"][:7] == m)
        rows.append({"month": m, "all": sum(c.values()), **{k: c[k] for k in cats}})
    return rows


# ---------------------------------------------------------------- main
def main():
    index = list(csv.DictReader((EVAL / "corpus_index.csv").open(encoding="utf-8-sig")))
    pop, hits, bodies = [], [], {}
    for r in index:
        case = CORPUS / r["article_id"]
        full = (case / "fulltext.txt").read_text(encoding="utf-8") if (case / "fulltext.txt").exists() else ""
        body = (case / "raw" / "body.txt").read_text(encoding="utf-8") if (case / "raw" / "body.txt").exists() else ""
        bodies[r["article_id"]] = " ".join(body.split())[:300]
        cat, reason, ambiguous = category(r["title"], full)
        title_campus = re.search(r"\[(글로벌|메디컬|공통)\]", r["title"])
        image_only = (int(r.get("text_chars") or 0) - int(r.get("body_chars") or 0) < 50
                      and int(r.get("images") or 0) + int(r.get("image_only_sources") or 0) > 0)
        rec = {**{k: r[k] for k in ("article_id", "date", "title", "url")}, "category": cat,
               "category_reason": reason, "category_ambiguous": int(ambiguous),
               "campus_tag": title_campus.group(1) if title_campus else "",
               "text_chars": r.get("text_chars", ""), "attachments_text_chars": int(r.get("text_chars") or 0) - int(r.get("body_chars") or 0),
               "info_maybe_image_only": image_only, "fetch_error": r.get("fetch_error", ""),
               "attachment_titles": r.get("attachment_titles", "")}
        for name, group, rx in COMPILED:
            m_full, m_body = rx.search(full), rx.search(body)
            if name == "캠퍼스" and not m_full and title_campus and title_campus.group(1) != "공통":
                m_full = m_body = re.search(re.escape(title_campus.group(0)), r["title"])
                full_for_snip = r["title"]
            else:
                full_for_snip = full
            rec[name] = int(bool(m_full))
            if m_full:
                hits.append({"article_id": r["article_id"], "category": cat, "title": r["title"], "attribute": name,
                             "group": group, "in_body": int(bool(m_body)), "match": m_full.group(0),
                             "context": snippet(full_for_snip, m_full),
                             "context_long": snippet(full_for_snip, m_full, pad=90, mark=True), "url": r["url"]})
        pop.append(rec)

    write_csv(EVAL / "notice_population_2y.csv", pop)
    write_csv(EVAL / "feature_hits.csv", hits)

    target = [p for p in pop if p["category"] == "장학금 신청형"]
    body_hits = Counter((h["article_id"], h["attribute"]) for h in hits if h["in_body"])
    rows = []
    for name, group, _ in COMPILED:
        n_full = sum(p[name] for p in target)
        n_body = sum(1 for p in target if body_hits[(p["article_id"], name)])
        rows.append({"attribute": name, "group": group, "notices": n_full,
                     "share_full_text": round(100 * n_full / len(target), 1),
                     "share_body_only": round(100 * n_body / len(target), 1)})
    rows.sort(key=lambda x: -x["notices"])
    write_csv(EVAL / "feature_frequency.csv", rows)

    curve, n_core, n_core_body = coverage_curve(target, rows, body_hits)
    write_csv(EVAL / "input_coverage_curve.csv", curve)
    months = monthly(pop)
    write_csv(EVAL / "notice_monthly.csv", months)
    spotcheck_sheet(hits)
    category_review_sheet(pop, bodies)

    special = [n for n, g, _ in COMPILED if g == "특수사정"]
    cats = Counter(p["category"] for p in pop)
    print("categories:", dict(cats), "| ambiguous:", sum(p["category_ambiguous"] for p in pop))
    print(f"scholarship applications: {len(target)}; info maybe image-only: {sum(p['info_maybe_image_only'] for p in target)}; "
          f"fetch/text errors: {sum(1 for p in target if p['fetch_error'])}; "
          f"any special-circumstance mention: {sum(1 for p in target if any(p[s] for s in special))}")
    print(f"campus tags: {Counter(p['campus_tag'] or '(없음)' for p in target)}")
    for r in rows:
        print(f"{r['share_full_text']:5.1f}%  (본문만 {r['share_body_only']:5.1f}%)  {r['attribute']}  [{r['group']}]")
    print("core conditions per notice (full / body):", dict(sorted(n_core.items())), dict(sorted(n_core_body.items())))
    for c in curve:
        print(f"{c['order']} inputs {c['inputs']:2d} +{c['added_attribute']:<16} covered {c['covered_share_full_text']:5.1f}% "
              f"(본문만 {c['covered_share_body_only']:5.1f}%)")
    print("monthly:", " ".join(f"{m['month']}:{m['장학금 신청형']}/{m['all']}" for m in months))


def score():
    """Tally filled-in spot-check and category-review sheets."""
    from openpyxl import load_workbook
    path = EVAL / "feature_spotcheck.xlsx"
    if path.exists():
        ws = load_workbook(path, read_only=True)["점검표"]
        tally = {}
        for row in ws.iter_rows(min_row=2, values_only=True):
            tally.setdefault(row[1], Counter())[row[4] or "(빈칸)"] += 1
        freq = {r["attribute"]: r for r in csv.DictReader((EVAL / "feature_frequency.csv").open(encoding="utf-8-sig"))}
        out = []
        for attr, c in tally.items():
            judged = sum(c[v] for v in SPOT_VERDICTS[:3])
            out.append({"attribute": attr, "sampled": sum(c.values()), **{v: c[v] for v in SPOT_VERDICTS}, "blank": c["(빈칸)"],
                        "requirement_rate": round(100 * c["예"] / judged, 1) if judged else "",
                        "requirement_or_preference_rate": round(100 * (c["예"] + c["우대만"]) / judged, 1) if judged else "",
                        "share_full_text": freq.get(attr, {}).get("share_full_text", "")})
        write_csv(EVAL / "feature_spotcheck_result.csv", out)
        for r in out:
            print(f"{r['attribute']:<20} 예 {r['예']} 우대만 {r['우대만']} 아니오 {r['아니오']} 모름 {r['모름']} 빈칸 {r['blank']}")
    path = EVAL / "category_review.xlsx"
    if path.exists():
        ws = load_workbook(path, read_only=True)["확인표"]
        c = Counter((row[3], row[5] or "(빈칸)") for row in ws.iter_rows(min_row=2, values_only=True))
        print("category review (auto, human):", dict(c))


if __name__ == "__main__":
    score() if sys.argv[1:] == ["score"] else main()
