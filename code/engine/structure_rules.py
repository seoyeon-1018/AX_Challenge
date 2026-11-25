"""Turn extracted condition sentences into computable conditions for the rule engine (design step ①).

  .venv/bin/python code/engine/structure_rules.py run --model haiku --tag D-medium-eval --cases-file evaluation/judged10_cases.txt --out-tag s1 --budget 20 [--dry-run]
  .venv/bin/python code/engine/structure_rules.py check --out-tag s1-haiku     # compare with the locked gold rules of the judged notices

Input : the latest result.json of an extraction tag (corpus/<id>/outputs_v2/<tag>/...), only the facts the engine
        needs (eligibility, exclusions, application_period, internal_deadline) plus the groups.
Output: evaluation/rules/<out-tag>/<id>.json  {"case", "source_tag", "model", "conditions": [...], "notes": [...]}
        Each condition points back to a fact (fact_index), so the extraction's group/scope relations stay usable.
Attribute vocabulary follows evaluation/INPUT_ITEMS.md (confirmed 2026-11-25). Streaming calls; spend goes to
logs/api_spend.jsonl like the extraction runs.
"""
import argparse
import csv
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "extract"))  # pipeline, extract_v2
import extract_v2 as X  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]  # repo root (code/<dir>/this.py)
OUT = ROOT / "evaluation" / "rules"
MODELS = {"haiku": "claude-haiku-5-5", "opus": "claude-opus-5-5", "sonnet": "claude-sonnet-5-5"}
FIELDS = ("eligibility", "exclusions", "application_period", "internal_deadline")

ATTRS = (
    # required inputs
    "학적", "학년", "이수학기", "잔여학기", "학제", "성적_직전평점", "성적_전체평점", "성적_직전백분위", "성적_전체백분위",
    "소득구간", "국적", "거주지", "캠퍼스",
    # recommended inputs
    "이수학점_직전", "출신고교_소재지", "학과",
    # special circumstances (checkbox)
    "특수사정",
    # asked only when needed
    "나이", "수혜이력", "어학", "기타",
    # deadlines
    "마감",
)


class Condition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fact_index: int
    kind: Literal["자격", "제외", "마감"]
    attr: Literal[ATTRS]
    op: Literal["=", "!=", ">=", "<=", ">", "<", "in", "not_in", "is_true"]
    values: list[str]
    subject: Literal["본인", "보호자", "가족", "해당없음"]
    basis: str
    alt_set: str
    question: str


class Structured(BaseModel):
    model_config = ConfigDict(extra="forbid")
    conditions: list[Condition]
    notes: list[str]


SCHEMA = Structured.model_json_schema()

SYSTEM = """너는 장학금 공지에서 이미 추출된 조건 문장을, 학생 정보로 계산할 수 있는 조건으로 바꾼다.
입력은 facts(번호, field, raw, quote, group, scope)와 groups(묶음 관계)다. 원문에 없는 조건을 만들지 않는다.

[출력 규칙]
- 조건 하나 = 비교 하나. 한 fact에 조건이 여러 개면 여러 개로 나누고 같은 fact_index를 쓴다.
- 한 fact 안에서 "A 또는 B"이면 두 조건에 같은 alt_set 값(예: "a1")을 준다. 그 밖에는 alt_set을 ""로 둔다.
  fact 사이의 관계(그리고/또는/대상별)는 입력의 group으로 이미 표현되어 있으니 다시 만들지 않는다.
- kind: eligibility는 "자격", exclusions는 "제외"(해당하면 제외되는 조건 그대로 적는다), 기간·마감은 "마감".
- 조건이 아닌 설명·안내 문장, 서류 안내, 선발 배점은 조건으로 만들지 않고 notes에 이유를 적는다.
- 숫자·날짜는 원문 그대로. 확실하지 않은 값을 추측하지 않는다.

[attr와 values]
- 학적: 재학, 휴학, 휴학예정, 복학예정, 초과학기, 졸업유예, 수료, 졸업예정, 신입생, 편입생, 대학원생 중에서.
  예: "재학생" → 학적 = [재학]. "휴학생 제외"(제외) → 학적 in [휴학]. "신·편입생 제외" → 학적 in [신입생, 편입생].
- 학년: 숫자 또는 "최종", "최종-1". 이수학기·잔여학기: 숫자. 학제: 2~6 (예: 5년제 → 5).
- 성적_직전평점·성적_전체평점: 평점 숫자, basis에 만점("4.5 만점")을 적는다. B+, C0 같은 학점은 values에 그대로.
  성적_직전백분위·성적_전체백분위: 100점 기준 점수("평균 80점", "백분위 87점").
- 소득구간: 학자금 지원구간 숫자. "중위소득 100%"처럼 구간이 아닌 소득 기준은 attr 기타로 두고 question을 쓴다.
- 국적: 대한민국, 외국, 복수국적. 캠퍼스: 글로벌, 메디컬.
- 거주지: values는 지역("대구 달서구", "전북"), subject는 본인/보호자/가족, basis에 기간·기준일("3년 이상 계속, 공고일 2026-03-24 기준").
- 출신고교_소재지: 지역. 학과: 학과·단과대학·계열 이름 목록. 이수학점_직전: 숫자.
- 특수사정: 기초수급, 차상위, 한부모, 장애, 다문화, 보훈, 다자녀, 재난, 가계곤란, 북한이탈 중에서.
- 나이: 만 나이 숫자. 수혜이력·어학·기타: op는 is_true, question에 학생에게 물을 예/아니오 질문을 쓴다
  (예: "2026-2학기에 다른 장학금으로 등록금 전액을 받나요?"). 다른 attr는 question을 ""로 둔다.
- 마감: values에 "YYYY-MM-DD HH:MM"(시각이 없으면 "YYYY-MM-DD"), basis에 학교 내부/재단·기관/합격 후 절차 중 하나와 제출처.
- subject는 거주지·출신고교 외에는 "해당없음"(가족 조건이면 "가족"/"보호자").
"""


