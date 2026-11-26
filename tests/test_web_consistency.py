"""웹 화면 일치 테스트: 학생이 보는 두 곳(상세 페이지 위 판정 칸, 아래 체크리스트)이 엔진 판정과 같은 말을 하는지.

  python -m unittest discover tests

특강 "출력 자료": 예약 한 건은 학생 화면·직원 화면·매장 기록이 하나의 번호로 같은 사실을 보여야 한다.
여기서는 공고 한 건의 판정이 판정 칸과 체크리스트에서 서로 다르게 보이면 실패한다 (11/26 수정 전: 310건 어긋남).
"""
import json
import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "web"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import server as S  # noqa: E402  (server가 code/engine의 rule_engine을 불러온다)
from test_rule_engine import TAKE_ONE  # noqa: E402

R = S.R


def store_without_data(today=date(2026, 9, 1)):
    st = S.Store.__new__(S.Store)
    st.today, st.today_set, st.notices = today, False, {}
    return st


def notice(facts, groups=()):
    result = dict(facts=[f for f, _ in facts], groups=[dict(id=g, logic=l, parent="") for g, l in groups])
    conditions = [dict(c, fact_index=i) for i, (_, cs) in enumerate(facts) for c in cs]
    return dict(id="T1", title="가상 공고", deadline="", campus_tag="", result=result,
                structured=dict(conditions=conditions))


class TakeOneOnScreen(unittest.TestCase):
    def test_unchosen_option_is_not_shown_as_unmet(self):
        """택1 "평점 3.0 이상 또는 장애", 학생: 평점 2.8 + 장애.
        기대: 판정 칸 "맞지 않는 조건" 없음, 체크리스트에서 평점 줄은 '내 정보와 맞지 않음'(F)이 아님 (11/25 팀 피드백)."""
        st, n = store_without_data(), notice(TAKE_ONE, groups=[("g1", "any")])
        prof = {"직전평점": 2.8, "만점": 4.5, "특수사정": ["장애"], "특수사정_확인": True}
        v = st.judge(n, prof)
        self.assertEqual((v["status"], v["reasons"]), ("추천", []))
        st.notices = {"T1": dict(n, url="", posted="")}
        S.to_profile, saved = (lambda x: x), S.to_profile
        try:
            d = st.detail("T1", prof)
        finally:
            S.to_profile = saved
        autos = {it["text"]: it["auto"] for s in d["sections"] for it in s["items"]}
        self.assertNotEqual(autos["직전학기 평점 3.0 이상"], R.F)
        self.assertEqual(autos["장애 학생"], R.T)


class DemoDataAgrees(unittest.TestCase):
    """데모 공고 전체 × 가상 학생 15명 (evaluation/personas.json)에 대해 두 가지를 검사한다.
    1. 체크리스트가 "자동 체크"(충족)로 보이는 문장을 엔진이 모름·불충족으로 판정하지 않는다.
    2. 판정 칸의 "맞지 않는 조건" 문장은 체크리스트에서 "내 정보와 맞지 않음"(F)이거나,
       대상 한정 조건이라 "모름"([대상] 태그)이다."""

    @classmethod
    def setUpClass(cls):
        cls.store = S.Store(str(ROOT / "evaluation/demo50_sources.csv"), str(ROOT / "evaluation/rules/demo50-haiku"),
                            date(2000, 1, 1))
        cls.personas = [{k: v for k, v in p.items() if k not in ("id", "설명", "answers")}
                        for p in json.loads((ROOT / "evaluation/personas.json").read_text(encoding="utf-8"))]

    def test_detail_matches_verdict(self):
        if not self.store.notices:
            self.skipTest("데모 데이터 없음")
        S.to_profile, saved = (lambda x: x), S.to_profile        # 엔진 프로필을 그대로 상세 화면에 넣는다
        bad = []
        try:
            for prof in self.personas:
                for nid, n in self.store.notices.items():
                    fv = R.evaluate(n["result"], n["structured"], prof, {}, date.min)["fact_values"]
                    engine = {}
                    for i, v in fv.items():
                        engine.setdefault(S.clean(n["result"]["facts"][i].get("raw")), set()).add(v)
                    items = {it["text"]: it for s in self.store.detail(nid, prof)["sections"] for it in s["items"]}
                    for text, it in items.items():
                        if it["auto"] == R.T and engine.get(text, {R.T}) != {R.T}:
                            bad.append(("자동 체크인데 엔진은 " + "/".join(sorted(engine[text])), nid, text[:40]))
                    for text in self.store.judge(n, prof)["reasons"]:
                        it = items.get(text)
                        if not it or not (it["auto"] == R.F or (it["auto"] == R.U and it["scope"])):
                            bad.append(("판정 칸 이유인데 체크리스트는 " + (it["auto"] or "빈칸" if it else "없음"),
                                        nid, text[:40]))
        finally:
            S.to_profile = saved
        self.assertEqual(bad[:5], [], f"어긋난 곳 {len(bad)}건")


if __name__ == "__main__":
    unittest.main()
