"""커밋 전 개인정보 검사 (.githooks/pre-commit 이 부른다). 표준 라이브러리만 쓴다.

  python code/tools/pii_check.py            # 이번 커밋에 들어갈(staged) 파일 검사 — 훅이 이렇게 부른다
  python code/tools/pii_check.py --all      # 저장소에 올라가 있는 파일 전체 검사 (수동 점검용)

막는 것 (하나라도 있으면 종료 코드 1, 커밋이 멈춘다)
  - 휴대전화(안 가림): 010으로 시작하는 번호의 가운데 자리가 숫자로 다 보이는 것 (구분 기호 유무 무관).
    010-****-5678처럼 가운데를 가린 번호는 괜찮다
  - 가린 학번: 20으로 시작하는 7~10자리 중 일부를 *로 가린 학번 (2021 뒤에 * 네 개, 끝 두 자리 같은 꼴)
  - 명단 모양: 가린 이름(김*수, 김○○) 앞뒤 40자 안에 전화번호·학번이 있음
  - 개인정보 때문에 지운 공지(.gitignore의 /corpus/<번호>/ 줄)나 공지 원본 첨부(corpus/*/raw/)를 git add -f로 넣음

막지 않는 것
  - 가린 이름만 따로 있는 경우: "자녀*의", "학생**" 같은 각주 별표와 구별이 안 된다
  - .md 파일의 이름 검사: 굵은 글씨 표시(**)가 가린 이름처럼 보인다
  - 담당자 사무실 번호(02-, 031- 등): 공지에 공개된 업무 연락처

찾은 값은 출력하지 않는다(파일 경로·줄 번호·종류만). 결과 화면을 공유해도 된다.
"""
import io
import re
import subprocess
import sys
import zipfile

MASK = "*＊○◯●Oㅇ"  # 이름을 가릴 때 쓰는 문자들
PHONE = re.compile(r"(?<!\d)01[016789][-. ]?\d{3,4}[-. ]?\d{4}(?!\d)")
MASKED_SID = re.compile(r"(?<![\d*＊])(?=[\d*＊]{7,10}(?![\d*＊]))20\d{0,4}[*＊]{2,}[\d*＊]{0,6}")
MASKED_NAME = re.compile(
    rf"(?<![가-힣])(?:[가-힣]{{1,2}}[{MASK}]{{1,2}}[가-힣]|[가-힣][{MASK}]{{2}})(?![가-힣])")
# 명단 줄에 같이 나오는 번호: 전화(유선·가린 번호 포함) 또는 안 가린 학번(9~10자리)
ANY_PHONE = re.compile(r"(?<!\d)0\d{1,2}[-. )]\s?[\d*]{3,4}[-. ][\d*]{4}(?!\d)")
FULL_SID = re.compile(r"(?<![\d*])20\d{7,8}(?![\d*T.])")
RAW_PATH = re.compile(r"^corpus/[^/]+/raw/")


