"""Draw the evaluation notice candidates (EXPERIMENT_PLAN.md 4.2). No API calls.

  .venv/bin/python code/archive/select_eval.py            # writes evaluation/test_candidates.csv, prints a summary

Population: '장학금 신청형' rows of evaluation/notice_population_2y.csv (built by feature_stats.py),
minus the dev-6 scholarships, one notice per recurring scholarship (title with years/semesters removed).

The information-location type is an AUTOMATIC GUESS from corpus/<id>/fulltext.txt section sizes,
attachment extensions and corpus_index.csv image counts. The plan requires the team to open the
attachments and confirm it (column confirmed_type); fix the type there, then re-run with --confirmed
to redraw with confirmed types (rows without a confirmation keep the guess).

The sets are nested so the writer count can be decided later: set20 ⊂ set30 ⊂ set40. Quotas follow
the 30-notice table in 4.2, scaled. Content tags are keyword guesses from the same text and are only
used to report shortfalls against the minimum counts; replacements are recorded by hand (4.2 step 6).
"""
import csv
import random
import re
import sys
from collections import Counter, defaultdict

from pathlib import Path as _P

sys.path.insert(0, str(_P(__file__).resolve().parents[1] / "extract"))  # pipeline, extract_v2
from pipeline import ROOT

EVAL = ROOT / "evaluation"
CORPUS = ROOT / "corpus"
SEED = 20261123

TYPES = ["본문 중심", "HWP", "HWPX·DOCX", "텍스트 PDF", "이미지·스캔", "여러 자료 혼합"]
QUOTA = {  # nested: set20 -> set30 -> set40 (30 column is the plan's table)
    "본문 중심": (5, 7, 9), "HWP": (4, 6, 8), "HWPX·DOCX": (2, 3, 4),
    "텍스트 PDF": (3, 5, 7), "이미지·스캔": (3, 4, 5), "여러 자료 혼합": (3, 5, 7),
}
TAG_MIN30 = {"복합 자격": 6, "유형별 금액": 4, "중복수혜": 4, "내부 마감": 4, "발급일 조건": 4,
             "지역 조건": 4, "특수 사정": 3, "정정·연장": 2}

NOT_SCHOLARSHIP = re.compile(r"공모전|홍보대사|서포터즈|기자단|수기\s*공모")  # misread as applications
DEV6 = re.compile(r"외국인\s*장학금|이오순|장학사정관|릴레이쉽|통영시|은평구민|문우림|한국고등교육재단")
FORM = re.compile(r"신청서|지원서|추천서|자기소개서|소개서|서약서|동의서|양식|서식|확인서|계획서|증명서|명세서|"
                  r"매뉴얼|에세이|어떻게\s*생각")
SECTION = re.compile(r"^\[(R\d{4}) (.*)\]$", re.M)
CONDITION_COLS = ["학년·학기", "학적 상태(재학·휴학·졸업)", "성적(평점)", "이수 학점", "소득분위·지원구간",
                  "거주지(주민등록)", "출신 고교·지역", "국적·외국인", "전공·계열", "나이", "기초수급·차상위",
                  "장애", "다문화", "국가유공자·보훈", "한부모·가족 형태", "재난·가계 급변", "어학 성적",
                  "기수혜·수혜 이력"]
SPECIAL_COLS = ["기초수급·차상위", "장애", "다문화", "국가유공자·보훈", "한부모·가족 형태", "재난·가계 급변"]


def series_key(title):
    t = re.sub(r"\[[^\]]*\]|RE:|└", "", title)
    t = re.sub(r"\d{2,4}\s*(년도?|-\d|학년도)?|\d\s*학기|[1-9]\s*차|상반기|하반기|제\s*\d+\s*기|N$", "", t)
    t = re.sub(r"\(최종\)|\(추가\)|추가|재공고|연장|정정|변경|\s|[^가-힣A-Za-z]", "", t)
    return t[:24]


def sections(case):
    p = CORPUS / case / "fulltext.txt"
    if not p.exists():
        return []
    text = p.read_text(encoding="utf-8", errors="ignore")
    marks = list(SECTION.finditer(text))
    out = []
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        out.append({"id": m.group(1), "title": m.group(2), "chars": len(text[m.end():end].strip())})
    return out


