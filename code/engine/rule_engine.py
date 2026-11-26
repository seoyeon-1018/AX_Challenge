"""ScholarFit rule engine (design: three-valued checks, group relations, recall-first).

  .venv/bin/python code/engine/rule_engine.py --profile evaluation/profiles/sample.json \
      --rules evaluation/rules/demo50-haiku --sources evaluation/demo50_sources.csv --today 2026-09-01

Per notice:
  1. each structured condition → T (met) / F (violated) / U (unknown), from the student profile and answers
  2. conditions of one fact → AND, except those sharing alt_set (OR); exclusion facts are negated
  3. facts and groups → all = Kleene AND, any/branch = Kleene OR (branch: the student's branch is not known)
  4. a scoped fact (scope ≠ 전체) inside an all-group that comes out F is weakened to U: the engine cannot tell for
     sure that the scope covers this student, and the service only excludes on a definitely violated condition
  5. result: 추천 (T) / 확인 필요 (U, with the open conditions) / 제외 (F, with the violated conditions and quotes)
     / 마감 지남; the next question is the open condition that appears in the most 확인 필요 notices.
Profile format: evaluation/profiles/sample.json. Unanswered = unknown, never "no".
Deadline (2026-11-26): the earliest end date among school and foundation deadlines.
Confirmed design (2026-11-25): unknown exclusions only add a caution; unverifiable targets stay unknown; grades take
평점 and 백분율; 학과 plus 단과대학; the special-circumstance list has an explicit "해당 없음" (특수사정_확인 = true);
가계곤란 is never violated by "해당 없음" (vague "경제적으로 어려운" wording).
"""
import argparse
import csv
import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # repo root (code/<dir>/this.py)
T, F, U = "T", "F", "U"
LETTER = {"A+": 4.5, "A0": 4.0, "A": 4.0, "B+": 3.5, "B0": 3.0, "B": 3.0, "C+": 2.5, "C0": 2.0, "C": 2.0, "D+": 1.5}
NUM = re.compile(r"-?\d+(?:\.\d+)?")


def AND(vals):
    vals = list(vals)
    return F if F in vals else (T if all(v == T for v in vals) else U)


def OR(vals):
    vals = list(vals)
    return T if T in vals else (F if vals and all(v == F for v in vals) else U)


def NOT(v):
    return {T: F, F: T, U: U}[v]


def num(x):
    if x is None:
        return None
    if isinstance(x, (int, float)):
        return float(x)
    s = str(x).strip()
    if s.upper() in LETTER:
        return LETTER[s.upper()]
    m = NUM.search(s)
    return float(m.group()) if m else None


def compare_list(a, op, vals):
    """in / not_in over a list of numbers; otherwise compare with the first value."""
    if op in ("in", "not_in") and len(vals) > 1:
        if a is None:
            return U
        hit = any(num(v) == a for v in vals)
        return (T if hit else F) if op == "in" else (F if hit else T)
    return compare(a, op, num(vals[0]) if vals else None)


def compare(a, op, b):
    if a is None or b is None:
        return U
    op = {"in": "=", "not_in": "!=", "is_true": "="}.get(op, op)
    return T if {"=": a == b, "!=": a != b, ">=": a >= b, "<=": a <= b, ">": a > b, "<": a < b}[op] else F


SIDO = {"서울특별시": "서울", "부산광역시": "부산", "대구광역시": "대구", "인천광역시": "인천", "광주광역시": "광주",
        "대전광역시": "대전", "울산광역시": "울산", "세종특별자치시": "세종", "경기도": "경기", "강원특별자치도": "강원",
        "강원도": "강원", "충청북도": "충북", "충청남도": "충남", "전북특별자치도": "전북", "전라북도": "전북",
        "전라남도": "전남", "경상북도": "경북", "경상남도": "경남", "제주특별자치도": "제주", "제주도": "제주"}


def short_region(s):
    """'경상남도 김해시' and '경남 김해시' must compare equal: full province names → two-letter short names."""
    for full, short in SIDO.items():
        s = s.replace(full, short)
    return s


