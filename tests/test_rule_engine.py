"""규칙 엔진 판별 테스트: 사람이 정한 기대값으로 엔진의 설계 결정을 고정한다.

  python -m unittest discover tests          # 저장소 최상위에서. 설치할 것 없음 (pytest가 있으면 pytest tests 도 가능)
  python tests/mutation_check.py             # 엔진을 일부러 한 줄씩 틀리게 바꿔도 이 테스트가 잡아내는지 확인

원칙 (특강 "AI Agent에 맡길 테스트와 사람이 정할 정답")
- 각 테스트의 기대값(추천 / 확인 필요 / 제외, 이유, 마감일)은 사람이 정한 값을 그대로 적는다. 엔진으로 다시 계산하지 않는다.
- 각 테스트는 "판별 사례"다: 잘못된 해석(괄호 안)을 쓰면 결과가 달라지는 입력을 고른다.
- 공고는 실제 데이터가 아니라 문장 한두 개짜리 가상 공고다. 데모 데이터를 다시 만들어도 테스트는 바뀌지 않는다.
기대값의 근거: evaluation/INPUT_ITEMS.md "확정 보완"(2026-11-25), evaluation/REPORT_engine_test.md "시험 중 고친 엔진 오류",
웹 데모 1단계 피드백(2026-11-25), 상세 화면 일치 수정·가장 이른 마감 결정(2026-11-26).
"""
import os
import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# mutation_check.py가 일부러 틀리게 바꾼 엔진 사본을 쓰게 할 때만 이 환경변수를 준다
sys.path.insert(0, os.environ.get("SCHOLARFIT_ENGINE_DIR") or str(ROOT / "code" / "engine"))
import rule_engine as R  # noqa: E402

OPEN_DAY = date(2026, 9, 1)          # 마감을 보지 않는 테스트의 기준일 (모든 마감보다 앞)


# ---------- 가상 공고를 만드는 도구 ----------

def cond(attr, op, values, kind="자격", basis="", alt_set="", subject="본인", question=""):
    return dict(kind=kind, attr=attr, op=op, values=[str(v) for v in values], basis=basis, alt_set=alt_set,
                subject=subject, question=question)


def fact(raw, *conds, field="eligibility", scope="전체", group=""):
    return dict(field=field, raw=raw, scope=scope, group=group), list(conds)


def judge(facts, profile, groups=(), answers=None, today=OPEN_DAY):
    """facts: fact(...) 목록 → 엔진 판정 결과 (rule_engine.evaluate 그대로)"""
    result = dict(facts=[f for f, _ in facts], groups=[dict(id=g, logic=l, parent="") for g, l in groups])
    conditions = [dict(c, fact_index=i) for i, (_, cs) in enumerate(facts) for c in cs]
    return R.evaluate(result, dict(conditions=conditions), dict(profile), answers or {}, today)


def reason_texts(r):
    return sorted({f["raw"] for f, _ in r["reasons"]})


ENROLLED = fact("재학생", cond("학적", "=", ["재학"]))      # 재학생이면 충족하는 기본 자격
TAKE_ONE = [fact("직전학기 평점 3.0 이상", cond("성적_직전평점", ">=", [3.0], basis="4.5 만점"), group="g1"),
            fact("장애 학생", cond("특수사정", "in", ["장애"]), group="g1")]     # 택1 묶음 g1


# ---------- 테스트 ----------

class OrGroup(unittest.TestCase):
    def test_one_option_is_enough(self):
        """공고: "직전학기 평점 3.0 이상 또는 장애 학생" (택1). 학생: 평점 2.8, 장애.
        기대: 추천. (둘 다 충족해야 한다고 AND로 계산하면 제외)
        화면에 "평점 3.0 이상"이 맞지 않는 조건으로 보이지 않는 것은 서버 규칙이라 test_web_consistency에서 본다."""
        r = judge(TAKE_ONE, {"직전평점": 2.8, "만점": 4.5, "특수사정": ["장애"], "특수사정_확인": True},
                  groups=[("g1", "any")])
        self.assertEqual(r["status"], "추천")


