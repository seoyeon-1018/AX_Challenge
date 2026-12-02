"""입력 폼 UI 회귀 검사: 실제 브라우저(Edge/Chrome, 화면 없이)에서 칸을 채우고 버튼을 눌러 확인한다. 표준 라이브러리만.

  python analysis/ui_regression.py --save                 # UI를 고치기 전에 한 번: 기준 결과 저장
  python analysis/ui_regression.py [--shots <폴더>]       # 고친 뒤: 4가지 검사

검사: 1 회귀(서버로 보낸 값·매칭 결과·결과 영역이 기준과 같은가)  2 화면(배지 줄바꿈·겹침, 여러 폭)
     3 숫자 대조(배지 = field_contribution.csv, 구역·순서)          4 동작(빈칸 제출, 초기화, 해당 없음, 저장값 복원)
서버는 이 스크립트가 시연 기준일로 직접 띄우고, 가상 프로필만 쓴다.
"""
import argparse
import base64
import csv
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from datetime import date
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "web"))
import server as S  # noqa: E402

TODAY = date(2026, 10, 1)       # render.yaml의 시연 기준일
BASELINE = HERE / "regression_baseline.json"
BROWSERS = [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]
LAYOUT_WIDTHS = [1280, 375, 520, 700, 900]      # 앞의 둘이 지시서의 데스크톱·모바일, 나머지는 중간 폭

# 가상 프로필 (실제 학생 정보 아님). 키는 폼의 name, 값은 화면에서 고르거나 적는 값
PROFILES = {
    "성적 높음·소득 낮음": dict(
        status="재학", plan="없음", entry="일반", course="학부", grade="3", semesters="5", system="4",
        gpa_last="4.3", gpa_total="4.1", gpa_scale="4.5", pct_last="97", pct_total="94", income="1",
        nationality="대한민국", campus="글로벌", self_sido="경기", self_sigungu="성남시", self_years="12",
        guard_sido="경기", guard_sigungu="성남시", guard_years="12", credits_last="18", hs_sido="경기",
        hs_sigungu="성남시", major="컴퓨터공학과", college="IT융합대학", special=["기초생활수급"], special_none=True),
    "휴학 예정": dict(
        status="재학", plan="휴학 예정", entry="편입생", course="학부", grade="2", semesters="3", system="4",
        gpa_last="3.1", gpa_total="3.0", income="6", nationality="대한민국", dual=True, campus="메디컬",
        self_sido="서울", self_sigungu="은평구", self_years="2.5", credits_last="12", major="약학과",
        college="약학대학", special=["다자녀", "재난·가계 급변"]),
    "대부분 빈칸": dict(grade="4", campus="글로벌"),
    "특수 사정 모두 체크": dict(       # 체크박스 순서가 바뀌어도 판정이 같은지 보는 프로필
        status="재학", plan="없음", grade="3", gpa_last="4.3", gpa_scale="4.5", income="1", nationality="대한민국",
        special=["기초생활수급", "차상위", "한부모", "장애", "다문화", "국가보훈", "다자녀", "재난·가계 급변", "북한이탈"]),
}
SPECIAL_LISTS = ("special", "특수사정")     # 체크박스 순서를 따라 만들어지는 목록 (순서는 판정에 쓰이지 않는다)

# 단위(CSV의 unit) → 그 단위의 입력 칸 name
UNIT_FIELDS = {
    "학적 상태": ["status"], "다음 학기 예정": ["plan"], "입학 구분": ["entry"], "과정": ["course"],
    "현재 학년": ["grade"], "마친 학기 수·학제": ["semesters", "system"],
    "직전 학기 성적": ["gpa_last", "pct_last"], "전체 성적": ["gpa_total", "pct_total"],
    "학자금 지원구간": ["income"], "국적": ["nationality", "dual"], "캠퍼스": ["campus"],
    "거주지": [f"{a}_{b}" for a in ("self", "guard") for b in ("sido", "sigungu", "years")],
    "직전 학기 이수학점": ["credits_last"], "출신 고교 소재지": ["hs_sido", "hs_sigungu"],
    "학과·단과대학": ["major", "college"],
}
GROUP = "특수 사정(전체)"