def region_match(student_region, values):
    if not student_region:
        return U
    s = short_region(student_region).replace(" ", "")
    for v in values:
        toks = [t for t in re.split(r"[\s·,]+", short_region(v)) if t]
        if toks and all(t.replace("특별자치도", "").replace("광역시", "")[:2] in s for t in toks):
            return T
    return F


def years_required(basis):
    m = re.search(r"(\d+(?:\.\d+)?)\s*년", basis or "")
    if m:
        return float(m.group(1))
    m = re.search(r"(\d+)\s*개월", basis or "")
    return float(m.group(1)) / 12 if m else None


def status_set(p):
    s = set()
    if p.get("학적"):
        s.add(p["학적"])
    if p.get("학적") in ("초과학기", "졸업유예"):           # the input form asks them as one value
        s |= {"초과학기", "졸업유예"}
    s |= set(p.get("예정", []))                       # 휴학예정, 복학예정
    if p.get("입학구분") in ("신입생", "편입생"):
        s.add(p["입학구분"])
    if p.get("과정") == "대학원":
        s.add("대학원생")
    return s


# attributes check() decides from the student profile (input form). Every other attribute is decided by the
# student's answer to the condition's question (answers[question] = True/False), or stays unknown.
PROFILE_ATTRS = {"학적", "학년", "이수학기", "잔여학기", "학제", "성적_직전평점", "성적_전체평점", "성적_직전백분위",
                 "성적_전체백분위", "소득구간", "이수학점_직전", "나이", "국적", "캠퍼스", "거주지", "출신고교_소재지",
                 "학과", "특수사정"}


def answerable(c):
    """The condition is decided by a yes/no answer (not by the profile) and has a question to ask."""
    return c["attr"] not in PROFILE_ATTRS and bool((c.get("question") or "").strip())


def check(c, p, answers):
    """One structured condition → T/F/U."""
    attr, op, vals, basis = c["attr"], c["op"], c["values"], c.get("basis", "")
    if attr == "학적":
        st = status_set(p)
        if not st:
            return U
        known = {"재학", "휴학", "초과학기", "졸업유예", "수료", "졸업예정"}
        hit = bool(st & set(vals))
        if not hit and set(vals) & {"신입생", "편입생"} and not p.get("입학구분"):
            return U
        if not hit and set(vals) & {"휴학예정", "복학예정"} and "예정" not in p:
            return U
        res = T if hit else (F if st & known or set(vals) & known else U)
        return NOT(res) if op in ("!=", "not_in") else res
    if attr in ("학년", "이수학기", "잔여학기", "학제"):
        semesters = p.get("학제", 4) * 2
        have = {"학년": p.get("학년"), "이수학기": p.get("이수학기"), "학제": p.get("학제", 4),
                "잔여학기": None if p.get("이수학기") is None else semesters - p["이수학기"]}[attr]
        if attr == "학년" and any(v in ("최종", "최종-1") for v in vals):
            if p.get("학년") is None:
                return U
            last = p.get("학제", 4)
            ok = any((v == "최종" and p["학년"] == last) or (v == "최종-1" and p["학년"] == last - 1) for v in vals)
            return T if ok else F
        if op in ("in", "not_in", "="):
            res = T if have is not None and any(num(v) == have for v in vals) else (U if have is None else F)
            return NOT(res) if op == "not_in" else res
        return compare(num(have), op, num(vals[0]) if vals else None)
    if attr.startswith("성적_"):
        key = {"성적_직전평점": "직전평점", "성적_전체평점": "전체평점",
               "성적_직전백분위": "직전백분위", "성적_전체백분위": "전체백분위"}[attr]
        scale = num(re.search(r"(4\.[35])\s*만점", basis).group(1)) if re.search(r"4\.[35]\s*만점", basis) else None
        if scale and p.get("만점") and scale != p["만점"]:
            return U
        return compare_list(num(p.get(key)), op, vals)
    if attr in ("소득구간", "이수학점_직전", "나이"):
        key = {"소득구간": "소득구간", "이수학점_직전": "이수학점_직전", "나이": "나이"}[attr]
        return compare_list(num(p.get(key)), op, vals)
    if attr in ("국적", "캠퍼스"):
        have = p.get(attr)
        if not have:
            return U
        res = T if have in vals or (attr == "국적" and "복수국적" in vals and p.get("복수국적")) else F
        return NOT(res) if op in ("!=", "not_in") else res
    if attr in ("거주지", "출신고교_소재지"):
        if attr == "출신고교_소재지":
            return region_match(p.get("출신고교_소재지"), vals)
        who = {"보호자": "보호자", "가족": "보호자"}.get(c.get("subject"), "본인")
        place = (p.get("거주지") or {}).get(who) or {}
        res = region_match(place.get("지역"), vals)
        need = years_required(basis)
        if res == T and need is not None:
            res = compare(num(place.get("기간_년")), ">=", need)
        return res
    if attr == "학과":
        major, college = p.get("학과") or "", p.get("단과대학") or ""
        if not major and not college:
            return U
        def hit(name):
            return any(v and name and (v in name or name in v) for v in vals)
        if hit(major) or hit(college):
            return T
        if any("계" in v for v in vals):          # field categories (이공계, 인문계): not decidable from a name
            return U
        college_like = any(v.endswith("대학") or len(v) <= 4 for v in vals)
        return U if college_like and not college else F
    if attr == "특수사정":
        if set(p.get("특수사정", [])) & set(vals):
            return T
        # unchecked is unknown, unless the student went through the list and chose "해당 없음" for the rest.
        # 가계곤란 stays unknown even then: notices use it for vague wording ("경제적으로 어려운 학생") that a student
        # outside the checklist can still meet, so it must never exclude (user decision 2026-11-25)
        if "가계곤란" in vals:
            return U
        return F if p.get("특수사정_확인") else U
    q = c.get("question", "")
    if answerable(c) and q in answers:
        return T if answers[q] else F
    return U


