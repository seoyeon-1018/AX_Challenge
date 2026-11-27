"""ScholarFit web draft: static pages + a small JSON API on top of rule_engine.py (stdlib only).

  .venv/bin/python web/server.py                      # http://localhost:8000
  .venv/bin/python web/server.py --today 2026-11-01   # pretend today is another day (demo)

API
  GET  /api/notices            진행 중인 공고 (마감일이 기준일 이후) — 제목·마감일·지원 내용 한 줄
  GET  /api/notices/<id>       공고 상세 (추출된 사실을 항목별로)
  POST /api/notices/<id>       {"input": {...}} → 상세 + 항목별 자동 체크(auto) + 이 공고 판정(verdict)
  POST /api/match              {"input": {...}, "ids": [...]?} → 추천 / 확인 필요 공고와 판정 근거
"""
import argparse
import json
import re
import sys
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

WEB = Path(__file__).resolve().parent
ROOT = WEB.parent
sys.path.insert(0, str(ROOT / "code" / "engine"))
import rule_engine as R  # noqa: E402

# 상세 페이지 항목 순서: 어떻게 뽑나(선발 기준, 사용자 요청으로 맨 위) → 언제까지 → 무엇을 주나 → 내가 대상인가
# → 무엇을 준비·제출하나 → 참고 정보.
# check = 학생이 직접 판단하거나 해야 하는 항목 (체크박스를 단다), hint = 체크 기준 안내
# fields = 이 섹션에 모으는 추출 필드. 첫 필드가 아닌 항목에는 tags의 이름표를 붙인다.
SECTIONS = [
    dict(key="selection", label="선발 기준", fields=["selection"]),
    dict(key="schedule", label="신청 일정", fields=["application_period", "internal_deadline"],
         tags={"internal_deadline": "학교 마감"}),
    dict(key="benefit", label="지원 내용", fields=["benefit"]),
    dict(key="eligibility", label="지원 자격", fields=["eligibility", "prerequisite"], tags={"prerequisite": "사전 조건"},
         check=True, hint="충족하는 조건에 체크"),
    dict(key="exclusions", label="제외 대상", fields=["exclusions"], check=True, hint="해당하지 않으면 체크"),
    dict(key="overlap_policy", label="중복 수혜", fields=["overlap_policy"], check=True, hint="문제없으면 체크"),
    dict(key="preferences", label="우대 사항", fields=["preferences"]),
    dict(key="documents", label="제출 서류·추천", fields=["required_documents", "document_issue_rule", "recommendation"],
         tags={"document_issue_rule": "발급 기준", "recommendation": "추천"},
         check=True, hint="준비했거나 지킨 항목에 체크"),
    dict(key="application_method", label="신청 방법", fields=["application_method"], check=True, hint="마친 단계에 체크"),
    dict(key="contact", label="문의", fields=["contact"]),
    dict(key="other", label="기타", fields=["other"]),
]
FIELD_SECTION = {f: s["key"] for s in SECTIONS for f in s["fields"]}
# 한 줄짜리 정보는 섹션 대신 제목 아래에 보여 준다
INFO_FIELDS = [("organization", "주관"), ("target_term", "대상 학기"), ("campus", "캠퍼스")]

# 입력 폼 → 규칙 엔진 프로필 (evaluation/INPUT_ITEMS.md 확정본)
STATUS = {"재학": "재학", "휴학": "휴학", "초과학기(졸업유예)": "초과학기", "수료": "수료"}
PLAN = {"없음": [], "휴학 예정": ["휴학예정"], "복학 예정": ["복학예정"]}
# 폼 체크 항목 → 엔진 값 (규칙 파일에 실제로 나오는 표기)
SPECIAL = {"기초생활수급": ["기초수급"], "차상위": ["차상위"], "한부모": ["한부모"], "장애": ["장애"],
           "다문화": ["다문화"], "국가보훈": ["보훈"], "다자녀": ["다자녀"], "재난·가계 급변": ["재난", "가계곤란"],
           "북한이탈": ["북한이탈"]}
NUMBERS = [("학년", "grade", int), ("이수학기", "semesters", int), ("학제", "system", int),
           ("직전평점", "gpa_last", float), ("전체평점", "gpa_total", float), ("만점", "gpa_scale", float),
           ("직전백분위", "pct_last", float), ("전체백분위", "pct_total", float), ("소득구간", "income", int),
           ("이수학점_직전", "credits_last", int)]
TEXTS = [("입학구분", "entry"), ("과정", "course"), ("국적", "nationality"), ("캠퍼스", "campus"),
         ("학과", "major"), ("단과대학", "college")]


def blank(v):
    return v in (None, "", "모름") or (isinstance(v, str) and not v.strip())


def region(inp, prefix):
    sido, sigungu = (inp.get(f"{prefix}_sido") or "").strip(), (inp.get(f"{prefix}_sigungu") or "").strip()
    return f"{sido} {sigungu}".strip()


