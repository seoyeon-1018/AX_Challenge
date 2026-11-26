"""역산 할 일: 공고의 마감일에서 거꾸로 계산해 "언제까지 무엇을 할지"를 날짜가 붙은 할 일 목록으로 만든다.

원문 날짜(kind="원문")와 ScholarFit 권장 날짜(kind="권장")를 구분한다.
- 원문: 마감, "○○ 이후 발급분" 발급 시작일, "최소 6주 걸림" 같은 소요 기간, 합격 후 할 일, 추천서 마감
- 권장: 공고에 없는 준비 기간. LEAD 기본값(마감 며칠 전)으로 계산하고, 화면에 "권장"으로 표시한다.
할 일은 공고 문장마다 만들지 않고 종류별로 묶는다. 묶인 문장은 evidence(원문 근거)로 붙인다.
"""
import re
from datetime import date, datetime, timedelta

# 권장 준비 기간: 마감 며칠 전까지 끝낼지 (원문에 없는 ScholarFit 기본값, 한 곳에서만 바꾼다)
LEAD = {
    "rec": (14, "추천서 받기 (추천인에게 요청)"),
    "write": (10, "자기소개서·계획서 쓰기"),
    "seal": (7, "학교 직인·날인 받기"),
    "issue": (3, "제출 서류 준비·발급 끝내기"),
    "check": (1, "제출 전 점검 (서명·파일 형식·빠진 서류)"),
}
ORDER = ["rec", "write", "seal", "issue", "check"]

NEG = re.compile(r"불요|필요\s*없|생략|갈음|제외\s*후")
AFTER = re.compile(r"합격자에\s*한(?:하여|해|함)|합격\s*후|합격을\s*통보|선정\s*후|최종\s*합격자")
REC = re.compile(r"추천서|추천권자|추천자|추천인|학교장\s*추천")
WRITE = re.compile(r"자기\s*소개|자소서|계획서|에세이|essay", re.I)
# 학교 쪽 사람의 직인·날인만 (회사·기관 직인은 그곳에서 떼는 서류라 '서류 발급'으로 둔다)
SEAL = re.compile(r"(?:학과장|학부장|학장|총장|학교장|단과대학장|학생처장|지도교수|교수|학교)[^.]{0,20}(?:직인|날인|서명|인장)"
                  r"|(?:직인|날인)[^.]{0,10}(?:학과장|학장|총장|학교장)")
OPTIONAL = re.compile(r"\(선택\)|해당자|추가서류|해당하는\s*경우")

# 날짜: 연도 있는 것 → 연도 없는 것 → 연·월만 있는 것 순서로 찾는다
DATE_Y = re.compile(r"(?:(20\d\d)|'(\d\d))\s*(?:년도?|[./-]|\s)\s*(\d{1,2})\s*(?:월|[./-])\s*(\d{1,2})\s*일?\.?")
DATE_MD = re.compile(r"(?<![\d.])(\d{1,2})\s*(?:월|[./])\s*(\d{1,2})\s*일?\.?(?!\d)")
DATE_YM = re.compile(r"(20\d\d)\s*년도?\s*(\d{1,2})\s*월(?!\s*\d)")
TIME = re.compile(r"^[\s.()월화수목금토일]*(\d{1,2})\s*(?::(\d\d)|시)")
AFTER_WORD = re.compile(r"^[\s.()월화수목금토일]*이후")
DURATION = re.compile(r"(\d+)\s*(주|일|개월)\s*\)?\s*(?:이상\s*)?(?:이|가)?\s*(?:걸|소요)")


def find_dates(text, year):
    """문장 안의 날짜들 → [(datetime, 날짜 뒤 문자열)] (앞에서부터). 연도가 없으면 공고 연도를 쓴다."""
    out, taken = [], []

    def free(a, b):
        return all(b <= x or a >= y for x, y in taken)

    for m in DATE_Y.finditer(text):
        y = int(m.group(1)) if m.group(1) else 2000 + int(m.group(2))
        try:
            out.append((m.start(), datetime(y, int(m.group(3)), int(m.group(4))), text[m.end():]))
            taken.append(m.span())
        except ValueError:
            pass
    for m in DATE_YM.finditer(text):
        if free(*m.span()):
            try:
                out.append((m.start(), datetime(int(m.group(1)), int(m.group(2)), 1), text[m.end():]))
                taken.append(m.span())
            except ValueError:
                pass
    if year:
        for m in DATE_MD.finditer(text):
            if free(*m.span()):
                try:
                    out.append((m.start(), datetime(year, int(m.group(1)), int(m.group(2))), text[m.end():]))
                except ValueError:
                    pass
    out.sort(key=lambda x: x[0])
    dates = []
    for _, d, rest in out:
        t = TIME.match(rest)
        if t and int(t.group(1)) < 24:
            d = d.replace(hour=int(t.group(1)), minute=int(t.group(2) or 0))
        dates.append((d, rest))
    return dates


def issue_from(text, year):
    """'공고일(2026. 10. 26.) 이후 발급' → 그 날짜. '이전 발급된 서류도 유효'처럼 이후가 아니면 None."""
    hits = [d for d, rest in find_dates(text, year) if AFTER_WORD.match(rest)]
    return max(hits) if hits else None


