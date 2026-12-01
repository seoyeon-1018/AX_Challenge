"""입력 항목별 기여도: 이 정보를 판정(자격·제외)에 쓰는 공고 비율 (표준 라이브러리만, 읽기 전용).

  python analysis/field_contribution.py                  # 서비스 데이터(48건)로 계산
  python analysis/field_contribution.py --sources <csv> --rules <폴더>

결과: field_contribution.csv, field_contribution.md (--out-dir, 기본 analysis/). 실행할 때마다 새로 계산한다.
문서에는 가상 학생(--personas)이 기존 필수 / 새 필수 항목만 채웠을 때 '확인 필요' 없이 판정되는 공고 수도 넣는다.

기준 (2026-12-01 고정)
  모집단 N  --sources 공고 중 자격·제외 조건이 1개 이상 추출된 공고 (마감 포함, 공고번호로 중복 제거)
  기여도    그 단위의 자격·제외 조건이 있는 공고 수 / N × 100   (마감 조건은 세지 않음)
  비중      그 단위의 공고 수 / 분류 대상 단위의 공고 수 합 × 100   (특수 사정은 비중을 내지 않음)
  분류      기여도 30% 이상 필수, 미만 권장. 25~35%는 경계로 표시 (분류는 기준대로)
참고 열 (CSV에만): --extra-sources의 평가용 공고를 더한 모집단, --today 기준 진행 중 공고.
"""
import argparse
import csv
import json
import re
import sys
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "web"))
import server as S  # noqa: E402  (폼 → 엔진 값 표기, 진행 중 공고 판단을 서비스와 똑같이 쓴다)

R = S.R

THRESHOLD, BORDER_LOW, BORDER_HIGH = 30, 25, 35
REQUIRED, OPTIONAL, SPECIAL_TIER = "필수", "권장", "특수 사정"
UNKNOWN = "[확인 필요]"
AI_NOTE = "Claude(Anthropic)로 분석 스크립트 작성·UI 수정 보조"

# 단위: (화면 이름, 개편 전 구역, [(조건 키, 해당 값 | None=값과 무관)], INPUT_ITEMS.md의 항목 이름 | None, 묶음 값인지)
# 순서는 개편 전 화면 순서 (기여도가 같으면 이 순서를 유지한다)
UNITS = [
    ("학적 상태", REQUIRED, [("학적", ["재학", "휴학", "초과학기", "졸업유예", "수료", "졸업예정"])], "학적 상태", True),
    ("다음 학기 예정", REQUIRED, [("학적", ["휴학예정", "복학예정"])], None, False),
    ("입학 구분", REQUIRED, [("학적", ["신입생", "편입생"])], None, False),
    ("과정", REQUIRED, [("학적", ["대학원생"])], None, False),
    ("현재 학년", REQUIRED, [("학년", None)], "학년·이수 학기", True),
    ("마친 학기 수·학제", REQUIRED, [("이수학기", None), ("잔여학기", None), ("학제", None)], "학년·이수 학기", True),
    ("직전 학기 성적", REQUIRED, [("성적_직전평점", None), ("성적_직전백분위", None)], "성적", True),
    ("전체 성적", REQUIRED, [("성적_전체평점", None), ("성적_전체백분위", None)], "성적", True),
    ("학자금 지원구간", REQUIRED, [("소득구간", None)], "소득구간", False),
    ("국적", REQUIRED, [("국적", None)], "국적", False),
    ("캠퍼스", REQUIRED, [("캠퍼스", None)], "캠퍼스", False),
    ("거주지", REQUIRED, [("거주지", None)], "거주지", False),
    ("직전 학기 이수학점", OPTIONAL, [("이수학점_직전", None)], "직전 학기 이수학점", False),
    ("출신 고교 소재지", OPTIONAL, [("출신고교_소재지", None)], "출신 고교 소재지", False),
    ("학과·단과대학", OPTIONAL, [("학과", None)], "학과 (전공 계열)", False),
]
# 특수 사정 체크박스 → INPUT_ITEMS.md 본문에서 값을 찾을 때 쓰는 이름 (본문에 없으면 [확인 필요])
SPECIAL_DOC_NAME = {"기초생활수급": "기초수급", "한부모": "한부모"}
# 입력 칸이 없는 조건 → 지금 처리 방식 (이번에는 손대지 않고 다음 개선 후보로 남긴다)
NO_INPUT = {
    "기타": "상세 화면에서 예/아니오로 답함",
    "수혜이력": "상세 화면에서 예/아니오로 답함",
    "나이": "입력 칸도 예/아니오 버튼도 없음 (항상 모름)",
    "어학": "상세 화면에서 예/아니오로 답함",
}
MISSING_STATUS = "졸업예정"        # 학적 조건 값에는 있으나 '현재 상태' 선택지에 없음 (집계는 학적 상태에 포함)
# 단위 → 엔진 프로필 키 (가상 학생에게서 그 칸의 값만 남길 때 쓴다)
PROFILE_KEYS = {
    "학적 상태": ["학적"], "다음 학기 예정": ["예정"], "입학 구분": ["입학구분"], "과정": ["과정"], "현재 학년": ["학년"],
    "마친 학기 수·학제": ["이수학기", "학제"], "직전 학기 성적": ["직전평점", "직전백분위", "만점"],
    "전체 성적": ["전체평점", "전체백분위", "만점"], "학자금 지원구간": ["소득구간"], "국적": ["국적", "복수국적"],
    "캠퍼스": ["캠퍼스"], "거주지": ["거주지"], "직전 학기 이수학점": ["이수학점_직전"],
    "출신 고교 소재지": ["출신고교_소재지"], "학과·단과대학": ["학과", "단과대학"],
}
SPECIAL_KEYS = ["특수사정", "특수사정_확인"]
FORM_DEFAULTS = {"학제": 4, "만점": 4.5}      # 화면에 빈 선택지가 없어 기본값이 늘 전달되는 칸