def effective(c, p, answers, is_exclusion_fact):
    """A '제외' condition inside an eligibility sentence ("재학생 (휴학생 불가)") counts as NOT(condition)."""
    v = check(c, p, answers)
    return NOT(v) if c["kind"] == "제외" and not is_exclusion_fact else v


def fact_value(conds, p, answers, is_exclusion):
    sets = {}
    for c in conds:
        sets.setdefault(c.get("alt_set") or f"_{id(c)}", []).append(effective(c, p, answers, is_exclusion))
    v = AND(OR(vs) for vs in sets.values())
    return NOT(v) if is_exclusion else v


def is_scoped(fact):
    return fact.get("scope") not in ("", "전체", None)


def weaken_scoped(v, fact, logic):
    """A scoped fact (scope ≠ 전체) never decides, because the engine cannot tell whether the scope covers this
    student: F in an AND context (logic "all", or no group) and T in an OR context (any / branch) become U.
    The single place for this rule: the verdict and the detail page both use it (via fact_values)."""
    if not is_scoped(fact):
        return v
    if (logic == "all" and v == F) or (logic != "all" and v == T):
        return U
    return v


def evaluate(result, structured, p, answers, today):
    facts = result["facts"]
    by_fact = {}
    for c in structured["conditions"]:
        by_fact.setdefault(c["fact_index"], []).append(c)
    groups = {g["id"]: g for g in result.get("groups", [])}
    fv, detail, ex_facts = {}, {}, set()
    deadlines = []
    for i, conds in by_fact.items():
        if i >= len(facts):
            continue
        cond_elig = [c for c in conds if c["kind"] != "마감"]
        deadlines += [(c, facts[i]) for c in conds if c["kind"] == "마감"]
        if not cond_elig:
            continue
        is_ex = facts[i]["field"] == "exclusions" or all(c["kind"] == "제외" for c in cond_elig)
        fv[i] = fact_value(cond_elig, p, answers, is_ex)
        if is_ex:
            ex_facts.add(i)
        detail[i] = [(c, effective(c, p, answers, is_ex)) for c in cond_elig]

    grouped_cautions = set()
    # per fact: the value the verdict treats it as (scope rule applied), for display. Exclusion facts are stored
    # before the "unknown exclusion → caution" step, so an unknown exclusion still shows as unknown.
    shown = {}
    for i, v in fv.items():
        gid = facts[i].get("group")
        logic = groups[gid].get("logic", "all") if gid in groups else "all"
        shown[i] = weaken_scoped(v, facts[i], "all" if logic == "list" else logic)

    def group_value(gid, seen=()):
        if gid in seen:
            return U
        g = groups.get(gid, {"logic": "all"})
        logic = g.get("logic", "all")
        if logic == "list":
            return T
        members = []
        for i, v in fv.items():
            if facts[i].get("group") == gid:
                if facts[i]["field"] == "exclusions" and v == U:
                    grouped_cautions.add(i)       # unknown exclusion inside a group: caution, do not block
                    v = T
                members.append(weaken_scoped(v, facts[i], logic))   # never decide on an unverified target
        members += [group_value(k, seen + (gid,)) for k, h in groups.items() if h.get("parent") == gid]
        if not members:
            return T
        return AND(members) if logic == "all" else OR(members)

    top = [group_value(k) for k, g in groups.items() if not g.get("parent") and g.get("logic") != "list"
           and any(facts[i].get("group") == k for i in fv) | any(h.get("parent") == k for h in groups.values())]
    cautions = []
    for i, v in fv.items():
        gid = facts[i].get("group")
        if not gid or gid not in groups:
            if facts[i]["field"] == "exclusions":
                # a standalone exclusion only removes the notice when it surely applies; unknown → caution
                if v == F and not is_scoped(facts[i]):
                    top.append(F)
                elif v != T:
                    cautions.append(i)
                continue
            top.append(weaken_scoped(v, facts[i], "all"))
    overall = AND(top) if top else U

    due = None
    if deadlines:
        year = notice_year(result)
        dated = [(num_date(c["values"][0], year), c, f) for c, f in deadlines if c["values"]]
        dated = [d for d in dated if d[0] and not re.match(r"\s*(?:신청\s*)?시작", d[1].get("basis", ""))]
        # a period "A ~ B" sometimes comes back as two 마감 conditions of one sentence: keep the end (latest) per sentence
        per_fact = {}
        for d in dated:
            key = id(d[2])
            if key not in per_fact or d[0] > per_fact[key][0]:
                per_fact[key] = d
        dated = list(per_fact.values())
        # the student deadline is the earliest end date, school or foundation (user decision 2026-11-26): a later
        # school deadline must not hide an earlier step the student does directly (e.g. 재단 온라인 신청)
        pick = min(dated, key=lambda d: d[0]) if dated else None
        if pick:
            due = pick[0]
    if due and due.date() < today:
        status = "마감 지남"
    else:
        status = {T: "추천", U: "확인 필요", F: "제외"}[overall]
    # reasons are whole sentences that come out violated (fv F): a sentence with "A 또는 B" is not a reason when only A
    # fails. Scoped ones stay in (shown as "해당 대상이면 맞지 않는 조건"). Per sentence, the conditions that broke it:
    # unmet ones, or for an exclusion sentence the excluded state that applies.
    reasons = [(facts[i], c) for i, lst in detail.items() if fv[i] == F
               for c, v in lst if v == (T if i in ex_facts else F)]
    cautions = cautions + sorted(grouped_cautions)
    open_conds = [(facts[i], c) for i, lst in detail.items() for c, v in lst if v == U and i not in cautions]
    caution_conds = [(facts[i], c) for i in cautions for c, v in detail[i] if v == U]
    return dict(status=status, overall=overall, deadline=due.strftime("%Y-%m-%d %H:%M") if due else "",
                reasons=reasons, open=open_conds, cautions=caution_conds, fact_values=shown)


