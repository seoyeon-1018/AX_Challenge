"""역산 할 일 테스트: 인수 기준 T1~T8. 기대값은 사람이 정한 날짜를 그대로 적는다.

  python -m unittest discover tests

T1~T3은 실제 데모 공고(evaluation/demo50_*), 나머지는 문장 한두 개짜리 가상 공고.
권장 기본값: 추천서 14일, 자기소개서·계획서 10일, 직인·날인 7일, 서류 3일, 점검 1일 전 (todo.LEAD).
"""
import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "code" / "engine"))
import rule_engine as R  # noqa: E402
import todo as T  # noqa: E402

DEMO_DAY = date(2026, 10, 1)


def demo(case):
    for c, res, st in R.load(ROOT / "evaluation/demo50_sources.csv", ROOT / "evaluation/rules/demo50-haiku"):
        if c == case:
            return T.plan(res, R.evaluate(res, st, {}, {}, DEMO_DAY)["deadline"], DEMO_DAY, R.notice_year(res))
    raise unittest.SkipTest(f"데모 공고 {case} 없음")


class Prefix(str):
    """기대값의 할 일 이름: 실제 이름이 이 글자로 시작하면 같다고 본다"""
    def __eq__(self, other):
        return isinstance(other, str) and other.startswith(str(self))
    __hash__ = str.__hash__


def rows(p, key="items"):
    """(날짜, 시각, 까지/부터, 원문/권장, 할 일 이름) 목록"""
    return [(it["date"], it["time"], it["edge"], it["kind"], it["label"]) for it in p[key]]


def labels(p):
    return [it["label"] for it in p["items"]]


def same(test, got, expected):
    """expected의 문자열은 Prefix로 감싸 앞부분만 비교"""
    wrap = lambda r: tuple(Prefix(x) if i == len(r) - 1 else x for i, x in enumerate(r))
    test.assertEqual([wrap(r) for r in expected], got)


def fake(*facts, deadline="2026-11-20 17:00", today=DEMO_DAY):
    result = dict(facts=[dict(field=f, raw=r) for f, r in facts])
    return T.plan(result, deadline, today, 2026)


class RealNotices(unittest.TestCase):
    def test_t1_gangwha(self):
        """T1 126412 강화군: 10/26부터 발급(원문) → 11/6까지 서류(권장) → 11/8까지 점검(권장) → 11/9 18:00 마감(원문)."""
        same(self, rows(demo("126412")), [
            ("2026-10-26", "", "부터", "원문", "이날 이후 발급한 서"),
            ("2026-11-06", "", "까지", "권장", "제출 서류 준비·발급"),
            ("2026-11-08", "", "까지", "권장", "제출 전 점검 (서명"),
            ("2026-11-09", "18:00", "까지", "원문", "신청 마감"),
        ])

    def test_t2_national_merit(self):
        """T2 127108 국가우수: 11/16까지 직인·날인(권장), 합격 후 11/26 17:00까지 재단 신청(원문)."""
        p = demo("127108")
        self.assertIn(("2026-11-16", "", "까지", "권장", Prefix("학교 직인·날인 받기")), rows(p))
        self.assertEqual([(it["date"], it["time"]) for it in p["after"]], [("2026-11-26", "17:00")])

    def test_t3_six_weeks(self):
        """T3 123855: "지원구간 산정 최소 6주" → 마감(9/23) 6주 전 8/12까지 시작 (원문 소요 기간, 시각 없음)."""
        self.assertIn(("2026-08-12", "", "까지", "원문", Prefix("시작하기: 학자금")), rows(demo("123855")))


class Rules(unittest.TestCase):
    def test_t4_before_is_not_a_start(self):
        """T4: "8월 24일 이전 발급된 서류도 유효"는 발급 시작일이 아니다. "8월 24일 이후"만 시작일."""
        p = fake(("required_documents", "재학증명서"),
                 ("document_issue_rule", "제출서류는 2026년 8월 24일 이후 발급된 서류만 인정"),
                 ("document_issue_rule", "재난피해 사실 확인서는 2026년 8월 24일 이전 발급된 서류도 유효"))
        same(self, [r for r in rows(p) if r[2] == "부터"], [("2026-08-24", "", "부터", "원문", "이날 이후 발급한 서류만")])

    def test_issue_start_later_than_lead(self):
        """발급 시작일(11/19)이 권장일(마감 11/20의 3일 전 = 11/17)보다 늦으면 서류 할 일은 11/19까지."""
        p = fake(("required_documents", "재학증명서"), ("document_issue_rule", "공고일(2026. 11. 19.) 이후 발급분"))
        self.assertIn(("2026-11-19", "", "까지", "권장", Prefix("제출 서류 준비·발급")), rows(p))

    def test_t5_late(self):
        """T5: 기준일 11/15, 마감 11/20 → 추천서 권장일 11/6은 지남 표시, 서류 11/17은 아님."""
        p = fake(("recommendation", "지도교수 추천서 1부"), ("required_documents", "재학증명서"), today=date(2026, 11, 15))
        late = {it["label"].split(" ")[0]: it["late"] for it in p["items"]}
        self.assertEqual((late["추천서"], late["제출"]), (True, False))

    def test_t6_no_deadline(self):
        """T6: 마감일이 없으면 할 일은 남기고 날짜는 비운다. 마감 항목은 없다."""
        p = fake(("recommendation", "자기소개서 1부"), ("required_documents", "재학증명서"), deadline="")
        self.assertFalse(p["has_deadline"])
        self.assertEqual({(it["date"], it["kind"]) for it in p["items"]}, {("", "권장")})
        self.assertNotIn("신청 마감", [it["label"] for it in p["items"]])

    def test_t7_not_required(self):
        """T7: "대학생은 추천서 불요"는 추천서 할 일을 만들지 않는다. "추천서 1부"는 만든다."""
        self.assertNotIn(Prefix("추천서 받기"), labels(fake(("recommendation", "대학생은 추천서 불요, 재학증명서로 갈음"))))
        self.assertIn(Prefix("추천서 받기"), labels(fake(("recommendation", "학교장 추천서 1부 (재단서식)"))))

    def test_categories_and_lead_days(self):
        """할 일 종류와 권장일 (마감 11/20): 추천서 11/6, 자기소개서 11/10, 직인 11/13, 서류 11/17, 점검 11/19."""
        p = fake(("recommendation", "지도교수 추천서 1부"), ("recommendation", "자기소개서 1부(재단양식)"),
                 ("required_documents", "신청서: 학과장 직인, 학교명 확인 불가 직인 미인정"),
                 ("required_documents", "재학증명서 1부"))
        same(self, [(it["date"], it["label"]) for it in p["items"]], [
            ("2026-11-06", "추천서 받기"), ("2026-11-10", "자기소개서·계획서"), ("2026-11-13", "학교 직인·날인"),
            ("2026-11-17", "제출 서류 준비"), ("2026-11-19", "제출 전 점검"), ("2026-11-20", "신청 마감")])


class Screen(unittest.TestCase):
    def test_t8_closed_notice_has_no_card(self):
        """T8: 마감이 지난 공고(125186, 마감 9/22, 기준일 10/1)는 상세 응답에 할 일이 없다. 진행 중(126412)은 있다."""
        sys.path.insert(0, str(ROOT / "web"))
        import server as S
        st = S.Store(str(ROOT / "evaluation/demo50_sources.csv"), str(ROOT / "evaluation/rules/demo50-haiku"), DEMO_DAY)
        self.assertIsNone(st.detail("125186")["todo"])
        self.assertTrue(st.detail("126412")["todo"]["items"])


if __name__ == "__main__":
    unittest.main()