def ext_kind(title):
    t = title.lower()
    if t.endswith(".hwp"):
        return "HWP"
    if t.endswith((".hwpx", ".docx", ".doc")):
        return "HWPX·DOCX"
    if t.endswith(".pdf"):
        return "텍스트 PDF"
    if t.endswith((".jpg", ".jpeg", ".png", ".gif")):
        return "이미지·스캔"
    return "기타"


def guess_type(case, idx):
    secs = sections(case)
    body = secs[0]["chars"] if secs else 0
    content = [s for s in secs[1:] if not FORM.search(s["title"]) and s["chars"] >= 300]
    image_only = int(idx.get("image_only_sources") or 0) + int(idx.get("pdf_textless_pages") or 0)
    kinds = sorted({ext_kind(s["title"]) for s in content} - {"기타"})
    if image_only and body < 600 and not content:
        return "이미지·스캔", f"본문 {body}자, 이미지/스캔 자료 {image_only}"
    if not content:
        return "본문 중심", f"본문 {body}자, 내용 첨부 없음"
    if body < 600 and len(kinds) == 1:
        return kinds[0], f"본문 {body}자, 내용 첨부 {len(content)}개({kinds[0]})"
    return "여러 자료 혼합", f"본문 {body}자, 내용 첨부 {len(content)}개({'/'.join(kinds) or '기타'})"


def tags_of(row, case):
    tags = []
    n_cond = sum(row[c] == "1" for c in CONDITION_COLS)
    if n_cond >= 3:
        tags.append("복합 자격")
    p = CORPUS / case / "fulltext.txt"
    text = p.read_text(encoding="utf-8", errors="ignore") if p.exists() else ""
    if len(set(re.findall(r"\d[\d,]*\s*만\s*원", text))) >= 2:
        tags.append("유형별 금액")
    if row["중복수혜 제한"] == "1":
        tags.append("중복수혜")
    if row["학과·단과대 경유(내부 마감)"] == "1":
        tags.append("내부 마감")
    if row["서류 발급일 조건"] == "1":
        tags.append("발급일 조건")
    if row["거주지(주민등록)"] == "1" or row["출신 고교·지역"] == "1":
        tags.append("지역 조건")
    if any(row[c] == "1" for c in SPECIAL_COLS):
        tags.append("특수 사정")
    if re.search(r"정정|연장|재공고|변경", row["title"]):
        tags.append("정정·연장")
    if re.search(r"홈페이지\s*(에서|를|를\s*통해)?\s*(참조|참고|확인)", text):
        tags.append("외부 확인 필요")
    return tags, n_cond


