// 공고 상세 페이지: notice.html?id=<공지 번호>
// 지원 자격·제출 서류처럼 학생이 판단하거나 해야 하는 항목은 체크박스로 보여 준다.
//  - 입력한 정보로 충족이 확인되는 항목은 자동으로 체크한다 ("자동 체크").
//  - 사용자가 직접 바꾼 체크는 이 브라우저에 저장되고, 자동 체크보다 우선한다.
const box = document.getElementById("content");
const id = new URLSearchParams(location.search).get("id");
const NEEDS_INPUT = ["입력 필요: ", "입력하면 확인: "];

// 항목 문장 앞에 이름표(합친 섹션의 원래 항목)와 적용 대상을 붙인다
// 택1 = "다음 중 하나만 충족하면 되는" 조건 묶음의 한 선택지 (예: 평점 3.0 이상 / 본인이 장애인)
function factText(it) {
  return el("span", {},
    it.tag ? el("span", { class: "tag label" }, it.tag) : "",
    it.alt ? el("span", { class: "tag label", title: "같은 묶음의 조건 중 하나만 충족하면 됩니다" }, "택1") : "",
    it.scope ? el("span", { class: "scope" }, `[${it.scope}]`) : "",
    it.text);
}

function list(items) {
  return el("ul", {}, items.map(t => el("li", {}, t)));
}

// 예/아니오로 답할 수 있는 질문 한 줄. 답하면 onAnswer(질문, true/false)로 다시 판정한다.
function askItem(q, onAnswer) {
  const yes = el("button", { type: "button" }, "예");
  const no = el("button", { type: "button" }, "아니오");
  yes.addEventListener("click", () => onAnswer(q, true));
  no.addEventListener("click", () => onAnswer(q, false));
  return el("li", {}, q, el("span", { class: "answer" }, yes, no));
}

// 질문 목록: 답할 수 있는 질문(unanswered)에는 예/아니오 버튼을 단다
function askList(items, unanswered, onAnswer) {
  return el("ul", {}, items.map(t => unanswered.has(t) ? askItem(t, onAnswer) : el("li", {}, t)));
}

// 입력한 정보가 있으면 이 공고에 대한 판정을 위에 보여 준다
function verdictPanel(r, onAnswer) {
  const questions = r.questions || [];
  const unanswered = new Set(questions.filter(x => x.answer === null).map(x => x.q));
  const answered = questions.filter(x => x.answer !== null);
  const chip = { "추천": ["ok", "지원 가능"], "확인 필요": ["warn", "조건 확인 필요"], "제외": ["bad", "조건 불충족"] }[r.status]
    || ["bad", r.status];
  const panel = el("section", { class: "panel verdict" },
    el("h2", {}, "내 정보로 본 결과 ", el("span", { class: `chip ${chip[0]}` }, chip[1])));
  if (r.other_campus)
    panel.append(el("p", { class: "callout" },
      `제목에 [${r.campus_tag}] 태그가 있어 소속 캠퍼스와 다를 수 있습니다. 지원할 수 있는지 원문을 확인하세요.`));
  if (!r.deadline)
    panel.append(el("p", { class: "callout" }, "공지에서 마감일을 찾지 못했습니다. 원문에서 마감일을 꼭 확인하세요."));
  // 제외가 아닌데 reasons가 있으면: 특정 대상에만 걸리는 조건이라 엔진이 보류한 것
  if (r.reasons.length)
    panel.append(el("h3", {}, r.status === "제외" ? "맞지 않는 조건" : "해당 대상이면 맞지 않는 조건 (대상인지 확인하세요)"),
      list(r.reasons));
  const inputs = r.open.filter(q => NEEDS_INPUT.some(p => q.startsWith(p)));
  const asks = r.open.filter(q => !inputs.includes(q));
  if (inputs.length) panel.append(el("h3", {}, "더 입력하면 확인할 수 있는 정보"),
    list(inputs.map(q => q.replace("입력 필요: ", ""))));
  if (unanswered.size) panel.append(el("p", { class: "sub tight" },
    "예/아니오로 답하면 바로 다시 판정합니다. 답은 이 브라우저에만 저장되고, 같은 질문이 있는 다른 공고에도 적용됩니다."));
  if (asks.length) panel.append(el("h3", {}, "직접 확인할 조건"), askList(asks, unanswered, onAnswer));
  if (r.cautions.length) panel.append(el("h3", {}, "해당하면 지원할 수 없는 조건"),
    askList(r.cautions, unanswered, onAnswer));
  if (answered.length) {
    panel.append(el("h3", {}, "내가 답한 조건"), el("ul", {}, answered.map(x => {
      const undo = el("button", { type: "button" }, "답 지우기");
      undo.addEventListener("click", () => onAnswer(x.q, null));
      return el("li", {}, x.q, el("span", { class: "answer" }, el("strong", {}, x.answer ? "예" : "아니오"), undo));
    })));
  }
  if (!r.reasons.length && !r.open.length && !r.cautions.length)
    panel.append(el("p", { class: "sub" }, "입력한 정보로 확인한 조건을 모두 충족합니다. 아래 서류와 신청 방법을 확인하세요."));
  return panel;
}

