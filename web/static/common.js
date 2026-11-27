// 두 페이지가 같이 쓰는 도구
// 입력값, 질문에 한 답, 체크 기록은 이 브라우저의 localStorage에만 저장한다 (서버에는 저장하지 않음)
const INPUT_KEY = "scholarfit.input";
const ANSWER_KEY = "scholarfit.answers";      // {"질문 문장": true/false} — 같은 질문이면 모든 공고에 적용
const CHECK_KEY = id => `scholarfit.check.${id}`;
const DEFAULT_ONLY = new Set(["gpa_scale", "system"]);      // 기본값이 있는 칸은 "입력함"으로 세지 않는다

function storeGet(key) {
  try { return JSON.parse(localStorage.getItem(key) || "null"); } catch (e) { return null; }
}
function storeSet(key, value) {
  try { localStorage.setItem(key, JSON.stringify(value)); } catch (e) { /* 저장 불가: 무시 */ }
}
function storeDel(key) {
  try { localStorage.removeItem(key); } catch (e) { /* 무시 */ }
}

const saveInput = input => storeSet(INPUT_KEY, input);
const loadInput = () => storeGet(INPUT_KEY);
const clearInput = () => storeDel(INPUT_KEY);
const loadAnswers = () => storeGet(ANSWER_KEY) || {};
const saveAnswers = a => storeSet(ANSWER_KEY, a);
const clearAnswers = () => storeDel(ANSWER_KEY);
// 서버로 보내는 입력: 폼 값 + 질문에 한 답
const withAnswers = input => ({ ...input, answers: loadAnswers() });

function hasAnyValue(input) {
  return !!input && Object.entries(input).some(([k, v]) =>
    !DEFAULT_ONLY.has(k) && (Array.isArray(v) ? v.length > 0 : v !== "" && v != null && v !== false));
}

async function api(path, body) {
  const opt = body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {};
  const res = await fetch(path, opt);
  if (!res.ok) throw new Error(`${res.status}`);
  return res.json();
}

function el(tag, attrs = {}, ...children) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === false || v == null) continue;
    if (k === "class") n.className = v;
    else if (k === "checked") n.checked = !!v;
    else n.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c === "" || c == null) continue;
    n.append(c instanceof Node ? c : document.createTextNode(c));
  }
  return n;
}

// "2026-12-11 23:59" → "2026년 12월 11일 23:59", 시각이 00:00이면 날짜만
function fmtDeadline(s) {
  if (!s) return "마감일 확인 필요 (원문 확인)";
  const [d, t] = s.split(" ");
  const [y, m, day] = d.split("-").map(Number);
  return `${y}년 ${m}월 ${day}일` + (t && t !== "00:00" ? ` ${t}` : "");
}
function dday(deadline, today) {
  if (!deadline) return "";
  const a = new Date(deadline.slice(0, 10) + "T00:00:00");
  const b = new Date(today + "T00:00:00");
  const n = Math.round((a - b) / 86400000);
  return n === 0 ? "D-day" : n > 0 ? `D-${n}` : `마감 ${-n}일 지남`;
}

// 항목 문장 → 짧은 키 (체크 기록용)
function textKey(s) {
  let h = 5381;
  for (let i = 0; i < s.length; i++) h = ((h * 33) ^ s.charCodeAt(i)) >>> 0;
  return h.toString(36);
}

// 마감까지 남은 날 수 (마감일이 없으면 null)
function daysLeft(deadline, today) {
  if (!deadline) return null;
  const a = new Date(deadline.slice(0, 10) + "T00:00:00");
  const b = new Date(today + "T00:00:00");
  return Math.round((a - b) / 86400000);
}

// D-day 칩. 마감 3일 이내는 무당이가 붙은 빨간 칩 (마감 임박 알림)
const URGENT_DAYS = 3;
function ddayChip(deadline, today) {
  const n = daysLeft(deadline, today);
  if (n == null) return "";
  if (n >= 0 && n <= URGENT_DAYS)
    return el("span", { class: "chip urgent", title: "마감 임박" },
      el("img", { src: "img/moodang.png", alt: "", width: 16, height: 22 }), dday(deadline, today));
  return el("span", { class: "chip dday" }, dday(deadline, today));
}

const STATUS_CHIP = { "추천": ["ok", "지원 가능"], "확인 필요": ["warn", "확인 필요"], "제외": ["bad", "조건 불충족"] };

// 공고 카드 목록: 제목, 지원 내용 한 줄, D-day, (판정이 있으면) 상태 칩과 확인할 것 개수
function noticeList(rows, today) {
  return el("ul", { class: "notices" }, rows.map(r => {
    const n = daysLeft(r.deadline, today);
    const asks = (r.open ? r.open.length : 0) + (r.cautions ? r.cautions.length : 0);
    const meta = [r.benefit, r.status === "확인 필요" && asks ? `확인할 것 ${asks}개` : ""].filter(Boolean).join(" · ");
    const chip = r.status ? STATUS_CHIP[r.status] : null;
    return el("li", { class: n != null && n >= 0 && n <= URGENT_DAYS ? "hot" : "" },
      el("a", { href: `notice.html?id=${encodeURIComponent(r.id)}` },
        el("span", { class: "n-body" },
          el("span", { class: "n-title" }, r.title),
          meta ? el("span", { class: "n-meta" }, meta) : ""),
        el("span", { class: "n-chips" },
          r.deadline === "" ? el("span", { class: "tag warn" }, "마감일 확인 필요") : ddayChip(r.deadline, today),
          chip ? el("span", { class: `chip ${chip[0]}` }, chip[1]) : "")));
  }));
}

function titleList(rows) {
  return el("ul", { class: "titles" },
    rows.map(r => el("li", {}, el("a", { href: `notice.html?id=${encodeURIComponent(r.id)}` }, r.title))));
}

// --today로 기준일을 바꿔 띄웠으면 머리글에 "시연용 기준일"을 보여 준다 (오늘 날짜와 헷갈리지 않게)
function showToday(d) {
  if (!d || !d.today_set || document.querySelector(".today-badge")) return;
  document.querySelector("header.top .wrap").append(
    el("span", { class: "today-badge", title: "서버를 --today 옵션으로 띄웠습니다" }, `기준일 ${d.today} (시연용)`));
}