def num_date(s, year=None):
    s = s.strip()
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            pass
    m = re.match(r"(\d{1,2})\.\s*(\d{1,2})\.?(?:\([^)]*\))?\s*(?:(\d{1,2}):(\d{2}))?", s)   # "10.02(금) 17:00"
    if m and year:
        return datetime(year, int(m.group(1)), int(m.group(2)), int(m.group(3) or 0), int(m.group(4) or 0))
    return None


def notice_year(result):
    m = re.search(r"(20\d\d)[.-]", json.dumps(result.get("source_status", ""), ensure_ascii=False))
    for f in result["facts"]:
        m = m or re.search(r"(20\d\d)", f.get("raw", ""))
    return int(m.group(1)) if m else None


def question_key(c):
    if c["attr"] in ("기타", "수혜이력", "어학") or c.get("question"):
        return c.get("question") or c["attr"]
    return f"[입력] {c['attr']}"


def load(sources_csv, rules_dir):
    out = []
    with open(sources_csv, encoding="utf-8") as fh:
        sources = list(csv.DictReader(fh))
    for s in sources:
        rp = Path(rules_dir) / f"{s['case']}.json"
        runs = sorted((ROOT / s["root"] / s["dir"] / "outputs_v2" / s["tag"]).glob("*/result.json"))
        if rp.exists() and runs:
            out.append((s["case"], json.loads(runs[-1].read_text(encoding="utf-8")), json.loads(rp.read_text(encoding="utf-8"))))
    return out


