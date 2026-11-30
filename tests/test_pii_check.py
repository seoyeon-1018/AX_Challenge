"""커밋 전 개인정보 검사(code/tools/pii_check.py) 테스트.

  python -m unittest discover tests

예시 값은 실행할 때 조각을 이어 붙여 만든다. 이 파일 자체가 검사에 걸리지 않게 하려는 것이다.
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "code" / "tools"))
import pii_check as P  # noqa: E402

OFFICE = "02" + "-123-" + "4567"
MOBILE = "010" + "-1234-" + "5678"
MOBILE_MASKED = "010" + "-****-" + "5678"
SID_MASKED = "2021" + "****" + "23"
SID_FULL = "2021" + "12345"
NAME_MASKED = "김" + "*" + "수"


def kinds(text, path="corpus/1/fulltext.txt"):
    return [k for _, k in P.check_text(path, text)]


class Blocks(unittest.TestCase):
    def test_unmasked_mobile(self):
        self.assertEqual(kinds(f"문의 {MOBILE}"), ["휴대전화(안 가림)"])
        self.assertEqual(kinds("문의 " + MOBILE.replace("-", "")), ["휴대전화(안 가림)"])

    def test_masked_student_id(self):
        self.assertEqual(kinds(f"{SID_MASKED} 합격"), ["가린 학번"])

    def test_roster_line(self):
        self.assertEqual(kinds(f"OO재단 홍길동 {OFFICE} {NAME_MASKED}"), ["명단 모양(가린 이름 + 번호)"])
        self.assertEqual(kinds(f"{SID_FULL} {NAME_MASKED} 컴퓨터공학과"), ["명단 모양(가린 이름 + 번호)"])

    def test_line_number(self):
        self.assertEqual(P.check_text("a.txt", f"첫 줄\n{MOBILE}"), [(2, "휴대전화(안 가림)")])

    def test_removed_or_raw_path(self):
        self.assertIsNotNone(P.check_path("corpus/126163/fulltext.txt", {"126163"}))
        self.assertIsNotNone(P.check_path("corpus/127034/raw/a.pdf", set()))
        self.assertIsNone(P.check_path("corpus/127034/fulltext.txt", {"126163"}))


class Allows(unittest.TestCase):
    def test_masked_mobile_and_office_phone(self):
        self.assertEqual(kinds(f"문의 {MOBILE_MASKED}, {OFFICE}"), [])

    def test_footnote_asterisk(self):
        self.assertEqual(kinds("국가유공자 자녀*의 자녀로서 대학**에 재학 중인 자"), [])

    def test_lone_masked_name(self):
        self.assertEqual(kinds(f"담당 {NAME_MASKED}"), [])

    def test_name_and_number_far_apart_on_one_long_line(self):
        # 모델 응답 JSON은 한 줄이 수천 자다. 멀리 떨어진 작성 예시 이름과 문의 번호는 명단이 아니다
        example = "홍" + "○○"
        self.assertEqual(kinds(f'"quote": "(000000 {example})"' + " 내용" * 500 + f"문의 {OFFICE}"), [])

    def test_markdown_bold_in_md(self):
        bold = "**642" + "건**"
        self.assertEqual(kinds(f"{bold}을 받고 **조건 판정이** 병목, {OFFICE}", "REPORT.md"), [])

    def test_dates_and_timestamps(self):
        self.assertEqual(kinds("20261125T030819928511Z 2026.11.30 마감"), [])


class Office(unittest.TestCase):
    def test_xlsx_rows_are_lines(self):
        import io
        import zipfile
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("xl/sharedStrings.xml",
                       f"<sst><row><c>{SID_FULL}</c><c>{NAME_MASKED}</c></row><row><c>{NAME_MASKED}</c></row></sst>")
        text = P.to_text(buf.getvalue())
        self.assertEqual(kinds(text, "a.xlsx"), ["명단 모양(가린 이름 + 번호)"])

    def test_binary_is_unread(self):
        self.assertIsNone(P.to_text(b"%PDF-1.7\0\0binary"))


if __name__ == "__main__":
    unittest.main()
