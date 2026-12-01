// 메인 페이지: 입력 → 맞춤 장학금, 진행 중 공고 목록
const form = document.getElementById("profile-form");
const msg = document.getElementById("form-msg");
const matchBox = document.getElementById("match-list");
const openBox = document.getElementById("open-list");
const EMPTY_MATCH = matchBox.innerHTML;

const SIDO = ["서울", "부산", "대구", "인천", "광주", "대전", "울산", "세종", "경기", "강원",
  "충북", "충남", "전북", "전남", "경북", "경남", "제주"];
for (const sel of form.querySelectorAll("select[data-sido]")) {
  sel.append(el("option", { value: "" }, "시·도 선택"), ...SIDO.map(s => el("option", {}, s)));
}

const LIMITS = {
  semesters: [0, 16, "마친 학기 수"], gpa_last: [0, 4.5, "직전 학기 평점"], gpa_total: [0, 4.5, "전체 평점"],
  pct_last: [0, 100, "직전 백분율"], pct_total: [0, 100, "전체 백분율"], credits_last: [0, 30, "직전 학기 이수학점"],
  self_years: [0, 100, "본인 거주 기간"], guard_years: [0, 100, "보호자 거주 기간"],
};

function readForm() {
  const input = {};
  for (const f of form.elements) {
    if (!f.name) continue;
    if (f.type === "checkbox" && f.name === "special") {
      input.special = input.special || [];
      if (f.checked) input.special.push(f.value);
    } else if (f.type === "checkbox") {
      input[f.name] = f.checked;
    } else {
      input[f.name] = String(f.value).trim();
    }
  }
  return input;
}

function writeForm(input) {
  for (const f of form.elements) {
    if (!f.name || !(f.name in (input || {}))) continue;
    if (f.type === "checkbox" && f.name === "special") f.checked = (input.special || []).includes(f.value);
    else if (f.type === "checkbox") f.checked = !!input[f.name];
    else f.value = input[f.name];
  }
}

function validate(input) {
  const scale = Number(input.gpa_scale || 4.5);
  for (const [k, [lo, hi, label]] of Object.entries(LIMITS)) {
    if (!input[k]) continue;
    const v = Number(input[k]);
    const max = k.startsWith("gpa_") ? scale : hi;
    if (!Number.isFinite(v) || v < lo || v > max) return `${label}은(는) ${lo}~${max} 사이로 입력해 주세요.`;
  }
  for (const [p, label] of [["self", "본인"], ["guard", "보호자"], ["hs", "출신 고교"]]) {
    if (input[`${p}_sigungu`] && !input[`${p}_sido`]) return `${label} 주소의 시·도를 골라 주세요.`;
  }
  return "";
}

// 무한이가 말하는 상태 카드 (찾는 중, 결과 요약, 결과 없음)
function mascotCard(img, alt, title, sub, extra) {
  return el("div", { class: "mascot-card" },
    el("img", { src: `img/${img}`, alt, width: 77, height: 140 }),
    el("div", {}, el("div", { class: "mc-title" }, title), sub ? el("div", { class: "mc-sub" }, sub) : "", extra || ""));
}