class Units(unittest.TestCase):
    def test_income_list_compares_every_value(self):
        """공고: "학자금 지원구간 0~6구간". 학생: 5구간.
        기대: 추천. (목록의 첫 값 0하고만 비교하면 제외 — 11/25에 고친 오류)"""
        facts = [fact("학자금 지원구간 0~6구간", cond("소득구간", "in", [0, 1, 2, 3, 4, 5, 6]))]
        self.assertEqual(judge(facts, {"소득구간": 5})["status"], "추천")
        self.assertEqual(judge(facts, {"소득구간": 8})["status"], "제외")

    def test_other_grade_scale_is_unknown(self):
        """공고: "4.3 만점 기준 평점 3.0 이상". 학생: 4.5 만점에 2.9.
        기대: 확인 필요. 만점이 다르면 엔진은 환산하지 않는다. (2.9 < 3.0으로 비교하면 제외)"""
        facts = [fact("4.3 만점 기준 평점 3.0 이상", cond("성적_직전평점", ">=", [3.0], basis="4.3 만점 기준"))]
        self.assertEqual(judge(facts, {"직전평점": 2.9, "만점": 4.5})["status"], "확인 필요")

    def test_boundary_value_is_met(self):
        """공고: "직전학기 평점 3.0 이상". 학생: 정확히 3.0 → 추천, 2.99 → 제외. (">"로 잘못 쓰면 3.0이 제외)"""
        facts = [fact("직전학기 평점 3.0 이상", cond("성적_직전평점", ">=", [3.0], basis="4.5 만점"))]
        self.assertEqual(judge(facts, {"직전평점": 3.0, "만점": 4.5})["status"], "추천")
        self.assertEqual(judge(facts, {"직전평점": 2.99, "만점": 4.5})["status"], "제외")


class UnknownNeverExcludes(unittest.TestCase):
    def test_blank_input_is_unknown(self):
        """공고: "직전학기 평점 3.0 이상". 학생: 성적을 입력하지 않음.
        기대: 확인 필요, 확인할 것에 성적 입력. (비운 칸을 '아니오'로 보면 제외)"""
        facts = [fact("직전학기 평점 3.0 이상", cond("성적_직전평점", ">=", [3.0], basis="4.5 만점"))]
        r = judge(facts, {})
        self.assertEqual(r["status"], "확인 필요")
        self.assertEqual(sorted({R.question_key(c) for _, c in r["open"]}), ["[입력] 성적_직전평점"])

    def test_vague_hardship_never_excludes(self):
        """같은 학생(특수 사정 목록에서 "해당 없음"을 고름)에게
        "기초생활수급자" 공고 → 제외, "가계곤란 학생" 공고 → 확인 필요.
        가계곤란은 "경제적으로 어려운 학생" 같은 모호한 표현이라 해당 없음이어도 제외하지 않는다 (11/25 사용자 결정)."""
        student = {"특수사정": [], "특수사정_확인": True}
        basic = [fact("기초생활수급자", cond("특수사정", "in", ["기초수급"]))]
        hardship = [fact("가계곤란 학생", cond("특수사정", "in", ["가계곤란"]))]
        self.assertEqual(judge(basic, student)["status"], "제외")
        self.assertEqual(judge(hardship, student)["status"], "확인 필요")

    def test_unknown_exclusion_is_a_caution(self):
        """공고: 재학생 + "국가장학금 수혜자 제외". 학생: 재학, 수혜 여부 답하지 않음.
        기대: 추천 + "해당하면 제외" 주의 1개. 답이 "예"이면 제외. (모르는 제외 조건으로 막으면 놓친 장학금)"""
        q = "국가장학금을 받고 있나요?"
        facts = [ENROLLED,
                 fact("국가장학금 수혜자 제외", cond("기타", "is_true", ["true"], kind="제외", question=q),
                      field="exclusions")]
        r = judge(facts, {"학적": "재학"})
        self.assertEqual(r["status"], "추천")
        self.assertEqual(len(r["cautions"]), 1)
        self.assertEqual(judge(facts, {"학적": "재학"}, answers={q: True})["status"], "제외")