def load(sources, rules):
    """공고번호 → (추출 결과, 구조화 조건). 목록에 있는데 못 읽은 공고, 목록에서 겹친 번호도 돌려준다."""
    with open(sources, encoding="utf-8") as fh:
        listed = [row["case"] for row in csv.DictReader(fh)]
    notices = {}
    for case, result, structured in R.load(sources, rules):
        notices.setdefault(case, (result, structured))
    unread = sorted(set(listed) - set(notices))
    return notices, unread, len(listed) - len(set(listed))


def eligibility(structured):
    return [c for c in structured["conditions"] if c["kind"] != "마감"]


def check_mapping(notices):
    """매핑에 없는 조건 키·값이 있으면 멈춘다 (데이터가 바뀌었을 때 조용히 빠뜨리지 않게)."""
    mapped = {}
    for _, _, keys, _, _ in UNITS:
        for attr, values in keys:
            mapped.setdefault(attr, set()).update(values or ["*"])
    special = {v for vs in S.SPECIAL.values() for v in vs}
    bad = set()
    for case, (_, structured) in notices.items():
        for c in eligibility(structured):
            attr = c["attr"]
            if c["kind"] not in ("자격", "제외"):
                bad.add((case, "kind", c["kind"]))
            if attr in NO_INPUT:
                continue
            if attr == "특수사정":
                bad |= {(case, attr, v) for v in c["values"] if v not in special}
            elif attr not in mapped:
                bad.add((case, attr, ""))
            elif "*" not in mapped[attr]:
                bad |= {(case, attr, v) for v in c["values"] if v not in mapped[attr]}
                if not c["values"]:
                    bad.add((case, attr, "(값 없음)"))
    if bad:
        raise SystemExit("매핑에 없는 조건이 있습니다. UNITS를 확인하세요:\n" +
                         "\n".join(f"  {b}" for b in sorted(bad)))


def matches(cond, keys):
    return any(cond["attr"] == attr and (values is None or set(cond["values"]) & set(values)) for attr, values in keys)


def count(population, keys):
    """조건이 있는 공고번호 집합: 전체, 자격 조건, 제외 조건 (한 공고가 자격·제외에 모두 들 수 있다)."""
    sets = {"all": set(), "자격": set(), "제외": set()}
    for case, (_, structured) in population.items():
        for c in eligibility(structured):
            if matches(c, keys):
                sets["all"].add(case)
                sets[c["kind"]].add(case)
    return sets


def rounded(k, n, digits="0.1"):
    return str((Decimal(k) * 100 / Decimal(n)).quantize(Decimal(digits), rounding=ROUND_HALF_UP)) if n else ""