RECORDER = """
window.__calls = [];
const __fetch = window.fetch.bind(window);
window.fetch = async (u, o) => {
  const r = await __fetch(u, o);
  if (String(u).includes('/api/match')) window.__calls.push({ body: JSON.parse(o.body), res: await r.clone().json() });
  return r;
};
"""
FILL = """(values => {
  const form = document.getElementById('profile-form'), bad = [];
  for (const [name, v] of Object.entries(values)) {
    if (name === 'special') {
      for (const x of v) {
        const f = [...form.querySelectorAll('input[name=special]')].find(i => i.value === x);
        if (f) f.checked = true; else bad.push(x);
      }
      continue;
    }
    const f = form.elements[name];
    if (!f) bad.push(name);
    else if (f.type === 'checkbox') f.checked = v;
    else { f.value = v; if (f.value !== String(v)) bad.push(name); }
  }
  return bad;
})"""
STATE = """({
  form: readForm(), message: document.getElementById('form-msg').textContent,
  match: document.getElementById('match-list').innerHTML, calls: window.__calls.length,
  saved: JSON.parse(localStorage.getItem('scholarfit.input') || 'null'),
  answers: JSON.parse(localStorage.getItem('scholarfit.answers') || 'null'),
})"""
LAYOUT = """(() => {
  const hit = (a, b) => a.left < b.right - 0.5 && b.left < a.right - 0.5 && a.top < b.bottom - 0.5 && b.top < a.bottom - 0.5;
  const badges = [...document.querySelectorAll('.use-badge')], out = [];
  for (const badge of badges) {
    const r = badge.getBoundingClientRect(), name = badge.dataset.unit;
    const box = badge.closest('fieldset, h3').getBoundingClientRect();
    if (!r.width) out.push(name + ': 안 보임');
    if (r.height > parseFloat(getComputedStyle(badge).fontSize) * 2.2) out.push(name + ': 두 줄로 바뀜');
    if (r.right > box.right + 0.5 || r.left < box.left - 0.5 || badge.scrollWidth > badge.clientWidth + 1)
      out.push(name + ': 칸 밖으로 넘침');
    for (const x of document.querySelectorAll('input, select, .use-badge'))
      if (x !== badge && x.getBoundingClientRect().width && hit(r, x.getBoundingClientRect()))
        out.push(name + ': 다른 요소와 겹침 ' + (x.name || x.dataset.unit));
    const walk = document.createTreeWalker(badge.parentElement, NodeFilter.SHOW_TEXT);
    for (let t; (t = walk.nextNode());) {
      if (badge.contains(t) || !t.textContent.trim()) continue;
      const range = document.createRange(); range.selectNodeContents(t);
      if ([...range.getClientRects()].some(q => hit(r, q))) out.push(name + ': 글자와 겹침');
    }
  }
  for (const row of document.querySelectorAll('.box .row')) {
    const tops = new Set([...row.querySelectorAll('input, select')].map(f => Math.round(f.getBoundingClientRect().top)));
    if (tops.size > 1) out.push('한 줄의 입력 칸 높이가 어긋남: ' + row.textContent.trim().slice(0, 20));
  }
  if (document.documentElement.scrollWidth > window.innerWidth) out.push('가로 스크롤 생김');
  return { badges: badges.length, problems: out };
})()"""
STRUCTURE = """(fields => {
  const form = document.getElementById('profile-form'), more = document.getElementById('more-fields');
  const unitOf = f => Object.keys(fields).find(u => fields[u].includes(f.name));
  const sections = {};
  const grids = { '필수': form.querySelector(':scope > .fields'), '권장': more.querySelector('.fields') };
  for (const [tier, grid] of Object.entries(grids))
    sections[tier] = [...grid.querySelectorAll(':scope > fieldset')].map(box =>
      [...new Set([...box.querySelectorAll('input, select')].map(unitOf).filter(Boolean))]);
  return {
    sections,
    badges: [...document.querySelectorAll('.use-badge')].map(b => [b.dataset.unit, b.textContent]),
    note: (form.querySelector('.group-note') || {}).textContent || '',
    special: [...form.querySelectorAll('input[name=special]')].map(i => i.value),
    lastCheck: [...form.querySelectorAll('.special input[type=checkbox]')].pop().name,
    summary: more.querySelector('summary').textContent.replace(/\\s+/g, ' ').trim(),
  };
})"""