class Exclusions(unittest.TestCase):
    def test_exclusion_inside_eligibility_sentence(self):
        """공고: "재학생 (휴학생 불가)" 한 문장. 학생: 재학.
        기대: 추천. 문장 안의 제외 조건은 반대로 계산한다. (뒤집지 않으면 재학생이 제외 — 11/25에 고친 오류)"""
        facts = [fact("재학생 (휴학생 불가)", cond("학적", "=", ["재학"]), cond("학적", "=", ["휴학"], kind="제외"))]
        self.assertEqual(judge(facts, {"학적": "재학"})["status"], "추천")
        self.assertEqual(judge(facts, {"학적": "휴학"})["status"], "제외")

    def test_certain_exclusion_gives_reason(self):
        """공고: 재학생 + "휴학생 제외"(제외 대상). 학생: 휴학 → 제외, 이유는 "휴학생 제외". 재학 → 추천, 이유 없음."""
        facts = [fact("재학 또는 휴학", cond("학적", "in", ["재학", "휴학"])),
                 fact("휴학생 제외", cond("학적", "=", ["휴학"], kind="제외"), field="exclusions")]
        r = judge(facts, {"학적": "휴학"})
        self.assertEqual(r["status"], "제외")
        self.assertEqual(reason_texts(r), ["휴학생 제외"])
        r = judge(facts, {"학적": "재학"})
        self.assertEqual((r["status"], reason_texts(r)), ("추천", []))


class ScopedConditions(unittest.TestCase):
    def test_scoped_unmet_is_unknown(self):
        """공고: 재학생 + "[5년제 학과] 5~6개 학기 이수". 학생: 4년제, 4학기 이수.
        기대: 확인 필요 (제외 아님). 학생이 그 대상인지 엔진이 알 수 없다.
        이유 목록에는 남는다 (화면: "해당 대상이면 맞지 않는 조건"), 상세 화면 값은 모름."""
        facts = [ENROLLED, fact("5년제 학과는 5~6개 학기 이수", cond("이수학기", "in", [5, 6]), scope="5년제 학과")]
        r = judge(facts, {"학적": "재학", "이수학기": 4, "학제": 4})
        self.assertEqual(r["status"], "확인 필요")
        self.assertEqual(reason_texts(r), ["5년제 학과는 5~6개 학기 이수"])
        self.assertEqual(r["fact_values"][1], R.U)

    def test_scoped_met_option_does_not_recommend(self):
        """공고 (택1): "[편입생] 편입 전 학교 평점 3.0 이상" 또는 "평점 3.5 이상". 학생: 편입생인지 모름, 평점 3.2.
        기대: 확인 필요. 편입생 선택지를 충족으로 치면 추천이 된다. 상세 화면 값도 모름이어야 한다
        (11/26 수정 전에는 상세 화면만 "자동 체크"로 보였음)."""
        facts = [fact("편입생: 편입 전 학교 평점 3.0 이상", cond("성적_직전평점", ">=", [3.0], basis="4.5 만점"),
                      scope="편입생", group="g1"),
                 fact("평점 3.5 이상", cond("성적_직전평점", ">=", [3.5], basis="4.5 만점"), group="g1")]
        r = judge(facts, {"직전평점": 3.2, "만점": 4.5}, groups=[("g1", "any")])
        self.assertEqual(r["status"], "확인 필요")
        self.assertEqual(r["fact_values"][0], R.U)


class SentenceReasons(unittest.TestCase):
    def test_partly_unmet_sentence_is_not_a_reason(self):
        """공고: "본인 또는 보호자 주민등록상 울산 거주". 학생: 본인은 경기 성남, 보호자 주소 입력 안 함.
        기대: 확인 필요, 맞지 않는 조건 없음 (보호자가 울산일 수 있다).
        (조건 하나 단위로 이유를 고르면 이 문장이 "맞지 않는 조건"에 나옴 — 11/26에 고친 표시 오류)"""
        facts = [fact("본인 또는 보호자 주민등록상 울산 거주",
                      cond("거주지", "in", ["울산"], alt_set="a1", subject="본인"),
                      cond("거주지", "in", ["울산"], alt_set="a1", subject="보호자"))]
        r = judge(facts, {"거주지": {"본인": {"지역": "경기 성남시"}}})
        self.assertEqual(r["status"], "확인 필요")
        self.assertEqual(reason_texts(r), [])


