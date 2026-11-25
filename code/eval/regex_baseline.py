"""Rule-only baseline (no AI) on the 10 judged notices — reviewer request ⑦ (2026-11-25).

  .venv/bin/python code/eval/regex_baseline.py        # writes evaluation/regex_baseline.csv, prints the summary

Uses the attribute dictionary of feature_stats.py (the 2-year frequency analysis) on the same converted text the
models received without images (corpus/<id>/fulltext.txt: body + HWP/HWPX/text-PDF; scanned images are not
readable without OCR/AI). For each gold tier-1 row (tier 1 as redefined 2026-11-25: conditions the rule engine
decides = tier 1 plus 이수학점·전공·출신지역·나이; '범위밖' rows skipped):
  detected     = the attribute's pattern matches somewhere in the notice text
  value_found  = the gold rule's key values (numbers, region, status words, deadline date) appear within 60 chars
                 of a match — a generous reading: a real rule system would still have to pick the right value
Relations (all/any/branch) cannot come out of a pattern dictionary at all, so the baseline scores 0/20 there.
"""
import csv
import glob
import re
from collections import Counter
from pathlib import Path

from feature_stats import COMPILED

ROOT = Path(__file__).resolve().parents[2]  # repo root (code/<dir>/this.py)
PAT = {name: pat for name, _, pat in COMPILED}
SPECIAL = [pat for _, grp, pat in COMPILED if grp == "특수사정"]
MAP = {"학적": ["학적 상태(재학·휴학·졸업)", "학년·학기"], "학년·학기": ["학년·학기"], "성적": ["성적(평점)"],
       "소득": ["소득분위·지원구간"], "거주": ["거주지(주민등록)"], "출신지역": ["출신 고교·지역"],
       "국적": ["국적·외국인"], "이수학점": ["이수 학점"], "전공": ["전공·계열"], "나이": ["나이"]}
INPUT2 = {"이수학점", "전공", "출신지역", "나이"}
STATUS = ["재학", "휴학", "초과학기", "신입생", "편입생", "대학원", "자퇴", "퇴학", "복학", "수료", "졸업유예", "학업중지"]
DATE_CTX = re.compile(r"[^\n]{0,40}(?:기간|기한|마감|까지|접수)[^\n]{0,40}")
NUM = re.compile(r"\d+(?:\.\d+)?")


# --tuned: patterns added for value extraction after looking at the misses on these same 10 notices
# (so the tuned score is an optimistic upper bound for a rule-only system, not a fair held-out number)
TUNED = {
    "성적": [r"평균\s*\d+(?:\.\d+)?\s*학점", r"\d{2}\s*점\s*이상", r"백분위\s*\d{2}", r"석차\s*상위\s*\d+\s*%",
             r"[A-D][+0]\s*이상", r"\d(?:\.\d+)?\s*/\s*4\.[35]"],
    "학적": [r"계속\s*등록", r"대학원\s*(?:생|학생)", r"신\s*[·ㆍ]\s*편입생", r"자퇴|퇴학", r"복학\s*예정", r"휴학\s*예정"],
    "학년·학기": [r"[1-6]\s*학년", r"\d+\s*개?\s*학기"],
    "출신지역": [r"도내\s*소재\s*(?:중|고등)", r"등록기준지", r"소재\s*(?:중학교|고등학교)"],
    "거주": [r"주민등록", r"주소를\s*두"],
    "이수학점": [r"\d+\s*학점\s*이상"],
    "전공": [r"[가-힣]+(?:학과|전공|대학)\s*(?:재학생|소속|학생)", r"[가-힣]+대학\s*소속"],
    "특수사정": [r"생활\s*보호|가계\s*곤란"],
}
TUNED_ON = False


def snippets(text, pats, pad=60):
    out = []
    for p in pats:
        for m in p.finditer(text):
            out.append(text[max(0, m.start() - pad):m.end() + pad])
    return out