def to_profile(inp):
    """Form input → rule-engine profile. Anything left blank stays out of the profile (= 모름, never 'no')."""
    p = {}
    if inp.get("status") in STATUS:
        p["학적"] = STATUS[inp["status"]]
    if inp.get("plan") in PLAN:
        p["예정"] = PLAN[inp["plan"]]
    for key, src in TEXTS:
        if not blank(inp.get(src)):
            p[key] = inp[src].strip()
    for key, src, cast in NUMBERS:
        if not blank(inp.get(src)):
            try:
                p[key] = cast(float(inp[src])) if cast is int else cast(inp[src])
            except (TypeError, ValueError):
                pass
    if inp.get("dual"):
        p["복수국적"] = True
    places = {}
    for who, prefix in (("본인", "self"), ("보호자", "guard")):
        where = region(inp, prefix)
        if where:
            places[who] = {"지역": where}
            if not blank(inp.get(f"{prefix}_years")):
                places[who]["기간_년"] = float(inp[f"{prefix}_years"])
    if places:
        p["거주지"] = places
    if region(inp, "hs"):
        p["출신고교_소재지"] = region(inp, "hs")
    special = [v for k in inp.get("special") or [] for v in SPECIAL.get(k, [])]
    if special:
        p["특수사정"] = special
    if inp.get("special_none"):
        p["특수사정_확인"] = True        # 체크하지 않은 특수 사정은 불충족
    return p


def clean(s):
    return re.sub(r"\s+", " ", s or "").strip()


MONEY = re.compile(r"\d[\d,.]*\s*(?:천\s*원|만\s*원|원|유로)|전액")


def benefit_line(result, limit=34):
    """목록에 보여 줄 지원 내용 한 줄. 숫자를 따로 뽑지 않고 원문 문장을 짧게 자른다.
    금액이 있는 문장 중 대학생 대상이거나 대상 제한이 없는 문장을 고른다 (고등학생 금액이 대학생 금액처럼 보이지 않게)."""
    rows = [f for f in result["facts"] if f["field"] == "benefit" and MONEY.search(f.get("raw") or "")]
    def rank(f):
        text = (f.get("scope") or "") + " " + f["raw"]
        if "대학" in text:
            return 0
        if re.search(r"고등|중학|초등", text):
            return 2
        return 1
    if not rows:
        return ""
    raw = clean(min(rows, key=rank)["raw"])
    return raw if len(raw) <= limit else raw[:limit].rstrip() + "…"


def fact_checks(result, structured, prof):
    """Per fact index: T/F/U for the student, plus the open questions of that fact (same logic as R.evaluate)."""
    facts = result["facts"]
    by_fact = {}
    for c in structured["conditions"]:
        if c["kind"] != "마감" and c["fact_index"] < len(facts):
            by_fact.setdefault(c["fact_index"], []).append(c)
    out = {}
    for i, conds in by_fact.items():
        is_ex = facts[i]["field"] == "exclusions" or all(c["kind"] == "제외" for c in conds)
        v = R.fact_value(conds, prof, {}, is_ex)
        scoped = facts[i].get("scope") not in ("", "전체", None)
        asks = sorted({R.question_key(c).replace("[입력] ", "입력하면 확인: ")
                       for c in conds if R.effective(c, prof, {}, is_ex) == R.U})
        out[i] = dict(value=v, scoped=scoped, asks=asks)
    return out