def keys_text(keys):
    return "; ".join(attr + (f"[{'|'.join(values)}]" if values else "") for attr, values in keys)


def prior_values(path):
    """INPUT_ITEMS.md에 적힌 기존 언급 비율(411건)을 그대로 읽는다. 새로 계산하지 않는다."""
    text = Path(path).read_text(encoding="utf-8")
    table = dict(re.findall(r"^\|\s*([^|]+?)\s*\|\s*(\d+)%\s*\|", text, re.M))
    inline = {name: m.group(1) for name in SPECIAL_DOC_NAME.values()
              for m in [re.search(re.escape(name) + r"\s*(\d+)%", text)] if m}
    return table, inline


def build_rows(population, ref_all, ref_open, prior):
    table, inline = prior
    specs = [(name, tier, keys, table.get(item, UNKNOWN) if item else UNKNOWN,
              (f"묶음 값: 문서 항목 '{item}'" if combined else f"문서 항목 '{item}'") if item in table
              else "문서에 이 단위의 값 없음")
             for name, tier, keys, item, combined in UNITS]
    specs.append(("특수 사정(전체)", SPECIAL_TIER, [("특수사정", None)], UNKNOWN, "문서에 묶음 값 없음"))
    for label, values in S.SPECIAL.items():
        item = SPECIAL_DOC_NAME.get(label)
        specs.append((f"특수 사정: {label}", SPECIAL_TIER, [("특수사정", values)], inline.get(item, UNKNOWN),
                      f"문서 본문 '{item}'" if item in inline else "문서에 이 항목의 값 없음"))

    n, n_ref, n_open = len(population), len(ref_all), len(ref_open)
    share_total = sum(len(count(population, keys)["all"]) for _, tier, keys, _, _ in specs if tier != SPECIAL_TIER)
    rows = []
    for name, tier, keys, mention, note in specs:
        got = count(population, keys)
        k = len(got["all"])
        special = tier == SPECIAL_TIER
        new = tier if special else (REQUIRED if k * 100 >= THRESHOLD * n else OPTIONAL)
        k_ref, k_open = len(count(ref_all, keys)["all"]), len(count(ref_open, keys)["all"])
        rows.append({
            "unit": name, "current_tier": tier, "new_tier": new, "notice_count": k,
            "coverage_pct": rounded(k, n), "share_pct": "" if special else rounded(k, share_total),
            "condition_keys": keys_text(keys),
            "borderline": "Y" if not special and BORDER_LOW * n <= k * 100 <= BORDER_HIGH * n else "",
            "badge_pct": rounded(k, n, "1"),
            "eligibility_notice_count": len(got["자격"]), "exclusion_notice_count": len(got["제외"]),
            "population_n": n,
            "ref_with_eval_n": n_ref, "ref_with_eval_notice_count": k_ref,
            "ref_with_eval_coverage_pct": rounded(k_ref, n_ref),
            "ref_open_n": n_open, "ref_open_notice_count": k_open, "ref_open_coverage_pct": rounded(k_open, n_open),
            "prior_mention_pct_411": mention, "prior_mention_note": note,
        })
    # 분류 대상 단위(기여도 내림차순) → 특수 사정 전체 → 특수 사정 항목(기여도 내림차순). 같으면 화면 순서.
    order = lambda r: (r["current_tier"] == SPECIAL_TIER, r["unit"].startswith("특수 사정: "), -r["notice_count"])
    return sorted(rows, key=order), share_total


def gaps(population):
    """입력 칸이 없는 조건: (이름, 공고 수, 지금 처리 방식)."""
    out = []
    for attr, how in NO_INPUT.items():
        got = count(population, [(attr, None)])["all"]
        silent = sum(1 for _, s in population.values() for c in eligibility(s)
                     if c["attr"] == attr and not (c.get("question") or "").strip())
        if silent and "예/아니오" in how and attr != "나이":
            how += f" (질문 문장이 없는 조건 {silent}개는 답할 수 없음)"
        out.append((attr, len(got), how))
    out.sort(key=lambda g: -g[1])
    got = count(population, [("학적", [MISSING_STATUS])])["all"]
    out.append((f"학적 값 '{MISSING_STATUS}'", len(got), "'현재 상태' 선택지에 없음"))
    return out