class Answers(unittest.TestCase):
    def test_answers_decide_only_question_conditions(self):
        """입력 칸으로 판정하는 조건(성적 등)은 질문에 답해도 바뀌지 않고, 그 밖의 조건(기타 등)만 답으로 판정한다.
        (성적 조건에 질문 문장이 붙어 있어도 '예'라고 답해서 성적을 건너뛰면 안 된다)"""
        q = "직전학기 평점이 3.0 이상인가요?"
        grade = cond("성적_직전평점", ">=", [3.0], basis="4.5 만점", question=q)
        self.assertFalse(R.answerable(grade))
        self.assertEqual(R.check(grade, {}, {q: True}), R.U)
        q2 = "지도교수 추천서를 받을 수 있나요?"
        other = cond("기타", "is_true", ["true"], question=q2)
        self.assertTrue(R.answerable(other))
        self.assertEqual((R.check(other, {}, {}), R.check(other, {}, {q2: True}), R.check(other, {}, {q2: False})),
                         (R.U, R.T, R.F))
        self.assertFalse(R.answerable(cond("기타", "is_true", ["true"], question="")))   # 물을 문장이 없음


class Deadlines(unittest.TestCase):
    FOUNDATION = fact("재단 접수 마감 10월 20일", cond("마감", "<=", ["2026-10-20 17:00"], kind="마감", basis="재단 마감"),
                      field="application_period")
    SCHOOL = fact("학교 내부 마감 10월 10일", cond("마감", "<=", ["2026-10-10 17:00"], kind="마감", basis="학교 내부 마감"),
                  field="internal_deadline")

    def test_earlier_school_deadline(self):
        """공고: 재단 마감 10/20, 학교 내부 마감 10/10. 기대: 학생에게 보일 마감은 2026-10-10 17:00.
        (재단 마감을 쓰면 학교 마감을 넘긴 학생에게 추천)"""
        r = judge([ENROLLED, self.FOUNDATION, self.SCHOOL], {"학적": "재학"}, today=date(2026, 10, 1))
        self.assertEqual(r["deadline"], "2026-10-10 17:00")

    def test_earlier_foundation_deadline(self):
        """판별 사례: 재단 마감 10/5, 학교 내부 마감 10/10 (학교 마감이 더 늦음).
        기대: 2026-10-05 17:00. 학교·재단 구분 없이 가장 이른 날짜 (11/26 사용자 결정: 재단 온라인 신청을 학생이
        먼저 직접 해야 하는 공고에서 이른 마감을 놓치지 않게). (학교 마감을 우선하면 10/10)"""
        early_foundation = fact("재단 접수 마감 10월 5일",
                                cond("마감", "<=", ["2026-10-05 17:00"], kind="마감", basis="재단 마감"),
                                field="application_period")
        r = judge([ENROLLED, early_foundation, self.SCHOOL], {"학적": "재학"}, today=date(2026, 10, 1))
        self.assertEqual(r["deadline"], "2026-10-05 17:00")

    def test_deadline_day_is_still_open(self):
        """학교 마감 2026-10-10. 기준일 10/10 → 추천(당일은 아직 신청 가능), 10/11 → 마감 지남."""
        facts = [ENROLLED, self.FOUNDATION, self.SCHOOL]
        self.assertEqual(judge(facts, {"학적": "재학"}, today=date(2026, 10, 10))["status"], "추천")
        self.assertEqual(judge(facts, {"학적": "재학"}, today=date(2026, 10, 11))["status"], "마감 지남")

    def test_period_keeps_its_end(self):
        """공고: "신청 기간 2026-10-01 ~ 2026-10-20" 한 문장이 마감 조건 두 개로 나뉘어 나온 경우.
        기대: 마감은 끝 날짜 2026-10-20. (앞 날짜를 마감으로 쓰면 10/2부터 마감 지남으로 숨겨짐)"""
        period = fact("신청 기간 2026-10-01 ~ 2026-10-20",
                      cond("마감", "<=", ["2026-10-01"], kind="마감", basis="신청 기간"),
                      cond("마감", "<=", ["2026-10-20"], kind="마감", basis="신청 기간"), field="application_period")
        r = judge([ENROLLED, period], {"학적": "재학"}, today=date(2026, 10, 5))
        self.assertEqual((r["deadline"], r["status"]), ("2026-10-20 00:00", "추천"))


if __name__ == "__main__":
    unittest.main()