class Store:
    def __init__(self, sources, rules, today):
        self.today = today
        self.notices = {}
        for case, result, structured in R.load(sources, rules):
            man = ROOT / "corpus" / case / "manifest.json"
            meta = json.loads(man.read_text()) if man.exists() else {}
            base = R.evaluate(result, structured, {}, {}, today)        # 빈 프로필: 마감일만 본다
            self.notices[case] = dict(
                id=case, title=clean(meta.get("title")) or R.title_of(case),
                url=meta.get("notice_url") or f"https://www.gachon.ac.kr/bbs/kor/478/{case}/artclView.do",
                posted=(meta.get("list_date") or "").replace(".", "-"),
                deadline=base["deadline"], benefit=benefit_line(result), result=result, structured=structured)

    def is_open(self, n):
        """진행 중 = 마감일을 찾았고 기준일보다 늦다. 마감일을 못 찾은 공고는 넣지 않는다."""
        return bool(n["deadline"]) and R.num_date(n["deadline"]).date() >= self.today

    def open_notices(self):
        return sorted((n for n in self.notices.values() if self.is_open(n)), key=lambda n: n["deadline"])

    def detail(self, case, inp=None):
        n = self.notices.get(case)
        if not n:
            return None
        prof = to_profile(inp) if inp else None
        checks = fact_checks(n["result"], n["structured"], prof) if prof is not None else {}
        items, name, info = {}, "", {}
        info_fields = dict(INFO_FIELDS)
        for i, f in enumerate(n["result"]["facts"]):
            raw = clean(f.get("raw"))
            if not raw:
                continue
            if f["field"] == "scholarship_name":
                name = name or raw
                continue
            if f["field"] in info_fields:
                text = clean(re.sub(r"[\[\]]", " ", raw)) if f["field"] == "campus" else raw
                if text not in info.setdefault(f["field"], []):
                    info[f["field"]].append(text)
                continue
            # 원래 필드를 키로 쓴다: 체크 기록 키(필드:문장)가 섹션을 합쳐도 바뀌지 않게
            key = f["field"] if f["field"] in FIELD_SECTION else "other"
            item = items.setdefault((key, raw), dict(text=raw, scope="", values=[], asks=set()))
            if f.get("scope") not in ("", "전체", None):
                item["scope"] = f["scope"]
            if i in checks:
                ch = checks[i]
                # 특정 대상에만 걸리는 사실이 불충족이면 확정하지 않는다 (엔진과 같은 원칙)
                item["values"].append(R.U if ch["scoped"] and ch["value"] == R.F else ch["value"])
                item["asks"] |= set(ch["asks"])
        sections = []
        for s in SECTIONS:
            rows = []
            for field in s["fields"]:                     # 합친 섹션은 필드 순서대로 (예: 신청 기간 → 학교 마감)
                for (key, _), it in items.items():
                    if key != field:
                        continue
                    auto = R.AND(it["values"]) if it["values"] else ""   # T 충족 / F 불충족 / U 모름 / "" 판단 정보 없음
                    rows.append(dict(field=field, tag=s.get("tags", {}).get(field, ""), text=it["text"],
                                     scope=it["scope"], auto=auto, asks=sorted(it["asks"]) if auto == R.U else []))
            if rows:
                sections.append(dict(key=s["key"], label=s["label"], check=s.get("check", False),
                                     hint=s.get("hint", ""), items=rows))
        info_rows = [dict(label=label, text=" / ".join(info[f])) for f, label in INFO_FIELDS if info.get(f)]
        out = dict(id=n["id"], title=n["title"], url=n["url"], posted=n["posted"], deadline=n["deadline"],
                   open=self.is_open(n), name=name, info=info_rows, sections=sections, today=self.today.isoformat())
        if prof is not None:
            out["verdict"] = self.judge(n, prof)
        return out

    def judge(self, n, prof):
        r = R.evaluate(n["result"], n["structured"], prof, {}, self.today)
        return dict(id=n["id"], title=n["title"], deadline=n["deadline"], benefit=n["benefit"], status=r["status"],
                    reasons=sorted({clean(f["raw"]) for f, _ in r["reasons"]}),
                    open=sorted({R.question_key(c).replace("[입력] ", "입력 필요: ") for _, c in r["open"]}),
                    cautions=sorted({R.question_key(c).replace("[입력] ", "") for _, c in r["cautions"]}))

    def match(self, inp, ids=None):
        prof = to_profile(inp)
        rows = [self.judge(n, prof) for n in self.open_notices() if not ids or n["id"] in ids]
        return dict(profile=prof, today=self.today.isoformat(), results=rows)


class Handler(SimpleHTTPRequestHandler):
    store: Store = None

    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(WEB / "static"), **kw)

    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(min(n, 100_000)) or b"{}")
            return body if isinstance(body, dict) else None
        except (ValueError, json.JSONDecodeError):
            return None

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/notices":
            rows = [dict(id=n["id"], title=n["title"], deadline=n["deadline"], benefit=n["benefit"])
                    for n in self.store.open_notices()]
            return self.send_json(dict(today=self.store.today.isoformat(), notices=rows))
        m = re.fullmatch(r"/api/notices/(\w+)", path)
        if m:
            d = self.store.detail(m.group(1))
            return self.send_json(d) if d else self.send_json({"error": "not found"}, 404)
        if path.startswith("/api/"):
            return self.send_json({"error": "not found"}, 404)
        return super().do_GET()

    def do_POST(self):
        path = urlparse(self.path).path
        body = self.read_json()
        if body is None:
            return self.send_json({"error": "bad json"}, 400)
        if path == "/api/match":
            return self.send_json(self.store.match(body.get("input") or {}, body.get("ids")))
        m = re.fullmatch(r"/api/notices/(\w+)", path)
        if m:
            d = self.store.detail(m.group(1), body.get("input") or {})
            return self.send_json(d) if d else self.send_json({"error": "not found"}, 404)
        return self.send_json({"error": "not found"}, 404)

    def log_message(self, fmt, *args):
        if "/api/" in str(args[0] if args else ""):
            super().log_message(fmt, *args)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--sources", default=str(ROOT / "evaluation/demo50_sources.csv"))
    ap.add_argument("--rules", default=str(ROOT / "evaluation/rules/demo50-haiku"))
    ap.add_argument("--today", default=datetime.now().strftime("%Y-%m-%d"))
    a = ap.parse_args()
    today = datetime.strptime(a.today, "%Y-%m-%d").date()
    Handler.store = Store(a.sources, a.rules, today)
    print(f"공지 {len(Handler.store.notices)}건 로드, 기준일 {today}, 진행 중 {len(Handler.store.open_notices())}건")
    print(f"http://{a.host}:{a.port}  (끄려면 Ctrl+C)")
    httpd = ThreadingHTTPServer((a.host, a.port), Handler)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()          # 포트를 바로 돌려준다
        print("\n서버를 종료했습니다.")


if __name__ == "__main__":
    main()