def judged(population, profile):
    """'확인 필요' 없이 판정되는 공고 수: (추천, 제외). 마감은 보지 않고, 예/아니오 질문에는 답하지 않는다."""
    status = [R.evaluate(result, structured, profile, {}, date.min)["status"] for result, structured in population.values()]
    return status.count("추천"), status.count("제외")


def compare_required(population, personas, old, new):
    """가상 학생마다 (기존 필수만, 새 필수만, 모든 칸)을 채웠을 때의 판정 수."""
    sets = [[k for u in names for k in PROFILE_KEYS[u]] for names in (old, new, list(PROFILE_KEYS))]
    sets[2] += SPECIAL_KEYS
    return [(p["id"], p.get("설명", ""),
             [judged(population, {**FORM_DEFAULTS, **{k: p[k] for k in keys if k in p}}) for keys in sets])
            for p in personas]


def comparison_lines(info):
    got, old, new = info["comparison"], info["old_required"], info["new_required"]
    count = len(got)
    mean = lambda col, pick: str((Decimal(sum(pick(r[2][col]) for r in got)) / count)
                                 .quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
    diff = [sum(r[2][1]) - sum(r[2][0]) for r in got]
    lines = [
        "",
        "## 발표용: 필수 항목만 채웠을 때 '확인 필요' 없이 판정되는 공고 수",
        "",
        f"- 가상 학생 {count}명(`{info['personas']}`), 시연 공고 {info['n']}건 전체. 마감 여부는 보지 않았고, "
        "상세 화면의 예/아니오 질문에는 답하지 않았다.",
        f"- (a) 기존 필수 {len(old)}개: {', '.join(old)}",
        f"- (b) 새 필수 {len(new)}개: {', '.join(new)}",
        "- 두 경우 모두 특수 사정은 입력하지 않았다. 화면에서 비울 수 없는 학제(4년제)·만점 기준(4.5)은 채우지 않아도 "
        "기본값이 들어간다. 학생 자료에 없는 값은 빈칸이다.",
        "- '확인 필요' 없이 판정 = 지원 가능(추천) + 조건 불충족(제외).",
        "",
        f"| 학생 {count}명 평균 (공고 {info['n']}건 중) | (a) 기존 필수 {len(old)}개 | (b) 새 필수 {len(new)}개 | 참고: 모든 칸 |",
        "| --- | ---: | ---: | ---: |",
    ]
    for label, pick in [("**'확인 필요' 없이 판정**", sum), ("그중 지원 가능", lambda v: v[0]),
                        ("그중 조건 불충족", lambda v: v[1])]:
        lines.append(f"| {label} | " + " | ".join(mean(col, pick) for col in range(3)) + " |")
    lines += [
        "",
        f"학생별로 (b)가 (a)보다 많음 {sum(d > 0 for d in diff)}명, 같음 {sum(d == 0 for d in diff)}명, "
        f"적음 {sum(d < 0 for d in diff)}명.",
        "",
        "| 학생 | 설명 | (a) 판정 수 (가능 / 불충족) | (b) 판정 수 (가능 / 불충족) | 참고: 모든 칸 |",
        "| --- | --- | ---: | ---: | ---: |",
    ]
    for pid, about, values in got:
        lines.append(f"| {pid} | {about} | " + " | ".join(f"{sum(v)} ({v[0]} / {v[1]})" for v in values) + " |")
    return lines


def move(row):
    if row["current_tier"] == row["new_tier"]:
        return "유지"
    return "올라감" if row["new_tier"] == REQUIRED else "내려감"


def mention_text(row):
    v = row["prior_mention_pct_411"]
    if v == UNKNOWN:
        return v
    return f"{v}%" + (" (묶음)" if row["prior_mention_note"].startswith("묶음") else "")


def markdown(rows, info):
    units = [r for r in rows if r["current_tier"] != SPECIAL_TIER]
    special = [r for r in rows if r["current_tier"] == SPECIAL_TIER]
    n = info["n"]
    lines = [
        "# 입력 항목 기여도",
        "",
        f"- 계산 날짜: {info['date']}",
        f"- 데이터: `{info['sources']}` + `{info['rules']}` (서비스가 판정에 쓰는 데이터, 공지 게시일 {info['posted']})",
        f"- 모집단 **N = {n}건**: 자격·제외 조건이 1개 이상 추출된 공고 (마감 지난 공고 포함, 공고번호로 중복 제거)",
        f"- 제외한 공고: 목록에 있으나 추출 결과·규칙이 없어 못 읽음 {len(info['unread'])}건, 자격·제외 조건이 0개 "
        f"{len(info['empty'])}건, 목록 안 중복 번호 {info['dup']}건",
        f"- 규칙 폴더에는 있으나 서비스 목록에 없어 세지 않은 공고 {len(info['unlisted'])}건"
        + (f" ({', '.join(info['unlisted'])})" if info["unlisted"] else ""),
        "",
        "## 기준 (2026-12-01 고정)",
        "",
        "- **기여도** = 이 정보를 판정(자격·제외)에 쓰는 공고 비율 = 해당 조건이 있는 공고 수 ÷ N × 100. 마감 조건은 세지 않는다.",
        f"- **비중** = 그 단위의 공고 수 ÷ 아래 {len(units)}개 단위 공고 수의 합({info['share_total']}) × 100. "
        f"반올림한 값의 합은 {sum(Decimal(r['share_pct']) for r in units)}%다. 특수 사정은 비중에 넣지 않았다.",
        f"- **분류**: 기여도 {THRESHOLD}% 이상 필수, 미만 권장. {BORDER_LOW}~{BORDER_HIGH}%는 경계로 표시한다.",
        "",
        "## 기여도 (높은 순)",
        "",
        "| 단위 | 기존 → 새 구역 | 변화 | 공고 수 (자격 / 제외) | 기여도 | 비중 | 경계 | 기존 언급 비율 (411건) |",
        "| --- | --- | --- | --- | ---: | ---: | --- | ---: |",
    ]
    for r in units:
        lines.append(
            f"| {r['unit']} | {r['current_tier']} → {r['new_tier']} | {move(r)} | {r['notice_count']} "
            f"({r['eligibility_notice_count']} / {r['exclusion_notice_count']}) | {r['coverage_pct']}% | "
            f"{r['share_pct']}% | {'경계' if r['borderline'] else ''} | {mention_text(r)} |")
    lines += [
        "",
        "기존 언급 비율은 [INPUT_ITEMS.md](../evaluation/INPUT_ITEMS.md)의 값을 그대로 옮긴 것이다 "
        "(최근 2년 신청형 공지 411건, 정규식 집계). 모집단과 세는 방식이 달라 두 열의 차이를 증감으로 읽으면 안 된다. "
        "'(묶음)'은 문서가 여러 정보를 한 항목으로 센 값이다.",
        "",
        "## 특수 사정 (구역 유지)",
        "",
        "| 항목 | 공고 수 (자격 / 제외) | 기여도 | 기존 언급 비율 (411건) |",
        "| --- | --- | ---: | ---: |",
    ]
    for r in special:
        lines.append(
            f"| {r['unit']} | {r['notice_count']} ({r['eligibility_notice_count']} / {r['exclusion_notice_count']}) | "
            f"{r['coverage_pct']}% | {mention_text(r)} |")
    lines += [
        "",
        "## 계산에서 알아 둘 점",
        "",
        "- 한 조건에 두 단위의 값이 섞이면(예: 제외 조건 '휴학·대학원생') 두 단위에 모두 센다. "
        "한 공고에 자격·제외 조건이 모두 있으면 괄호 안 두 수의 합이 공고 수보다 크다.",
        "- 만점 기준(4.5 / 4.3)은 직전 학기·전체 성적이 같이 쓰는 칸이라 따로 세지 않는다.",
        "- '최종 학년' 조건은 학제도 함께 읽지만 현재 학년으로 센다.",
        f"- 캠퍼스는 추출된 판정 조건을 기준으로 센다. 제목의 [글로벌]·[메디컬] 태그({info['tagged']}건)는 목록에서 "
        "'다른 캠퍼스 공고'로 묶는 데만 쓰고 판정을 바꾸지 않아 세지 않았다.",
        "",
        "## 다음 개선 후보: 입력 칸이 없는 조건",
        "",
        "이번 개편에서는 바꾸지 않는다.",
        "",
        "| 조건 | 공고 수 | 비율 | 지금 처리 |",
        "| --- | ---: | ---: | --- |",
    ]
    for name, k, how in info["gaps"]:
        lines.append(f"| {name} | {k} | {rounded(k, n)}% | {how} |")
    lines += comparison_lines(info)
    lines += ["", "---", "", f"AI 도구 사용: {AI_NOTE}", ""]
    return "\n".join(lines)


def relative(path):
    p = Path(path).resolve()
    return p.relative_to(ROOT).as_posix() if p.is_relative_to(ROOT) else p.as_posix()


def main():
    ap = argparse.ArgumentParser(description="입력 항목별 기여도 계산")
    ap.add_argument("--sources", default=str(ROOT / "evaluation/demo50_sources.csv"), help="모집단 공고 목록 CSV")
    ap.add_argument("--rules", default=str(ROOT / "evaluation/rules/demo50-haiku"), help="구조화 조건 폴더")
    ap.add_argument("--extra-sources", default=str(ROOT / "evaluation/judged10_sources.csv"), help="참고: 평가용 공고 목록")
    ap.add_argument("--extra-rules", default=str(ROOT / "evaluation/rules/s1-haiku"), help="참고: 평가용 조건 폴더")
    ap.add_argument("--today", default="2026-10-01", help="참고: 진행 중 공고 기준일 (render.yaml의 시연 기준일)")
    ap.add_argument("--input-items", default=str(ROOT / "evaluation/INPUT_ITEMS.md"), help="기존 언급 비율 문서")
    ap.add_argument("--personas", default=str(ROOT / "evaluation/personas.json"), help="가상 학생 (엔진 프로필 형식)")
    ap.add_argument("--out-dir", default=str(ROOT / "analysis"))
    a = ap.parse_args()

    loaded, unread, dup = load(a.sources, a.rules)
    extra = load(a.extra_sources, a.extra_rules)[0]
    check_mapping(loaded)
    check_mapping(extra)
    population = {k: v for k, v in loaded.items() if eligibility(v[1])}
    if not population:
        raise SystemExit("자격·제외 조건이 있는 공고가 없습니다. --sources, --rules를 확인하세요.")
    ref_all = {k: v for k, v in {**extra, **population}.items() if eligibility(v[1])}   # 겹치면 서비스 쪽을 쓴다
    store = S.Store(a.sources, a.rules, datetime.strptime(a.today, "%Y-%m-%d").date())
    open_ids = {n["id"] for n in store.open_notices()}
    ref_open = {k: v for k, v in population.items() if k in open_ids}

    rows, share_total = build_rows(population, ref_all, ref_open, prior_values(a.input_items))
    posted = sorted(filter(None, (store.notices[k]["posted"] for k in population if k in store.notices)))
    info = dict(
        date=date.today().isoformat(), sources=relative(a.sources), rules=relative(a.rules), n=len(population),
        posted=f"{posted[0]} ~ {posted[-1]}" if posted else UNKNOWN, unread=unread, dup=dup,
        empty=sorted(set(loaded) - set(population)),
        unlisted=sorted({p.stem for p in Path(a.rules).glob("*.json")} - set(loaded) - set(unread)),
        share_total=share_total, gaps=gaps(population),
        tagged=sum(1 for k in population if store.notices[k]["campus_tag"] in ("글로벌", "메디컬")))
    info["personas"] = relative(a.personas)
    info["old_required"] = [name for name, tier, *_ in UNITS if tier == REQUIRED]
    info["new_required"] = [r["unit"] for r in rows if r["new_tier"] == REQUIRED]
    info["comparison"] = compare_required(population, json.loads(Path(a.personas).read_text(encoding="utf-8")),
                                          info["old_required"], info["new_required"])

    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "field_contribution.csv", "w", encoding="utf-8-sig", newline="") as fh:   # BOM: Excel에서 한글
        w = csv.DictWriter(fh, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    (out / "field_contribution.md").write_text(markdown(rows, info), encoding="utf-8", newline="\n")

    print(f"N = {len(population)} (못 읽음 {len(unread)}, 조건 0개 {len(info['empty'])}), "
          f"참고: {len(ref_all)}건, 진행 중 {len(ref_open)}건")
    for r in rows:
        print(f"  {r['unit']}: {r['notice_count']}건 {r['coverage_pct']}% {r['current_tier']} → {r['new_tier']}"
              f"{' (경계)' if r['borderline'] else ''}")
    print(f"저장: {relative(out / 'field_contribution.csv')}, {relative(out / 'field_contribution.md')}")


if __name__ == "__main__":
    main()