// 역산 할 일: 마감에서 거꾸로 계산한 일정. 원문 날짜와 ScholarFit 권장 날짜를 구분해 보여 준다.
const WEEKDAY = "일월화수목금토";
function shortDate(it) {
  if (!it.date) return "날짜 미정";
  const d = new Date(it.date + "T00:00:00");
  return `${d.getMonth() + 1}/${d.getDate()}(${WEEKDAY[d.getDay()]})` + (it.time ? ` ${it.time}` : "") + (it.edge ? ` ${it.edge}` : "");
}
function todoRow(it) {
  const badges = el("span", { class: "tags" },
    el("span", { class: `tag ${it.kind === "원문" ? "label" : "soft"}`,
      title: it.kind === "원문" ? "공고에 적힌 날짜" : "공고에 없는 준비 기간을 ScholarFit 기본값으로 계산한 날짜" }, it.kind),
    it.optional ? el("span", { class: "tag soft" }, "해당자만") : "",
    it.late ? el("span", { class: "tag bad" }, "권장일 지남 · 지금 바로") : "");
  const body = el("div", { class: "todo-body" }, el("div", {}, it.label, badges));
  const ev = it.evidence.filter(e => e !== it.label);
  if (ev.length) body.append(el("details", {}, el("summary", {}, `원문 근거 ${ev.length}`), list(ev)));
  return el("li", { class: it.late ? "late" : "" }, el("div", { class: "todo-date" }, shortDate(it)), body);
}
function todoPanel(t) {
  const panel = el("section", { class: "panel todo" }, el("h2", {}, "할 일 (마감에서 거꾸로 계산)"));
  if (!t.items.length && !t.after.length) {
    panel.append(el("p", { class: "sub" }, "이 공고에서 준비할 서류·추천 정보를 찾지 못했습니다. 원문 공지를 확인하세요."));
    return panel;
  }
  const lead = t.lead.filter(x => x.days > 0).map(x => `${x.label.split(" (")[0]} ${x.days}일 전`).join(", ");
  panel.append(el("p", { class: "sub" },
    t.has_deadline
      ? `'원문'은 공고에 적힌 날짜, '권장'은 공고에 없는 준비 기간을 기본값(${lead})으로 계산한 날짜입니다.`
      : "공지에서 마감일을 찾지 못해 날짜를 계산하지 않았습니다. 원문에서 마감일을 확인하세요."));
  if (t.items.length) panel.append(el("ul", { class: "todo-list" }, t.items.map(todoRow)));
  if (t.after.length) panel.append(el("h3", {}, "합격·선정 후 할 일"), el("ul", { class: "todo-list" }, t.after.map(todoRow)));
  return panel;
}

// 체크리스트 한 섹션
function checkSection(s, saved, onChange) {
  const counter = el("span", { class: "progress" });
  const ul = el("ul", { class: "checklist" });
  const boxes = [];
  for (const it of s.items) {
    const key = `${it.field}:${textKey(it.text)}`;   // 원래 필드 기준: 섹션을 합쳐도 기록 유지
    const manual = key in saved;
    const checked = manual ? saved[key] : it.auto === "T";
    const cb = el("input", { type: "checkbox", checked });
    const tags = el("span", { class: "tags" });
    const paint = () => {
      tags.replaceChildren();
      if (!(key in saved) && it.auto === "T") tags.append(el("span", { class: "tag ok" }, "자동 체크"));
      if (it.auto === "F") tags.append(el("span", { class: "tag bad" }, "내 정보와 맞지 않음"));
    };
    cb.addEventListener("change", () => {
      saved[key] = cb.checked;
      paint();
      onChange();
    });
    paint();
    const body = el("div", { class: "item-body" },
      factText(it), tags);
    if (it.asks && it.asks.length) body.append(el("div", { class: "asks" }, "확인할 것: " + it.asks.join(" / ")));
    ul.append(el("li", { class: it.auto === "F" ? "unmet" : "" }, el("label", {}, cb, body)));
    boxes.push(cb);
  }
  const update = () => {
    const n = boxes.filter(b => b.checked).length;
    counter.textContent = `${n} / ${boxes.length}`;
    counter.classList.toggle("done", n === boxes.length);
  };
  update();
  const section = el("section", { class: "panel facts" },
    el("div", { class: "facts-head" }, el("h2", {}, s.label), counter),
    el("p", { class: "sub" }, s.hint), ul);
  return { section, update };
}