def git(*args):
    r = subprocess.run(["git", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if r.returncode != 0:
        sys.exit(f"git 명령 실패 (git {' '.join(args)}): {r.stderr.decode('utf-8', 'replace').strip()}")
    return r.stdout


def to_text(data):
    """텍스트면 문자열, 오피스 문서(xlsx·docx·pptx)면 안의 글자, 그 밖의 바이너리면 None."""
    if data[:4] == b"PK\x03\x04":
        try:
            z = zipfile.ZipFile(io.BytesIO(data))
            xml = [z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.endswith(".xml")]
            # 엑셀 행·워드 문단이 끝나는 곳을 줄바꿈으로 바꾼다 (명단 한 행 = 한 줄로 '같은 줄' 판단)
            return "\n".join(re.sub(r"<[^>]+>", " ", re.sub(r"</(?:row|w:p|a:p)>", "\n", x)) for x in xml)
        except zipfile.BadZipFile:
            return None
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    if b"\0" in data[:8000]:
        return None
    for enc in ("utf-8", "cp949"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            pass
    return data.decode("utf-8", "replace")


def check_text(path, text):
    """[(줄 번호, 종류)]. 값은 돌려주지 않는다."""
    found = []
    check_names = not path.lower().endswith(".md")
    for no, line in enumerate(text.splitlines(), 1):
        if PHONE.search(line):
            found.append((no, "휴대전화(안 가림)"))
        if MASKED_SID.search(line):
            found.append((no, "가린 학번"))
        elif check_names and any(near_number(line, m) for m in MASKED_NAME.finditer(line)):
            found.append((no, "명단 모양(가린 이름 + 번호)"))
    return found


def near_number(line, m, window=40):
    """가린 이름 앞뒤 window자 안에 전화번호나 학번이 있나. 명단은 이름 바로 옆 칸에 번호가 있다.
    (모델 응답 JSON처럼 한 줄이 수천 자인 파일에서 멀리 떨어진 번호까지 묶지 않도록 줄 전체가 아니라 주변만 본다)"""
    around = line[max(0, m.start() - window):m.end() + window]
    return bool(ANY_PHONE.search(around) or FULL_SID.search(around))


def removed_ids():
    """.gitignore에 막아 둔 /corpus/<번호>/ 목록 (개인정보 때문에 지운 공지)."""
    try:
        lines = open(git("rev-parse", "--show-toplevel").decode().strip() + "/.gitignore", encoding="utf-8").read()
    except OSError:
        return set()
    return set(re.findall(r"^/corpus/(\d+)/\s*$", lines, re.M))


def check_path(path, ids):
    if RAW_PATH.match(path):
        return "공지 원본 첨부(corpus/*/raw/)는 올리지 않는다"
    m = re.match(r"^corpus/(\d+)/", path)
    if m and m.group(1) in ids:
        return "개인정보 때문에 지운 공지다 (.gitignore 참고)"
    return None


def main():
    if "-h" in sys.argv or "--help" in sys.argv:
        print(__doc__)
        return 0
    try:
        sys.stdout.reconfigure(errors="replace")
    except AttributeError:
        pass
    all_mode = "--all" in sys.argv
    if all_mode:
        paths = [p for p in git("ls-files", "-z").decode("utf-8").split("\0") if p]
        read = lambda p: open(p, "rb").read()  # noqa: E731
    else:
        paths = [p for p in git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z")
                 .decode("utf-8").split("\0") if p]
        read = lambda p: git("show", f":{p}")  # noqa: E731  (staged 내용)

    ids = removed_ids()
    problems, unread = [], []
    for p in paths:
        why = check_path(p, ids)
        if why:
            problems.append((p, None, why))
            continue
        try:
            text = to_text(read(p))
        except OSError:
            continue
        if text is None:
            unread.append(p)
            continue
        problems += [(p, no, kind) for no, kind in check_text(p, text)]

    scope = "저장소 파일 전체" if all_mode else "이번 커밋 파일"
    if unread:
        print(f"[개인정보 검사] 글자를 읽지 못한 파일 {len(unread)}개 (pdf·hwp·이미지) — 명단이 없는지 직접 확인:")
        for p in unread[:20]:
            print(f"    {p}")
    if not problems:
        print(f"[개인정보 검사] 통과 ({scope} {len(paths)}개)")
        return 0
    print(f"[개인정보 검사] 커밋을 멈췄습니다. {scope}에서 {len(problems)}건:")
    for p, no, kind in problems[:50]:
        print(f"    {p}" + (f":{no}" if no else "") + f"  {kind}")
    if len(problems) > 50:
        print(f"    … 외 {len(problems) - 50}건")
    print("고치는 법: 번호는 010-****-1234처럼 가리고, 명단은 지운 뒤 다시 git add 하세요.\n"
          "개인정보가 아닌 게 확실하면(오탐) git commit --no-verify 로 넘기고 팀에 알려 주세요.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