def key_values(row):
    rule = row["rule"]
    attr = row["filter_attr"]
    if attr == "마감":
        m = re.search(r"(\d{4})-(\d{2})-(\d{2})", rule)
        return [("date", int(m.group(2)), int(m.group(3)))] if m else []
    if attr in ("거주", "출신지역"):
        return [("word", w) for w in re.findall(r"[가-힣]{2,}(?:시|군|구|도)", rule)] + \
               [("num", n) for n in NUM.findall(rule)]
    if attr == "학적":
        return [("word", w) for w in STATUS if w in rule]
    if attr == "국적":
        return [("word", "외국" if "외국" in rule else "대한민국")]
    if attr == "특수사정":
        return [("word", w) for w in re.findall(r"기초수급|생활보호|차상위|가계곤란|장애|다문화|보훈|한부모|다자녀", rule)]
    if attr == "전공":
        return [("word", w[:3]) for w in re.findall(r"[가-힣]{2,}", rule.split("=")[-1].split("AND")[0])][:3]
    return [("num", n) for n in NUM.findall(rule.split("(")[0]) if n != "0"]


def found(kv, snips, text):
    if not kv:
        return False
    joined = "\n".join(snips)
    for k in kv:
        if k[0] == "num" and not re.search(rf"(?<![\d.]){re.escape(k[1])}(?![\d])", joined):
            return False
        if k[0] == "word" and k[1].replace("기초수급", "기초") not in joined.replace(" ", ""):
            return False
        if k[0] == "date":
            ok = any(re.search(rf"(?<!\d){k[1]}\s*[.월/-]\s*0?{k[2]}(?!\d)", s) for s in DATE_CTX.findall(text))
            if not ok:
                return False
    return True


def main():
    global TUNED_ON
    import sys
    TUNED_ON = "--tuned" in sys.argv
    rows = []
    for g in sorted(glob.glob(str(ROOT / "evaluation/skeleton/gold/*_gold.csv"))):
        case = Path(g).stem.split("_")[0]
        text = (ROOT / "corpus" / case / "fulltext.txt").read_text(encoding="utf-8", errors="ignore")
        for r in csv.DictReader(open(g, encoding="utf-8-sig")):
            if r["tier"] == "범위밖" or not (r["tier"] == "1" or (r["tier"] == "2" and r["filter_attr"] in INPUT2)):
                continue
            attr = r["filter_attr"]
            if attr == "마감":
                pats, detected = [], bool(DATE_CTX.search(text))
            elif attr == "특수사정":
                pats = SPECIAL
                detected = any(p.search(text) for p in pats)
            else:
                pats = [PAT[n] for n in MAP.get(attr, [])]
                detected = any(p.search(text) for p in pats)
            if TUNED_ON and attr in TUNED:
                pats = list(pats) + [re.compile(t) for t in TUNED[attr]]
                detected = detected or any(p.search(text) for p in pats)
            snips = snippets(text, pats)
            value_ok = detected and found(key_values(r), snips, text)
            image_only = "스캔" in r.get("availability", "")
            rows.append(dict(case=case, gold_id=r["gold_id"], filter_attr=attr, rule=r["rule"],
                             image_only=image_only, detected=detected, value_found=value_ok))
    out = ROOT / ("evaluation/regex_baseline_tuned.csv" if TUNED_ON else "evaluation/regex_baseline.csv")
    with open(out, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    n = len(rows)
    det = sum(r["detected"] for r in rows)
    val = sum(r["value_found"] for r in rows)
    img = [r for r in rows if r["image_only"]]
    print(f"tier-1 conditions {n}: detected {det} ({det / n:.0%}), value found {val} ({val / n:.0%})")
    print(f"  in scanned images only: {len(img)} → value found {sum(r['value_found'] for r in img)}")
    by = Counter((r["filter_attr"], r["value_found"]) for r in rows)
    for a in sorted({r["filter_attr"] for r in rows}):
        print(f"  {a}: {by[(a, True)]}/{by[(a, True)] + by[(a, False)]}")
    print("relations (all/any/branch): not produced by a pattern dictionary → 0/20")
    print("→", out.relative_to(ROOT))


if __name__ == "__main__":
    main()