def main():
    confirmed = {}
    out_path = EVAL / "test_candidates.csv"
    if "--confirmed" in sys.argv and out_path.exists():
        for r in csv.DictReader(open(out_path, encoding="utf-8-sig")):
            if r["confirmed_type"].strip():
                confirmed[r["article_id"]] = r["confirmed_type"].strip()
    idx = {r["article_id"]: r for r in csv.DictReader(open(EVAL / "corpus_index.csv", encoding="utf-8-sig"))}
    pop = [r for r in csv.DictReader(open(EVAL / "notice_population_2y.csv", encoding="utf-8-sig"))
           if r["category"] == "장학금 신청형" and not r["fetch_error"]]
    n_pop = len(pop)
    n_not = sum(bool(NOT_SCHOLARSHIP.search(r["title"])) for r in pop)
    pop = [r for r in pop if not NOT_SCHOLARSHIP.search(r["title"])]
    n_dev = sum(bool(DEV6.search(r["title"])) for r in pop)
    pop = [r for r in pop if not DEV6.search(r["title"])]

    rng = random.Random(SEED)
    series = defaultdict(list)
    for r in pop:
        series[series_key(r["title"])].append(r)
    reps = [rng.choice(v) for _, v in sorted(series.items())]

    by_type = defaultdict(list)
    rows = {}
    for r in reps:
        case = r["article_id"]
        t, why = guess_type(case, idx.get(case, {}))
        t = confirmed.get(case, t)
        tags, n_cond = tags_of(r, case)
        rows[case] = {"article_id": case, "date": r["date"], "title": r["title"], "url": r["url"],
                      "auto_type": t, "type_reason": why, "tags": " / ".join(tags), "n_conditions": n_cond,
                      "series_size": len(series[series_key(r["title"])])}
        by_type[t].append(case)
    for t in by_type:
        by_type[t].sort()
        rng.shuffle(by_type[t])

    def bg(c):
        t = series_key(rows[c]["title"])
        return {t[i:i + 2] for i in range(len(t) - 1)}

    def similar(c, chosen):  # same scholarship under a renamed foundation or a "RE:" repost
        a = bg(c)
        return any(len(a & bg(d)) / max(1, min(len(a), len(bg(d)))) >= 0.6 for d in chosen)

    order, replaced = [], []  # order: (case, level size)
    for li, size in enumerate((20, 30, 40)):
        for t in TYPES:
            have = sum(1 for c, _ in order if rows[c]["auto_type"] == t)
            for c in by_type[t]:
                if have >= QUOTA[t][li]:
                    break
                if c in {x for x, _ in order} or similar(c, [x for x, _ in order]):
                    continue
                order.append((c, size))
                have += 1
        # a type with too few scholarships (HWPX·DOCX) is topped up from the largest pool
        for c in by_type["여러 자료 혼합"]:
            if len(order) >= size:
                break
            if c not in {x for x, _ in order} and not similar(c, [x for x, _ in order]):
                order.append((c, size))
        # 4.2 step 6: fill tag minimums by swapping within the same type at this level, and record it
        for tag, m30 in TAG_MIN30.items():
            need = round(m30 * size / 30)
            while sum(tag in rows[c]["tags"] for c, _ in order) < need:
                chosen = [x for x, _ in order]
                swap = None
                for t in TYPES:
                    pool = [c for c in by_type[t] if c not in chosen and tag in rows[c]["tags"]
                            and not similar(c, chosen)]
                    rare = [k for k in TAG_MIN30 if sum(k in rows[x]["tags"] for x in chosen)
                            <= round(TAG_MIN30[k] * size / 30)]
                    outs = [c for c, s in order if s == size and rows[c]["auto_type"] == t
                            and not any(k in rows[c]["tags"] for k in rare)]
                    if pool and outs:
                        out = min(outs, key=lambda c: len(rows[c]["tags"]))
                        swap = (out, pool[0])
                        break
                if not swap:
                    break
                out, inn = swap
                order[[x for x, _ in order].index(out)] = (inn, size)
                replaced.append((size, out, inn, tag))
    chosen_all = {x for x, _ in order}
    reserve = []
    for t in TYPES:
        reserve += [(c, "예비") for c in [c for c in by_type[t] if c not in chosen_all
                                          and not similar(c, list(chosen_all))][:3]]

    fields = ["order", "set", "article_id", "date", "title", "url", "auto_type", "confirmed_type",
              "type_reason", "tags", "n_conditions", "series_size", "replaced_by", "note"]
    with open(out_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for i, (c, s) in enumerate(order + reserve, 1):
            rep = [r for r in replaced if r[2] == c]
            w.writerow({**rows[c], "order": i, "set": f"set{s}" if s != "예비" else s,
                        "confirmed_type": confirmed.get(c, ""),
                        "replaced_by": "", "note": (f"교체 투입: {rep[0][1]} 대신, 태그 '{rep[0][3]}' 보충 (set{rep[0][0]})"
                                                    if rep else "")})

    print(f"신청형 {n_pop}건 → 공모전·홍보대사 등 제외 {n_not}건 → 개발용 6건과 같은 장학금 제외 {n_dev}건 → 장학금 단위 {len(reps)}개 (seed {SEED})")
    print("정보 위치 유형(자동 추정) 분포:", {t: len(by_type[t]) for t in TYPES})
    for size in (20, 30, 40):
        chosen = [c for c, s in order if s <= size]
        cnt = Counter(t for c in chosen for t in rows[c]["tags"].split(" / ") if t)
        short = {t: f"{cnt[t]}/{round(m * size / 30)}" for t, m in TAG_MIN30.items() if cnt[t] < round(m * size / 30)}
        types = Counter(rows[c]["auto_type"] for c in chosen)
        print(f"set{size}: {len(chosen)}건, 유형 {dict(types)}")
        print(f"   태그 {dict(cnt)}")
        print(f"   태그 부족: {short or '없음'}")
    for size, out, inn, tag in replaced:
        print(f"교체 (set{size}, 태그 '{tag}'): {out} → {inn}")
    print(f"→ {out_path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