def clean(s):
    return re.sub(r"\s+", " ", s or "").strip()


def plan(result, deadline, today, year=None):
    """result: 추출 결과(facts), deadline: 엔진 마감 "YYYY-MM-DD HH:MM" 또는 "", today: date.
    → dict(items=[...], after=[...], has_deadline=bool, lead=LEAD 설명)
    item = dict(date="YYYY-MM-DD"|"", time="HH:MM"|"", edge="까지"|"부터"|"", label, kind="원문"|"권장",
                late=bool, optional=bool, evidence=[문장])"""
    due = datetime.strptime(deadline, "%Y-%m-%d %H:%M") if deadline else None
    year = year or (due.year if due else None)
    facts = [(f["field"], clean(f.get("raw"))) for f in result.get("facts", []) if clean(f.get("raw"))]
    tasks = {k: [] for k in ORDER}
    items, after = [], []

    def add(d, edge, label, kind, evidence, optional=False, is_after=False):
        it = dict(date=d.strftime("%Y-%m-%d") if d else "", time=d.strftime("%H:%M") if d and (d.hour or d.minute) else "",
                  edge=edge, label=label, kind=kind, optional=optional, evidence=evidence,
                  late=bool(d) and edge == "까지" and d.date() < today)
        (after if is_after else items).append(it)

    issue_starts = []
    for field, raw in facts:
        if field == "document_issue_rule":
            tasks["issue"].append(raw)
            d = issue_from(raw, year)
            if d:
                issue_starts.append(d)
                add(d, "부터", "이날 이후 발급한 서류만 인정 (그 전에 뗀 서류는 다시 발급)", "원문", [raw])
        elif field in ("recommendation", "required_documents"):
            if NEG.search(raw):
                continue
            if AFTER.search(raw):
                add(None, "", raw, "원문", [raw], is_after=True)
                continue
            # 한 문장이 여러 할 일에 걸릴 수 있다 ("자기소개서 및 장학생 추천서 각 1부" → 추천서 + 자기소개서)
            kinds = [k for k, rx in (("rec", REC), ("write", WRITE)) if rx.search(raw)]
            if not kinds and SEAL.search(raw):
                kinds = ["seal"]
            if not kinds and field == "required_documents":
                kinds = ["issue"]
            for k in kinds:
                tasks[k].append(raw)
            dates = find_dates(raw, year)
            if field == "recommendation" and dates and re.search(r"마감|까지", raw):
                add(dates[-1][0], "까지", raw, "원문", [raw])
        elif field in ("application_method", "other") and AFTER.search(raw):
            dates = find_dates(raw, year)
            add(dates[-1][0] if dates else None, "까지" if dates else "", raw, "원문", [raw], is_after=True)
        elif field == "prerequisite":
            m = DURATION.search(raw)
            if m and due:
                n, unit = int(m.group(1)), m.group(2)
                start = due - (timedelta(weeks=n) if unit == "주" else timedelta(days=n) if unit == "일"
                               else timedelta(days=30 * n))
                start = datetime.combine(start.date(), datetime.min.time())    # 소요 기간 계산이라 시각은 빼고 날짜만
                add(start, "까지", f"시작하기: {raw}", "원문", [raw])
            else:
                add(None, "", raw, "원문", [raw])

    for k in ORDER[:-1]:
        lines = list(dict.fromkeys(tasks[k]))
        if not lines or (k == "issue" and not any(f == "required_documents" for f, _ in facts)):
            continue
        lead, label = LEAD[k]
        d = None
        if due:
            d = datetime.combine((due - timedelta(days=lead)).date(), datetime.min.time())
            if k == "issue" and issue_starts and max(issue_starts) > d:
                d = max(issue_starts)                 # 발급 시작일보다 앞서 끝낼 수는 없다
        n_docs = sum(1 for f, r in facts if f == "required_documents" and r in lines)
        add(d, "까지" if d else "", label + (f" · 서류 {n_docs}개" if k == "issue" and n_docs else ""), "권장", lines,
            optional=all(OPTIONAL.search(x) for x in lines))
    if any(it["kind"] == "권장" for it in items):
        lead, label = LEAD["check"]
        add(datetime.combine((due - timedelta(days=lead)).date(), datetime.min.time()) if due else None,
            "까지" if due else "", label, "권장", [])
    if due:
        method = [r for f, r in facts if f == "application_method" and re.search(r"제출|접수|신청", r)][:3]
        add(due, "까지", "신청 마감", "원문", method)

    merged = {}                                   # 같은 날짜·같은 할 일(예: 발급 시작일 문장 2개)은 하나로, 근거만 모은다
    for it in items:
        key = (it["date"], it["time"], it["edge"], it["label"])
        if key in merged:
            merged[key]["evidence"] += [e for e in it["evidence"] if e not in merged[key]["evidence"]]
        else:
            merged[key] = it
    items = sorted(merged.values(), key=lambda it: (it["date"] or "9999", it["time"] or "99", it["edge"] != "부터"))
    return dict(items=items, after=after, has_deadline=bool(due),
                lead=[dict(days=v[0], label=v[1]) for k, v in LEAD.items()])