def title_of(case):
    m = ROOT / "corpus" / case / "manifest.json"
    if m.exists():
        return re.sub(r"\s+", " ", json.loads(m.read_text(encoding="utf-8")).get("title", case)).strip()
    return case


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", required=True)
    ap.add_argument("--rules", required=True)
    ap.add_argument("--sources", required=True)
    ap.add_argument("--today", default=datetime.now().strftime("%Y-%m-%d"))
    ap.add_argument("--out")
    a = ap.parse_args()
    prof = json.loads(Path(a.profile).read_text(encoding="utf-8"))
    answers = prof.pop("answers", {})
    today = datetime.strptime(a.today, "%Y-%m-%d").date()
    rows, qcount = [], Counter()
    for case, result, structured in load(a.sources, a.rules):
        r = evaluate(result, structured, prof, answers, today)
        rows.append((case, r))
        if r["status"] == "확인 필요":
            for k in {question_key(c) for _, c in r["open"]}:
                qcount[k] += 1
    order = {"추천": 0, "확인 필요": 1, "제외": 2, "마감 지남": 3}
    print(f"기준일 {today} / 공지 {len(rows)}건: " + ", ".join(f"{k} {sum(1 for _, r in rows if r['status'] == k)}"
                                                         for k in order))
    for case, r in sorted(rows, key=lambda x: (order[x[1]["status"]], x[1]["deadline"])):
        print(f"- [{r['status']}] {title_of(case)[:50]} (마감 {r['deadline'] or '?'})")
        if r["status"] == "제외":
            for f, c in r["reasons"][:2]:
                print(f"    제외 이유: {f['raw'][:60]}")
        if r["status"] in ("추천", "확인 필요") and r["cautions"]:
            print(f"    해당하면 제외: " + "; ".join(sorted({question_key(c) for _, c in r['cautions']}))[:120])
        if r["status"] == "확인 필요":
            print(f"    확인할 것: " + "; ".join(sorted({question_key(c) for _, c in r['open']}))[:150])
    print("\n다음에 물을 질문 (확인 필요 공지 수):")
    for k, n in qcount.most_common(5):
        print(f"  {n}건  {k}")
    if a.out:
        Path(a.out).write_text(json.dumps([dict(case=c, title=title_of(c), status=r["status"], deadline=r["deadline"],
                                                reasons=[f["raw"] for f, _ in r["reasons"]],
                                                open=sorted({question_key(x) for _, x in r["open"]}))
                                           for c, r in rows], ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