async function main() {
  if (!id) {
    box.replaceChildren(el("section", { class: "panel" }, el("div", { class: "empty" }, "공고 번호가 없습니다.")));
    return;
  }
  const input = loadInput();
  const withInput = hasAnyValue(input);
  let d;
  try {
    d = await api(`/api/notices/${encodeURIComponent(id)}`, withInput ? { input: withAnswers(input) } : undefined);
  } catch (e) {
    box.replaceChildren(el("section", { class: "panel" }, el("div", { class: "empty" }, "공고를 찾지 못했습니다.")));
    return;
  }
  document.title = `${d.title} · ScholarFit`;
  showToday(d);

  const meta = el("div", { class: "meta" },
    el("span", {}, "마감 ", el("strong", {}, fmtDeadline(d.deadline))),
    d.deadline ? el("span", { class: "chip dday" }, dday(d.deadline, d.today)) : "",
    d.posted ? el("span", {}, `게시 ${d.posted}`) : "",
    el("a", { href: d.url, target: "_blank", rel: "noopener" }, "원문 공지 보기 ↗"));
  const head = el("section", { class: "panel detail" }, el("h1", {}, d.title));
  if (d.name) head.append(el("p", { class: "sub" }, d.name));
  head.append(meta);
  if (d.info && d.info.length)
    head.append(el("dl", { class: "info" }, d.info.flatMap(x => [el("dt", {}, x.label), el("dd", {}, x.text)])));

  const parts = [head];
  if (d.verdict && d.open) parts.push(verdictPanel(d.verdict, answerAndRejudge));
  if (d.todo) parts.push(todoPanel(d.todo));

  const saved = storeGet(CHECK_KEY(d.id)) || {};
  const updaters = [];
  const persist = () => {
    storeSet(CHECK_KEY(d.id), saved);
    updaters.forEach(u => u());
  };
  const checkSections = d.sections.filter(s => s.check);
  if (checkSections.length) {
    const resetBtn = el("button", { type: "button" }, "내 체크 지우기");
    resetBtn.addEventListener("click", () => {
      if (!confirm("이 공고에서 직접 바꾼 체크를 모두 지울까요? 자동 체크는 다시 적용됩니다.")) return;
      storeDel(CHECK_KEY(d.id));
      location.reload();
    });
    const note = withInput
      ? el("span", {}, "입력한 정보로 확인되는 항목은 자동으로 체크했습니다. 체크는 이 브라우저에 저장됩니다.")
      : el("span", {}, el("a", { href: "index.html" }, "내 정보를 입력"),
        "하면 확인되는 항목을 자동으로 체크합니다. 체크는 이 브라우저에 저장됩니다.");
    parts.push(el("div", { class: "check-note" }, note, resetBtn));
  }
  for (const s of d.sections) {
    if (s.check) {
      const { section, update } = checkSection(s, saved, persist);
      updaters.push(update);
      parts.push(section);
    } else {
      parts.push(el("section", { class: "panel facts" }, el("h2", {}, s.label),
        el("ul", {}, s.items.map(it => el("li", {}, factText(it))))));
    }
  }
  parts.push(el("p", { class: "note" }, "공고 내용은 원문에서 자동으로 뽑은 것입니다. 지원 전 반드시 원문 공지를 확인하세요."));
  box.replaceChildren(...parts);
}

// 질문에 답하거나(true/false) 답을 지우면(null) 저장하고 같은 자리에서 다시 판정한다
async function answerAndRejudge(q, value) {
  const a = loadAnswers();
  if (value === null) delete a[q];
  else a[q] = value;
  saveAnswers(a);
  const y = window.scrollY;
  await main();
  window.scrollTo(0, y);
}

main();