class CDP:
    """브라우저 개발자 도구 프로토콜(websocket) 최소 클라이언트."""

    def __init__(self, url):
        u = urlparse(url)
        self.sock = socket.create_connection((u.hostname, u.port), timeout=60)
        self.stream = self.sock.makefile("rb")
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f"GET {u.path} HTTP/1.1\r\nHost: {u.netloc}\r\nUpgrade: websocket\r\n"
                           f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        if b" 101 " not in self.stream.readline():
            raise RuntimeError("브라우저 연결 실패")
        while self.stream.readline() not in (b"\r\n", b""):
            pass
        self.n = 0

    def _send(self, data, opcode=1):
        mask, n = os.urandom(4), len(data)
        head = bytearray([0x80 | opcode])
        if n < 126:
            head.append(0x80 | n)
        elif n < 65536:
            head += bytes([0x80 | 126]) + n.to_bytes(2, "big")
        else:
            head += bytes([0x80 | 127]) + n.to_bytes(8, "big")
        self.sock.sendall(bytes(head) + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def _receive(self):
        message = bytearray()
        while True:
            b1, b2 = self.stream.read(2)
            n = b2 & 0x7F
            if n >= 126:
                n = int.from_bytes(self.stream.read(2 if n == 126 else 8), "big")
            payload, op = self.stream.read(n), b1 & 0x0F
            if op == 8:
                raise ConnectionError("브라우저가 연결을 닫았습니다")
            if op == 9:
                self._send(payload, 10)
            elif op != 10:
                message += payload
                if b1 & 0x80:
                    return json.loads(message)

    def call(self, method, **params):
        self.n += 1
        self._send(json.dumps(dict(id=self.n, method=method, params=params)).encode())
        while True:
            m = self._receive()
            if m.get("id") == self.n:
                if "error" in m:
                    raise RuntimeError(f"{method}: {m['error']}")
                return m.get("result", {})


class Page:
    def __init__(self, cdp, url):
        self.cdp, self.url = cdp, url
        cdp.call("Page.enable")
        cdp.call("Page.addScriptToEvaluateOnNewDocument", source=RECORDER)

    def js(self, expression):
        r = self.cdp.call("Runtime.evaluate", expression=expression, returnByValue=True, awaitPromise=True)
        if "exceptionDetails" in r:
            raise RuntimeError(f"화면 스크립트 오류: {r['exceptionDetails'].get('exception', {}).get('description')}")
        return r["result"].get("value")

    def wait(self, expression, seconds=20):
        end = time.time() + seconds
        while time.time() < end:
            try:
                if self.js(expression):
                    return
            except RuntimeError:
                pass                      # 페이지가 바뀌는 중
            time.sleep(0.05)
        raise TimeoutError(expression)

    def load(self, width=1280):
        self.cdp.call("Emulation.setDeviceMetricsOverride", width=width, height=900, deviceScaleFactor=1,
                      mobile=width < 500)
        self.js("window.__old = true")
        self.cdp.call("Page.navigate", url=self.url)
        self.wait("!window.__old && document.readyState === 'complete' && "
                  "!!document.querySelector('#open-list ul') && !document.querySelector('#match-list .dots')")

    def fresh(self, width=1280):
        self.load(width)
        self.js("localStorage.clear()")
        self.load(width)

    def fill(self, values):
        bad = self.js(f"{FILL}({json.dumps(values, ensure_ascii=False)})")
        if bad:
            raise RuntimeError(f"화면에 없는 칸이나 선택지: {bad}")

    def submit(self):
        before = self.js("window.__calls.length")
        self.js("document.querySelector('#profile-form button[type=submit]').click()")
        if not self.js("document.getElementById('form-msg').textContent"):
            self.wait(f"window.__calls.length > {before} && !document.querySelector('#match-list .dots')")

    def state(self):
        return self.js(STATE)

    def shot(self, path, selector=".form-panel"):
        r = self.js(f"(r => ({{x: r.left + scrollX, y: r.top + scrollY, width: r.width, height: r.height}}))"
                    f"(document.querySelector('{selector}').getBoundingClientRect())")
        data = self.cdp.call("Page.captureScreenshot", format="png", captureBeyondViewport=True,
                             clip=dict(r, scale=1))["data"]
        Path(path).write_bytes(base64.b64decode(data))
        print(f"  스크린샷: {Path(path).resolve()}")


def start_browser(path):
    exe = path or next((b for b in BROWSERS if Path(b).exists()), None) or shutil.which("chromium")
    if not exe:
        raise SystemExit("Edge나 Chrome을 찾지 못했습니다. --browser <실행 파일 경로>를 주세요.")
    profile = Path(tempfile.mkdtemp(prefix="scholarfit-ui-"))
    proc = subprocess.Popen([exe, "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={profile}",
                             "--no-first-run", "--disable-gpu", "--hide-scrollbars", "about:blank"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    active = profile / "DevToolsActivePort"
    end = time.time() + 30
    while time.time() < end:
        if active.exists() and active.read_text().strip():
            port = active.read_text().split()[0]
            pages = [t for t in json.load(urlopen(f"http://127.0.0.1:{port}/json/list"))
                     if t["type"] == "page" and t["url"] == "about:blank"]
            if pages:
                return proc, profile, CDP(pages[0]["webSocketDebuggerUrl"])
        time.sleep(0.2)
    proc.kill()
    raise SystemExit("브라우저가 시작되지 않았습니다.")


def start_server():
    class Quiet(S.Handler):
        def log_message(self, *args):
            pass
    Quiet.store = S.Store(str(ROOT / "evaluation/demo50_sources.csv"), str(ROOT / "evaluation/rules/demo50-haiku"),
                          TODAY, today_set=True)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Quiet)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, Quiet.store


def matching(page, store):
    """프로필마다: 화면이 서버로 보낸 값, 받은 결과, 결과 영역, 저장값 + 같은 입력의 48건 전체 판정."""
    out = {}
    for name, values in PROFILES.items():
        page.fresh()
        page.fill(values)
        page.submit()
        st = page.state()
        call = page.js("window.__calls[0]")
        inp = call["body"]["input"]
        prof, answers = S.to_profile(inp), S.answers_of(inp)
        out[name] = dict(
            request=call["body"], response=call["res"],
            all_notices=[store.judge(n, prof, answers) for _, n in sorted(store.notices.items())],
            screen=dict(message=st["message"], match=st["match"], saved=st["saved"]))
    return json.loads(json.dumps(out, ensure_ascii=False))


def behaviors(page):
    """지시서 B-5의 동작 항목. 수정 전후에 같아야 하는 것만 담는다."""
    out = {}
    page.fresh()
    page.submit()
    out["빈칸 제출"] = page.state()

    page.fresh()
    page.fill(PROFILES["성적 높음·소득 낮음"])
    page.submit()
    page.js("localStorage.setItem('scholarfit.answers', JSON.stringify({'가상 질문': true}))")
    page.js("document.getElementById('reset-btn').click()")
    out["초기화"] = page.state()

    for label, values in [("해당 없음만 체크", dict(special_none=True)),
                          ("특수 사정과 해당 없음 함께 체크", dict(special=["장애"], special_none=True))]:
        page.fresh()
        page.fill(values)
        page.submit()
        out[label] = dict(page.state(), request=page.js("window.__calls[0].body"),
                          response=page.js("window.__calls[0].res"))

    for label, values in [("범위 밖 성적", dict(gpa_last="4.4", gpa_scale="4.3")),
                          ("범위 밖 학기 수", dict(semesters="20")),
                          ("시·도 없이 시·군·구", dict(guard_sigungu="성남시"))]:
        page.fresh()
        page.fill(values)
        page.submit()
        out[label] = page.state()

    page.fresh()
    page.fill(PROFILES["성적 높음·소득 낮음"])
    page.submit()
    page.load()                                        # 다시 방문: 저장값 복원
    out["저장값 복원"] = dict(page.state(), request=page.js("window.__calls[0].body"))
    return json.loads(json.dumps(out, ensure_ascii=False))


def restore_opening(page):
    """다시 방문했을 때 접힌 영역: 그 안에 기본값이 아닌 저장값이 있을 때만 펼쳐진다."""
    problems, seen = [], []
    cases = [("접힌 영역 밖의 칸만", dict(status="재학"), False),
             ("권장으로 옮긴 캠퍼스", PROFILES["대부분 빈칸"], True),
             ("권장으로 옮긴 지원구간", dict(income="2"), True),
             ("특수 사정 체크", dict(special=["장애"]), True)]
    for label, values, expected in cases:
        page.fresh()
        page.fill(values)
        page.submit()
        page.load()
        opened = page.js("document.getElementById('more-fields').open")
        seen.append(f"{label}: {'펼침' if opened else '접힘'}")
        if opened != expected:
            problems.append(f"{label}: {'펼쳐져야' if expected else '접혀 있어야'} 하는데 아님")
    return problems, seen


def numbers(page):
    """배지 숫자, 필수 안내문의 건수, 권장 항목 수, 구역과 순서를 CSV와 대조한다."""
    with open(HERE / "field_contribution.csv", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    units = [r for r in rows if r["unit"] in UNIT_FIELDS]       # CSV 순서 = 기여도 내림차순
    page.fresh()
    got = page.js(f"{STRUCTURE}({json.dumps(UNIT_FIELDS, ensure_ascii=False)})")
    problems = []
    want = {r["unit"]: f"공고 {r['badge_pct']}%가 확인" for r in rows
            if (r["unit"] in UNIT_FIELDS or r["unit"] == GROUP) and r["notice_count"] != "0"}
    have = {}
    for unit, text in got["badges"]:
        if unit in have:
            problems.append(f"배지 중복: {unit}")
        have[unit] = text
    for unit in sorted(set(want) | set(have)):
        if want.get(unit) != have.get(unit):
            problems.append(f"{unit}: CSV {want.get(unit)!r} / 화면 {have.get(unit)!r}")
    for tier, boxes in got["sections"].items():
        expected = [r["unit"] for r in units if r["new_tier"] == tier]
        shown = [u for box in boxes for u in box]
        if sorted(shown) != sorted(expected):
            problems.append(f"{tier} 구역 항목: CSV {expected} / 화면 {shown}")
        # 상자 순서: 상자 안에서 가장 높은 단위의 순위
        ranks = [min(expected.index(u) for u in box if u in expected) for box in boxes if set(box) & set(expected)]
        if ranks != sorted(ranks):
            problems.append(f"{tier} 구역 순서가 기여도순이 아님: {boxes}")
    n = rows[0]["population_n"]
    if f"{n}건" not in got["note"] or "30%" not in got["note"]:
        problems.append(f"필수 안내문에 30%·{n}건이 없음: {got['note']!r}")
    optional = sum(r["new_tier"] == "권장" for r in units)
    if f"권장 정보 {optional}개" not in got["summary"]:
        problems.append(f"접힌 제목 줄의 항목 수가 {optional}개가 아님: {got['summary']!r}")
    prefix = "특수 사정: "
    special = [r["unit"][len(prefix):] for r in rows if r["unit"].startswith(prefix)]
    if got["special"] != special:
        problems.append(f"특수 사정 순서: CSV {special} / 화면 {got['special']}")
    if got["lastCheck"] != "special_none":
        problems.append("'해당 없음'이 특수 사정의 맨 끝이 아님")
    return problems, len(have)


def layout(page, shots=None, prefix=""):
    problems = []
    for width in LAYOUT_WIDTHS:
        page.fresh(width)
        if shots and width in LAYOUT_WIDTHS[:2]:
            page.shot(shots / f"{prefix}_{width}_closed.png")
        page.js("document.getElementById('more-fields') && (document.getElementById('more-fields').open = true)")
        got = page.js(LAYOUT)
        problems += [f"폭 {width}px: {p}" for p in got["problems"]]
        print(f"  폭 {width}px: 배지 {got['badges']}개, 문제 {len(got['problems'])}건")
        if shots and width in LAYOUT_WIDTHS[:2]:
            page.shot(shots / f"{prefix}_{width}_open.png")
    return problems


def differences(a, b, path=""):
    if type(a) is type(b) and isinstance(a, dict):
        return [d for k in sorted(set(a) | set(b)) for d in differences(a.get(k), b.get(k), f"{path}/{k}")]
    if type(a) is type(b) and isinstance(a, list) and len(a) == len(b):
        return [d for i, (x, y) in enumerate(zip(a, b)) for d in differences(x, y, f"{path}/{i}")]
    return [] if a == b else [f"{path}: 기준 {str(a)[:80]!r} / 지금 {str(b)[:80]!r}"]


def unordered_special(x):
    """특수 사정 목록만 정렬한 사본 (화면의 체크박스 순서가 바뀌면 목록 순서도 바뀐다)."""
    if isinstance(x, dict):
        return {k: sorted(v) if k in SPECIAL_LISTS and isinstance(v, list) else unordered_special(v) for k, v in x.items()}
    return [unordered_special(v) for v in x] if isinstance(x, list) else x


def same_except_order(base, now, title):
    """특수 사정 목록 순서를 뺀 차이를 돌려주고, 순서만 다른 곳이 있으면 알려 준다."""
    real = differences(unordered_special(base), unordered_special(now))
    reordered = len(differences(base, now)) - len(real)
    note = f"    {title}: 특수 사정 목록의 순서만 다른 값 {reordered}곳 (체크박스 순서 변경)" if reordered > 0 else ""
    return real, note


def source_digests():
    return {f: hashlib.sha256((ROOT / "web/static" / f).read_bytes()).hexdigest()[:16]
            for f in ("index.html", "app.js", "common.js", "style.css")}


def report(title, problems):
    print(f"[{'통과' if not problems else '실패'}] {title}")
    for p in problems[:15]:
        print(f"    {p}")
    return not problems


def main():
    ap = argparse.ArgumentParser(description="입력 폼 UI 회귀 검사")
    ap.add_argument("--save", action="store_true", help="UI를 고치기 전에: 기준 결과 저장")
    ap.add_argument("--force", action="store_true", help="--save로 기존 기준 파일을 덮어쓴다")
    ap.add_argument("--shots", help="스크린샷 폴더")
    ap.add_argument("--browser", help="Edge 또는 Chrome 실행 파일")
    a = ap.parse_args()
    if a.save and BASELINE.exists() and not a.force:
        raise SystemExit(f"기준 파일이 이미 있습니다: {BASELINE} (수정 전 화면이 맞으면 --force)")
    if not a.save and not BASELINE.exists():
        raise SystemExit("기준 파일이 없습니다. UI를 고치기 전 상태에서 --save를 먼저 실행하세요.")
    shots = Path(a.shots) if a.shots else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)

    httpd, store = start_server()
    proc, profile, cdp = start_browser(a.browser)
    try:
        page = Page(cdp, f"http://127.0.0.1:{httpd.server_address[1]}/")
        page.load()
        result = dict(matching=matching(page, store), behaviors=behaviors(page))
        if a.save:
            data = dict(today=TODAY.isoformat(), sources=source_digests(), profiles=PROFILES,
                        layout=layout(page, shots, "before"), **result)
            BASELINE.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
            print(f"기준 저장: {BASELINE}")
            for name, m in result["matching"].items():
                count = {}
                for r in m["response"]["results"]:
                    count[r["status"]] = count.get(r["status"], 0) + 1
                print(f"  {name}: 진행 중 {len(m['response']['results'])}건 {count}")
            return
        base = json.loads(BASELINE.read_text(encoding="utf-8"))
        real, note = same_except_order(base["matching"], result["matching"], "회귀")
        ok = [report(f"1. 회귀: 프로필 {len(PROFILES)}개의 보낸 값·매칭 결과·48건 판정·결과 영역이 기준과 같음", real)]
        if note:
            print(note)
        found = layout(page, shots, "after")
        ok.append(report(f"2. 화면: 폭 {LAYOUT_WIDTHS}px에서 배지 줄바꿈·겹침 등 새 문제 없음",
                         [p for p in found if p not in base["layout"]]))
        for p in base["layout"]:
            print(f"    수정 전부터 있던 문제 ({'그대로' if p in found else '사라짐'}): {p}")
        problems, badges = numbers(page)
        ok.append(report(f"3. 숫자 대조: 배지 {badges}개·안내문·구역·순서가 CSV와 같음", problems))
        opening, seen = restore_opening(page)
        real, note = same_except_order(base["behaviors"], result["behaviors"], "동작")
        ok.append(report("4. 동작: 빈칸 제출·초기화·해당 없음·입력 검사·저장값 복원이 같음", real + opening))
        if note:
            print(note)
        print("    접힌 영역 복원: " + " / ".join(seen))
        if not all(ok):
            raise SystemExit(1)
    finally:
        try:
            cdp.call("Browser.close")
            proc.wait(timeout=10)
        except Exception:                     # 이미 닫혔으면 그만
            proc.kill()
        httpd.shutdown()
        httpd.server_close()
        shutil.rmtree(profile, ignore_errors=True)


if __name__ == "__main__":
    main()
