// 두 페이지가 같이 쓰는 도구
// 입력값과 체크 기록은 이 브라우저의 localStorage에만 저장한다 (서버에는 저장하지 않음)
const INPUT_KEY = "scholarfit.input";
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
  if (!s) return "마감일 미확인";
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

function titleList(rows) {
  return el("ul", { class: "titles" },
    rows.map(r => el("li", {}, el("a", { href: `notice.html?id=${encodeURIComponent(r.id)}` }, r.title))));
}