async function runMatch(input) {
  matchBox.replaceChildren(mascotCard("muhan-walk.png", "걸어가는 무한이", "장학금 찾으러 가는 중…",
    "진행 중인 공고의 조건을 확인하고 있어요", el("div", { class: "dots", "aria-hidden": "true" }, el("i"), el("i"), el("i"))));
  try {
    const data = await api("/api/match", { input: withAnswers(input) });
    showToday(data);
    const kept = data.results.filter(r => r.status === "추천" || r.status === "확인 필요");
    // 제목의 캠퍼스 태그가 내 캠퍼스와 다른 공고: 빼지 않고 맨 아래 따로 (태그 의미는 장학팀 확인 전)
    const mine = kept.filter(r => !r.other_campus);
    const other = kept.filter(r => r.other_campus);
    const rec = mine.filter(r => r.status === "추천");
    const check = mine.filter(r => r.status === "확인 필요");
    const excluded = data.results.filter(r => r.status === "제외").length;
    const parts = [];
    if (rec.length || check.length) {
      const head = [rec.length ? `지원 가능 ${rec.length}건` : "", check.length ? `확인하면 될 공고 ${check.length}건` : ""]
        .filter(Boolean).join(", ") + "!";
      parts.push(mascotCard("muhan-excited.png", "두근두근 무한이", head,
        rec.length ? "마감이 가까운 순서로 정리했어요" : "조건만 확인하면 지원할 수 있을지도 몰라요"));
    }
    if (rec.length) {
      parts.push(el("div", { class: "group-title" }, "지원 가능 ", el("span", { class: "count" }, `${rec.length}건`)));
      parts.push(noticeList(rec, data.today));
    }
    if (check.length) {
      parts.push(el("div", { class: "group-title" }, "조건 확인 필요 ", el("span", { class: "count" }, `${check.length}건`)));
      parts.push(noticeList(check, data.today));
    }
    if (other.length) {
      parts.push(el("div", { class: "group-title" }, "다른 캠퍼스 공고 ", el("span", { class: "count" }, `${other.length}건`)));
      parts.push(el("p", { class: "note tight" },
        "제목의 캠퍼스 태그가 소속 캠퍼스와 다릅니다. 지원할 수 있는지 원문을 확인하세요."));
      parts.push(noticeList(other, data.today));
    }
    if (!parts.length) parts.push(mascotCard("muhan-walk.png", "걸어가는 무한이", "지금은 맞는 공고가 없어요",
      "새 공고가 올라오면 다시 찾아봐 줘. 오른쪽의 진행 중 공고도 둘러볼 수 있어요"));
    if (excluded) parts.push(el("p", { class: "note" }, `조건이 맞지 않는 공고 ${excluded}건은 뺐습니다.`));
    matchBox.replaceChildren(...parts);
  } catch (e) {
    matchBox.replaceChildren(el("div", { class: "empty" }, "추천 결과를 불러오지 못했습니다. 서버가 켜져 있는지 확인해 주세요."));
  }
}

async function loadOpen() {
  try {
    const data = await api("/api/notices");
    showToday(data);
    const dated = data.notices.filter(n => n.deadline);
    const undated = data.notices.filter(n => !n.deadline);
    document.getElementById("open-sub").textContent =
      `${data.today} 기준 마감일이 지나지 않은 공고 ${dated.length}건` +
      (undated.length ? `, 마감일을 찾지 못한 공고 ${undated.length}건(맨 아래, "마감일 확인 필요")입니다.` : "입니다.");
    if (!data.notices.length) {
      openBox.replaceChildren(el("div", { class: "empty" }, "지금 진행 중인 공고가 없습니다."));
      return;
    }
    // 마감이 가까운 공고만 먼저 보여 주고, 나머지는 버튼으로 펼친다 (마감일을 못 찾은 공고는 서버가 맨 뒤로 보낸다)
    const FIRST = 8;
    openBox.replaceChildren(noticeList(data.notices.slice(0, FIRST), data.today));
    if (data.notices.length > FIRST) {
      const more = el("button", { type: "button", class: "more-btn" }, `전체 ${data.notices.length}건 보기`);
      more.addEventListener("click", () => openBox.replaceChildren(noticeList(data.notices, data.today)));
      openBox.append(more);
    }
  } catch (e) {
    openBox.replaceChildren(el("div", { class: "empty" }, "공고를 불러오지 못했습니다. 서버가 켜져 있는지 확인해 주세요."));
  }
}

form.addEventListener("submit", ev => {
  ev.preventDefault();
  const input = readForm();
  const err = validate(input);
  msg.textContent = err;
  if (err) return;
  if (!hasAnyValue(input)) {
    msg.textContent = "한 칸 이상 입력해 주세요.";
    return;
  }
  saveInput(input);
  runMatch(input);
});

document.getElementById("reset-btn").addEventListener("click", () => {
  form.reset();
  msg.textContent = "";
  clearInput();
  clearAnswers();                 // 공고 상세에서 질문에 한 답도 내 정보이므로 함께 지운다
  matchBox.innerHTML = EMPTY_MATCH;
});

// 저장된 입력이 있으면 되살린다 (상세 페이지에서 돌아왔을 때, 다시 방문했을 때)
const saved = loadInput();
if (hasAnyValue(saved)) {
  writeForm(saved);
  // 접어 둔 권장 정보·특수 사정에 저장된 값이 있으면 펼쳐서 보여 준다
  const more = document.getElementById("more-fields");
  if (more && [...more.querySelectorAll("input, select")].some(f => !DEFAULT_ONLY.has(f.name) && (f.type === "checkbox" ? f.checked : f.value)))
    more.open = true;
  runMatch(saved);
}
loadOpen();
