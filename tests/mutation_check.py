"""일부러 틀린 엔진으로 테스트가 실제로 실패하는지 확인한다 (특강 "실패한 테스트에서 잘못 센 단위를 찾기").

  python tests/mutation_check.py

엔진(code/engine/rule_engine.py)은 건드리지 않는다. 임시 폴더에 사본을 만들고 한 줄씩 틀리게 바꾼 뒤
tests/test_rule_engine.py를 그 사본으로 돌린다. 모든 오류 버전에서 테스트가 실패해야 정상이다.
"잡지 못함"이 나오면 그 규칙을 지키는 테스트가 없다는 뜻이다. 엔진 문장이 바뀌어 "찾을 수 없음"이 나오면 아래 목록을 고친다.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "code" / "engine" / "rule_engine.py"

# (이름, 바꿀 원래 문장, 틀린 문장)
MUTANTS = [
    ("택1 묶음을 AND로 계산", 'return AND(members) if logic == "all" else OR(members)', "return AND(members)"),
    ("목록 조건을 첫 값하고만 비교", 'if op in ("in", "not_in") and len(vals) > 1:', "if False:"),
    ("만점이 달라도 그대로 비교", "if scale and p.get(\"만점\") and scale != p[\"만점\"]:", "if False:"),
    ("경계값 '이상'을 '초과'로", '">=": a >= b', '">=": a > b'),
    ("비운 칸을 '아니오'로", "    if a is None or b is None:\n        return U", "    if a is None or b is None:\n        return F"),
    ("가계곤란도 해당 없음이면 제외", 'if "가계곤란" in vals:', "if False:"),
    ("모르는 제외 조건으로 제외", "if v == F and not is_scoped(facts[i]):", "if v != T and not is_scoped(facts[i]):"),
    ("자격 문장 안의 제외 조건을 뒤집지 않음",
     'return NOT(v) if c["kind"] == "제외" and not is_exclusion_fact else v', "return v"),
    ("대상 한정 조건도 판정에 그대로 사용", "    if not is_scoped(fact):\n        return v", "    if True:\n        return v"),
    ("맞지 않는 조건을 조건 하나 단위로", "if fv[i] == F\n", "if True\n"),
    ("가장 이른 마감 대신 학교 마감 우선", "pick = min(dated, key=lambda d: d[0]) if dated else None",
     'pick = min([d for d in dated if "학교" in d[1].get("basis", "")] or dated, key=lambda d: d[0]) if dated else None'),
    ("기간의 시작 날짜를 마감으로", "if key not in per_fact or d[0] > per_fact[key][0]:",
     "if key not in per_fact or d[0] < per_fact[key][0]:"),
    ("마감 당일을 마감 지남으로", "if due and due.date() < today:", "if due and due.date() <= today:"),
    ("질문에 한 답을 무시", "        return T if answers[q] else F", "        return U"),
    ("입력 칸으로 판정하는 조건에도 답 버튼", "return c[\"attr\"] not in PROFILE_ATTRS and bool(", "return bool("),
]


def run_tests(engine_dir=None):
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    if engine_dir:
        env["SCHOLARFIT_ENGINE_DIR"] = str(engine_dir)
    p = subprocess.run([sys.executable, "-m", "unittest", "tests.test_rule_engine"], cwd=ROOT, env=env,
                       capture_output=True, text=True, encoding="utf-8")
    last = [line for line in p.stderr.splitlines() if line.startswith(("FAILED", "OK"))]
    return p.returncode == 0, (last[-1] if last else p.stderr.strip()[-200:])


def main():
    ok, summary = run_tests()
    print(f"원래 엔진: {'통과' if ok else '실패'} ({summary})")
    if not ok:
        sys.exit("원래 엔진에서 테스트가 실패합니다. 먼저 고치세요.")
    src = ENGINE.read_text(encoding="utf-8")
    missed = 0
    with tempfile.TemporaryDirectory() as tmp:
        for name, old, new in MUTANTS:
            if src.count(old) != 1:
                print(f"  ?  {name}: 엔진에서 원래 문장을 찾을 수 없음 (목록 갱신 필요)")
                missed += 1
                continue
            shutil.rmtree(tmp, ignore_errors=True)
            os.makedirs(tmp, exist_ok=True)
            Path(tmp, "rule_engine.py").write_text(src.replace(old, new), encoding="utf-8")
            ok, summary = run_tests(tmp)
            print(f"  {'놓침' if ok else '잡음'}  {name}: {summary}")
            missed += ok
    print(f"\n오류 버전 {len(MUTANTS)}개 중 테스트가 잡은 것 {len(MUTANTS) - missed}개")
    sys.exit(1 if missed else 0)


if __name__ == "__main__":
    main()