def facts_payload(result):
    facts = [dict(i=i, field=f["field"], raw=f["raw"], quote=f["quote"][:200], group=f.get("group", ""),
                  scope=f.get("scope", "")) for i, f in enumerate(result["facts"]) if f["field"] in FIELDS]
    groups = [dict(id=g["id"], logic=g.get("logic", ""), parent=g.get("parent", ""), scope=g.get("scope", ""))
              for g in result.get("groups", [])]
    return {"facts": facts, "groups": groups}


def latest(case, tag):
    for root in ("corpus", "cases"):
        runs = sorted((ROOT / root / case / "outputs_v2" / tag).glob("*/result.json"))
        if runs:
            return json.loads(runs[-1].read_text(encoding="utf-8"))
    return None


def cmd_run(a):
    model = MODELS[a.model]
    if a.sources:
        srcs = list(csv.DictReader(open(a.sources, encoding="utf-8")))
    else:
        srcs = [dict(case=c, root="", dir=c, tag=a.tag) for c in X.read_cases_file(a.cases_file)]
    client = X.claude_client()
    out_dir = OUT / f"{a.out_tag}-{a.model}"
    out_dir.mkdir(parents=True, exist_ok=True)
    reqs = []
    for src in srcs:
        c = src["case"]
        if (out_dir / f"{c}.json").exists() and not a.force:
            continue
        if src["root"]:
            runs = sorted((ROOT / src["root"] / src["dir"] / "outputs_v2" / src["tag"]).glob("*/result.json"))
            r = json.loads(runs[-1].read_text(encoding="utf-8")) if runs else None
        else:
            r = latest(c, src["tag"])
        if r is None:
            print(f"  {c}: no {src['tag']} result, skipped")
            continue
        content = json.dumps(facts_payload(r), ensure_ascii=False)
        reqs.append((c, content))
    if a.dry_run:
        n_in = sum(client.messages.count_tokens(model=model, system=SYSTEM, messages=[{"role": "user", "content": t}],
                                                output_config={"format": {"type": "json_schema", "schema": SCHEMA}}
                                                ).input_tokens for _, t in reqs)
        est = X.request_cost(model, {"input_tokens": n_in, "output_tokens": a.est_output_tokens * len(reqs)})
        print(f"DRY RUN {model}: {len(reqs)} notices, {n_in} input tokens, est ${est:.3f} "
              f"(output {a.est_output_tokens}/notice, standard price)")
        return
    for c, content in reqs:
        if X.spent() > a.budget:
            print(f"Budget stop before {c}: ledger ${X.spent():.2f} > ${a.budget:.2f}")
            break
        t0 = time.monotonic()
        with client.messages.stream(model=model, max_tokens=a.max_tokens, system=SYSTEM,
                                    messages=[{"role": "user", "content": content}],
                                    output_config={"effort": a.effort,
                                                   "format": {"type": "json_schema", "schema": SCHEMA}}) as s:
            msg = s.get_final_message()
        usage = X.usage_dict(msg.usage)
        cost = X.request_cost(model, usage)
        X.record_spend({"at": datetime.now(timezone.utc).isoformat(), "case": c, "config": f"structure-{a.model}",
                        "request_id": "structure", "model": model, "usage": usage, "cost_usd": round(cost, 6)})
        text = "".join(b.text for b in msg.content if b.type == "text")
        data = json.loads(text) if msg.stop_reason == "end_turn" else {"conditions": [], "notes": [f"stop {msg.stop_reason}"]}
        (out_dir / f"{c}.json").write_text(json.dumps(
            {"case": c, "source_tag": next(x["tag"] for x in srcs if x["case"] == c), "model": model, "stop_reason": msg.stop_reason, **data},
            ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"  {c}: {len(data['conditions'])} conditions, ${cost:.4f}, {time.monotonic() - t0:.0f}s", flush=True)
    print(f"ledger ${X.spent():.4f}")


NUM = re.compile(r"\d+(?:\.\d+)?")
GOLD_TO_ATTR = {"학적": {"학적"}, "학년·학기": {"학년", "이수학기", "잔여학기", "학제"},
                "성적": {"성적_직전평점", "성적_전체평점", "성적_직전백분위", "성적_전체백분위"},
                "소득": {"소득구간", "기타"}, "거주": {"거주지"}, "출신지역": {"출신고교_소재지"},
                "국적": {"국적"}, "캠퍼스": {"캠퍼스"}, "특수사정": {"특수사정"}, "마감": {"마감"},
                "이수학점": {"이수학점_직전"}, "전공": {"학과"}, "나이": {"나이"}, "수혜이력": {"수혜이력", "기타"},
                "기타": {"기타", "수혜이력", "어학"}}


def cmd_check(a):
    """Per locked gold tier-1 row: is there a structured condition with a matching attribute and the same numbers?"""
    gdir = ROOT / "evaluation" / "skeleton" / "gold"
    rows, summary = [], {"auto_match": 0, "attr_only": 0, "missing": 0}
    for p in sorted((OUT / a.out_tag).glob("*.json")):
        s = json.loads(p.read_text(encoding="utf-8"))
        gold = gdir / f"{s['case']}_gold.csv"
        if not gold.exists():
            continue
        for g in csv.DictReader(open(gold, encoding="utf-8-sig")):
            if not (g["tier"] == "1" or (g["tier"] == "2" and g["filter_attr"] in {"이수학점", "전공", "출신지역", "나이"})):
                continue  # tier 1 as redefined 2026-11-25
            want = GOLD_TO_ATTR.get(g["filter_attr"], {"기타"})
            cands = [c for c in s["conditions"] if c["attr"] in want]
            gnums = set(NUM.findall(g["rule"].split("(")[0])) - {"0"}
            ok = [c for c in cands if gnums <= set(NUM.findall(" ".join(c["values"]) + " " + c["basis"]))]
            status = "auto_match" if ok else ("attr_only" if cands else "missing")
            summary[status] += 1
            rows.append(dict(case=s["case"], gold_id=g["gold_id"], filter_attr=g["filter_attr"], gold_rule=g["rule"],
                             status=status, structured="; ".join(
                                 f"{c['attr']} {c['op']} {c['values']} [{c['basis']}]" for c in (ok or cands)[:3])))
    out = OUT / a.out_tag / "_check.csv"
    with open(out, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(summary, "→", out.relative_to(ROOT))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--model", choices=sorted(MODELS), required=True)
    r.add_argument("--tag", help="extraction tag to structure, e.g. D-medium-eval (with --cases-file)")
    r.add_argument("--cases-file")
    r.add_argument("--sources", help="CSV case,root,dir,tag (mixed extraction sources, e.g. demo50_sources.csv)")
    r.add_argument("--force", action="store_true", help="redo notices that already have an output")
    r.add_argument("--out-tag", required=True)
    r.add_argument("--effort", default="medium", choices=["low", "medium", "high"])
    r.add_argument("--max-tokens", type=int, default=32000)
    r.add_argument("--budget", type=float, required=True)
    r.add_argument("--est-output-tokens", type=int, default=3000)
    r.add_argument("--dry-run", action="store_true")
    c = sub.add_parser("check")
    c.add_argument("--out-tag", required=True)
    a = ap.parse_args()
    {"run": cmd_run, "check": cmd_check}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
