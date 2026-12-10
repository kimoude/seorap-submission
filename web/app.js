import { newestPage, cloudColor, shelfColumns, shelfRows, reviewDue } from "/presentation.js";
import { relationships, place, mountFlat } from "/graph.js";

const $ = (id) => document.getElementById(id);
const state = { all: [], results: [], category: "", query: "", view: "home", selection: new Set(), taskRunning: false,
  mode: "2D", group: "", topic: "", external: false, pickingExternal: false, request: 0 };
let scene;
let mapRevision = 0;
let relation = relationships([]);
const listPages = { search: 1, processing: 1 };
const cameraView = { scale: 1, x: 0, y: 0 };

function node(tag, text = "", cls = "") {
  const element = document.createElement(tag);
  element.textContent = text;
  if (cls) element.className = cls;
  return element;
}
function button(text, action, cls) {
  const control = node("button", text, cls);
  control.type = "button";
  control.addEventListener("click", action);
  return control;
}
let noticeScope = 0;
function notify(text, scope = noticeScope) {
  if (scope === noticeScope) $("notice").textContent = text;
}
function clearNotice() {
  noticeScope++;
  notify("");
}
async function api(path, options = {}) {
  const response = await fetch("/api/" + path, {
    ...options,
    headers: { "X-Library-Request": "1", ...options.headers },
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "요청을 완료하지 못했습니다.");
  return result;
}
const write = (path, method, payload = {}) => api(path, {
  method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
});
function attempt(action) {
  return async (...args) => {
    const scope = noticeScope;
    try { await action(...args); } catch (error) { notify(error.message, scope); }
  };
}
function status(item) {
  return { pending: "처리 중", ready: "본문 검색 가능", metadata: "파일 정보만 검색 가능" }[item.status];
}
function processingGroup(item) {
  if (item.status === "pending" || item.ai_status === "pending") return "active";
  if (item.status === "metadata" || item.ai_status === "unavailable") return "attention";
  return "done";
}
function renderPages(key, items, render) {
  const page = newestPage(items, listPages[key], key === "search" && Boolean(state.query),
    key === "search" ? localDate() : "");
  listPages[key] = page.current;
  const nav = $(key + "-pages");
  nav.hidden = page.total <= 1;
  const previous = button("이전", () => { listPages[key]--; render(); nav.querySelector("button:not(:disabled)")?.focus(); });
  const next = button("다음", () => { listPages[key]++; render(); nav.querySelector("button:not(:disabled)")?.focus(); });
  previous.disabled = page.current <= 1;
  next.disabled = page.current >= page.total;
  nav.replaceChildren(previous, node("span", `${page.current} / ${page.total}`), next);
  return page.items;
}

function styleCover(cover, item) {
  cover.dataset.coverKind = item.kind;
  cover.dataset.print = String(parseInt(item.id.slice(-4), 16) % 4);
  if (item.kind === "이미지" && /\.(png|jpe?g|webp|gif)$/i.test(item.name)) {
    const image = node("img", "", "cover-photo");
    image.alt = "";
    image.loading = "lazy";
    image.src = "/api/items/" + item.id + "/original";
    image.onerror = () => image.remove();
    cover.append(image);
  }
  cover.style.setProperty("--file-color", cloudColor(item.category_id ?? item.category, item.id));
  const artwork = node("span", "", "cover-art");
  artwork.setAttribute("aria-hidden", "true");
  cover.append(artwork);
}

const shelfWidths = new WeakMap();

function fileShelves(rows, container) {
  const columns = shelfWidths.get(container) ?? 5;
  return shelfRows(rows, columns).map((entries) => {
    const shelf = node("div", "", "file-shelf");
    shelf.append(...entries);
    return shelf;
  });
}

const shelfObserver = new ResizeObserver((entries) => {
  for (const { target, contentRect } of entries) {
    if (!contentRect.width) continue;
    const columns = shelfColumns(contentRect.width);
    if (shelfWidths.get(target) === columns) continue;
    shelfWidths.set(target, columns);
    target.style.setProperty("--shelf-columns", columns);
    const rows = [...target.querySelectorAll(":scope > .file-shelf > *")];
    if (rows.length) {
      const focused = target.contains(document.activeElement) ? document.activeElement : null;
      target.replaceChildren(...fileShelves(rows, target));
      focused?.focus({ preventScroll: true });
    }
  }
});
for (const id of ["results", "processing-list"]) shelfObserver.observe($(id));

function renderProcessing() {
  const items = state.all.filter((item) => processingGroup(item) === "attention");
  $("processing-counts").textContent = items.length + "건";
  $("attention-count").textContent = items.length + "건 확인 필요";
  const rows = renderPages("processing", items, renderProcessing).map((item) => {
    const row = node("article", "", "processing-row");
    const info = button("", attempt(() => detail(item.id)), "processing-title shelf-cover");
    styleCover(info, item);
    info.append(node("small", item.kind), node("strong", item.title),
      node("small", item.created.slice(0, 10)));
    const progress = node("div");
    const indexed = item.status === "ready";
    progress.append(node("span", indexed ? "AI 분류·요약" : "본문 추출", "processing-status attention"),
      node("small", item.reason || item.ai_reason || "처리 상태를 확인하고 다시 시도하세요."));
    if (indexed) progress.append(node("small", "파일 검색과 원본 열기는 가능합니다."));
    const original = node("a", "원문 열기", "button");
    original.href = item.url || "/api/items/" + item.id + "/original";
    original.target = "_blank";
    original.rel = "noopener noreferrer";
    const actions = node("div", "", "actions");
    const retry = button("다시 시도", attempt(async () => {
      const scope = noticeScope;
      retry.disabled = true;
      try {
        await write("items/" + item.id + "/retry", "POST");
        notify("다시 처리하도록 요청했습니다.", scope);
        await refresh();
      } finally { retry.disabled = false; }
    }));
    actions.append(original, retry);
    row.append(info, progress, actions);
    return row;
  });
  $("processing-list").replaceChildren(...(rows.length ? fileShelves(rows, $("processing-list")) : [node("p", "확인이 필요한 자료가 없습니다.", "processing-empty")]));
}

function recommendationCard(item) {
  const rec = item.recommendation;
  if (!rec || ["done", "hidden"].includes(rec.state)) return null;
  if (rec.kind === "topic" && !rec.generated_by_ai) return null;
  const card = node("section", "", "learning-card");
  const actions = node("div", "", "actions");
  card.append(node("h3", "다음 학습"), node("p", item.title, "learning-source"),
    node("p", rec.state === "scheduled" ? "예약한 문제를 다시 풀어보세요." : rec.text), actions);
  if (rec.kind === "topic") {
    if (rec.date) card.insertBefore(node("small", "추천 복습일 · " + rec.date), actions);
    const related = state.all.find((other) => other.id !== item.id && other.kind !== "AI 결과" &&
      rec.query.split(" ").every((term) => [other.title, other.summary, ...other.tags].join(" ").includes(term)));
    if (related) actions.append(button("관련 자료 열기", attempt(() => detail(related.id))));
    actions.append(button("관련 자료 검색", attempt(async () => {
      $("query").value = state.query = rec.query;
      $("search-category").value = state.category = $("kind").value = "";
      listPages.search = 1;
      switchView("library");
    })), button("자료 추가", () => { switchView("home"); openCapture(); }));
  } else {
    const dateField = node("input");
    dateField.type = "date";
    dateField.value = rec.date;
    const label = node("label", "복습 날짜 ");
    label.append(dateField);
    const update = (status) => attempt(async () => {
      if (status === "scheduled" && !dateField.reportValidity()) return;
      const recommendation = await write("items/" + item.id + "/recommendation", "PATCH",
        { state: status, date: dateField.value });
      const next = recommendationCard({ ...item, recommendation });
      if (next) card.replaceWith(next); else card.remove();
      await refresh();
    });
    dateField.required = true;
    actions.append(button("문제 열기", attempt(() => detail(item.id))), label,
      button(rec.state === "scheduled" ? "날짜 변경" : "복습 예약", update("scheduled")));
    if (rec.state === "scheduled") actions.append(button("복습 완료", update("done")));
    actions.append(button("숨기기", update("hidden")));
  }
  return card;
}

function localDate() {
  const now = new Date();
  return [now.getFullYear(), now.getMonth() + 1, now.getDate()]
    .map((part) => String(part).padStart(2, "0")).join("-");
}

function renderLearningHome() {
  const panel = $("learning-home");
  const date = localDate();
  const latest = state.all.find((item) => item.kind !== "AI 결과" && item.recommendation?.generated_by_ai);
  const due = state.all.filter((item) => reviewDue(item, date));
  panel.replaceChildren(...[latest, ...due].filter(Boolean).map(recommendationCard).filter(Boolean));
  panel.hidden = state.view !== "home" || !panel.childElementCount;
}

function renderDrawer() {
  $("drawer-files").replaceChildren(...newestPage(state.all, 1).items.slice(0, 4).reverse().map((item) => {
    const card = button("", attempt(() => detail(item.id)), "drawer-file");
    card.title = item.title;
    card.append(node("small", item.kind), node("span", item.title));
    return card;
  }));
}

function refreshCategories() {
  const names = [...new Set(state.all.map((item) => item.category).filter(Boolean))].sort((a, b) => a.localeCompare(b, "ko"));
  for (const [id, value] of [["search-category", state.category], ["map-category", state.group], ["picker-category", $("picker-category").value]]) {
    const control = $(id);
    control.replaceChildren(new Option("전체", ""), ...names.map((name) => new Option(name, name)));
    control.value = names.includes(value) ? value : "";
  }
}
$("search-category").onchange = attempt(async () => {
  state.category = $("search-category").value;
  listPages.search = 1;
  await refresh();
  if (state.view === "library") renderList();
});
$("rename-search-category").onclick = attempt(async () => {
  const name = state.category;
  const value = prompt("카테고리 이름 변경", name);
  if (!value || value === name) return;
  const result = await write("categories", "PATCH", { name, new_name: value });
  state.category = result.name;
  if (state.group === name) state.group = result.name;
  await refresh();
});
$("map-category").onchange = () => {
  state.group = $("map-category").value;
  state.mapItem = null;
  renderMap();
};
$("picker-category").onchange = renderPicker;

async function refresh() {
  const request = ++state.request;
  const params = new URLSearchParams({ q: state.query, category: state.category, kind: $("kind").value });
  const [items, results] = await Promise.all([api("items"), api("items?" + params)]);
  if (request !== state.request) return;
  const changed = JSON.stringify(state.all) !== JSON.stringify(items);
  if (changed) relation = relationships(items);
  const previousResults = JSON.stringify(state.results);
  state.all = items;
  state.results = results;
  for (const id of state.selection) {
    if (!items.some((item) => item.id === id)) state.selection.delete(id);
  }
  if (changed) refreshCategories();
  if (state.view === "library" && (changed || JSON.stringify(state.results) !== previousResults || !$("results").childElementCount)) renderList();
  if (state.view === "tasks" && changed) renderTasks();
  if (changed && $("picker").open) renderPicker();
  if (state.view === "map" && (changed || JSON.stringify(state.results) !== previousResults)) renderMap();
  if (state.view === "home") {
    if (changed) renderDrawer();
    renderLearningHome();
  }
  if (state.view === "processing" && changed) renderProcessing();
  if (state.view === "detail") {
    const item = items.find((entry) => location.hash === "#/items/" + entry.id);
    if (item && $("detail-processing-status")?.dataset.itemId === item.id) updateDetailStatus(item);
  }
}
function renderList() {
  const today = localDate();
  $("rename-search-category").hidden = !state.category || state.category === "미분류";
  $("result-label").textContent = (state.query ? "검색 결과 " : "자료 ") + state.results.length + "건";
  updateSelectionAction();
  const pageItems = renderPages("search", state.results, renderList);
  if (!pageItems.length) {
    const empty = node("div", "", state.all.length ? "empty search-no-matches" : "empty");
    empty.append(node("b", state.all.length ? "조건에 맞는 자료가 없습니다" : "서랍이 비어 있습니다"));
    empty.append(node("p", state.all.length ? "검색어나 필터를 바꿔보세요." : "파일을 넣거나 예시 자료로 검색과 지도를 둘러보세요."));
    if (!state.all.length) empty.append(button("예시 자료 넣기", attempt(async () => {
      await write("demo", "POST"); await refresh();
    })));
    $("results").replaceChildren(empty);
    return;
  }
  const covers = pageItems.map((item) => {
    const row = node("div", "", "result-row");
    const check = selectionInput(item);
    const card = button("", attempt(() => detail(item.id, item.passage)), "card shelf-cover");
    styleCover(card, item);
    card.title = item.title;
    const copy = node("div");
    copy.append(node("h3", item.title));
    copy.append(node("p", (item.excerpt || item.summary || item.reason || status(item)).slice(0, 200)));
    const labels = [item.category, item.kind, item.created.slice(0, 10), item.location || status(item)];
    const chips = node("div", "", "chips");
    chips.append(...labels.map((label) => node("span", label, "chip")));
    copy.className = "cover-copy";
    copy.append(chips);
    const badge = node("span", item.kind, "type-badge");
    badge.dataset.kind = item.kind;
    card.append(badge, copy);
    if (reviewDue(item, today)) {
      card.append(node("span", "복습", "cover-review"));
      card.setAttribute("aria-label", item.title + " · 복습해야 할 문제");
    }
    row.append(check, card);
    if (state.query && (item.matched_terms?.length || item.excerpt)) {
      const evidence = node("div", "", "search-evidence");
      if (item.matched_terms?.length) evidence.append(node("strong", "일치 검색어 · " + item.matched_terms.join(", ")));
      if (item.excerpt) {
        const text = item.excerpt;
        const offsets = (item.matched_terms || []).map((term) => text.toLowerCase().indexOf(term)).filter((offset) => offset >= 0);
        const start = offsets.length ? Math.max(0, Math.min(...offsets) - 24) : 0;
        evidence.append(node("small", (start ? "…" : "") + text.slice(start, start + 140) +
          (start + 140 < text.length ? "…" : "")));
      }
      row.append(evidence);
    }
    return row;
  });
  $("results").replaceChildren(...fileShelves(covers, $("results")));
}
const views = ["home", "library", "tasks", "map", "processing"];
const headings = {
  home: ["내 서랍", "문서, 이미지, 링크와 메모를 한곳에 보관하세요."],
  library: ["파일 검색", "파일 이름과 저장된 본문에서 자료를 찾으세요."],
  tasks: ["AI 활용", "자료를 고르고 할 일을 누르세요."],
  map: ["자료 지도", "주제 안으로 들어가 연관 자료를 살펴보세요."],
  processing: ["처리 현황", "본문 추출, 검색 등록, AI 분류 상태를 확인하세요."],
};

function paintView(view) {
  clearNotice();
  state.view = view;
  document.querySelector(".shell").classList.toggle("home-shell", view === "home");
  $("search-pages").hidden = true;
  $("processing-pages").hidden = true;
  if (view === "home") { renderDrawer(); renderLearningHome(); }
  else $("learning-home").hidden = true;
  const isSearch = view === "library" || view === "tasks";
  for (const key of ["home", "library", "map", "processing"]) {
    const active = key === view || (key === "library" && isSearch);
    $(key + "-tab").classList.toggle("active", active);
    if (active) $(key + "-tab").setAttribute("aria-current", "page");
    else $(key + "-tab").removeAttribute("aria-current");
  }
  $("files-tab").setAttribute("aria-pressed", String(view === "library"));
  $("tasks-tab").setAttribute("aria-pressed", String(view === "tasks"));
  for (const [id, visible] of Object.entries({
    "search-tabs": isSearch, search: view === "library", results: view === "library",
    "quick-capture": view === "home", tasks: view === "tasks", processing: view === "processing",
    map: view === "map", "detail-page": view === "detail",
  })) $(id).hidden = !visible;
  document.querySelector(".toolbar").hidden = view !== "library";
  document.querySelector(".workspace-head").hidden = view === "detail";
  const content = document.querySelector(".content");
  content.classList.toggle("processing-view", view === "processing");
  content.classList.toggle("edition-view", view === "library" || view === "processing");
  content.classList.toggle("map-view", view === "map");
  if (headings[view]) [$("heading").textContent, $("intro").textContent] = headings[view];
  if (view === "library") renderList();
  if (view === "tasks") renderTasks();
  if (view === "processing") renderProcessing();
  if (view === "map") renderMap();
  else if (scene) { scene.dispose(); scene = null; }
}

function navigate(hash, routeState = {}) {
  history.replaceState({ ...history.state, scroll: window.scrollY }, "", location.href);
  history.pushState(routeState, "", "#/" + hash);
  window.scrollTo(0, 0);
}

function switchView(view) {
  if (state.view !== view) navigate(view);
  paintView(view);
  if (view === "library" || view === "processing") attempt(refresh)();
}

function renderRoute(restoreScroll = false) {
  const route = location.hash.slice(2);
  const match = /^items\/([a-f0-9]{32})$/.exec(route);
  if (match) {
    paintView("detail");
    attempt(loadDetail)(match[1], history.state?.passage ?? null);
  } else {
    paintView(views.includes(route) ? route : "home");
    if (restoreScroll) requestAnimationFrame(() => window.scrollTo(0, history.state?.scroll || 0));
  }
}

function updateSelectionAction() {
  $("use-ai").hidden = !state.selection.size;
  $("use-ai").textContent = `AI로 활용 · ${state.selection.size}개`;
}

function selectionInput(item) {
  const control = node("input");
  control.type = "checkbox";
  control.checked = state.selection.has(item.id);
  control.setAttribute("aria-label", item.title + " 선택");
  control.onchange = () => {
    if (control.checked && state.selection.size >= 6) {
      control.checked = false;
      notify("AI 작업에는 자료를 최대 6개까지 고를 수 있습니다.");
      $("picker-status").textContent = "최대 6개까지 선택할 수 있습니다.";
      return;
    }
    if (control.checked) state.selection.add(item.id);
    else state.selection.delete(item.id);
    $("picker-status").textContent = `${state.selection.size}개 선택됨`;
    updateSelectionAction();
    renderTasks();
  };
  return control;
}

function renderPicker() {
  const query = $("picker-query").value.trim().toLowerCase();
  const category = $("picker-category").value;
  const items = state.all.filter((item) => (!category || item.category === category) &&
    (item.title.toLowerCase().includes(query) || item.name.toLowerCase().includes(query)));
  $("picker-list").replaceChildren(...items.map((item) => {
    const label = node("label", "", "picker-row");
    label.append(selectionInput(item), node("span", item.title));
    return label;
  }));
  if (!items.length) $("picker-list").append(node("p", "조건에 맞는 자료가 없습니다."));
}

let taskSelection = "";
const selectionKey = () => [...state.selection].sort().join(",");
function renderTasks() {
  const currentSelection = selectionKey();
  if (taskSelection !== currentSelection) {
    taskSelection = currentSelection;
    $("task-status").textContent = "";
    $("task-result").replaceChildren();
    $("task-retry").hidden = true;
  }
  const items = state.all.filter((item) => state.selection.has(item.id));
  $("selection-count").textContent = items.length + " / 6";
  $("selection").replaceChildren(...items.map((item) => {
    const row = node("li", "", "task-selection-row");
    const cover = button("", attempt(() => detail(item.id)), "shelf-cover");
    styleCover(cover, item);
    cover.append(node("span", item.kind, "type-badge"), node("strong", item.title, "cover-copy"));
    cover.title = item.title;
    row.append(cover);
    const status = node("div", "", "selection-status");
    if (item.status !== "ready") {
      status.append(node("small", "사용할 본문이 아직 없습니다."));
    }
    if (item.local_only) {
      status.append(node("small", "외부 AI 처리 허용이 필요합니다."),
        button("이 자료 허용", attempt(async () => {
          if (!confirm("선택한 자료의 본문을 ChatGPT에 보내 처리하도록 허용할까요?")) return;
          await write("items/" + item.id, "PATCH", { local_only: false });
          await refresh();
        })));
    }
    row.append(button("제외", () => {
      state.selection.delete(item.id);
      updateSelectionAction();
      renderTasks();
    }, "selection-remove"), status);
    return row;
  }));
  $("task-settings").hidden = state.external;
  document.querySelectorAll("[data-task], #task-retry").forEach((control) => {
    control.disabled = state.taskRunning;
  });
}

const taskTitles = {
  key_points: "요점 정리",
  quiz: "문제 만들기",
  assignment: "과제 도움",
  custom: "직접 요청",
};

function appendInline(element, text) {
  for (const part of text.split(/(\*\*[^*]+\*\*|__[^_]+__|`[^`]+`)/)) {
    if (/^(\*\*|__)/.test(part)) element.append(node("strong", part.slice(2, -2)));
    else if (part.startsWith("`") && part.endsWith("`")) element.append(node("code", part.slice(1, -1)));
    else element.append(document.createTextNode(part));
  }
}

function formatTaskAnswer(answer) {
  const content = node("div", "", "task-answer");
  let list = null;
  for (const raw of answer.split(/\r?\n/)) {
    const line = raw.trim();
    const heading = /^#{1,6}\s+(.+)$/.exec(line);
    const item = /^(?:([-*+])|(\d+)[.)])\s+(.+)$/.exec(line);
    if (item) {
      const type = item[2] ? "ol" : "ul";
      if (list?.localName !== type) {
        list = node(type);
        if (item[2]) list.start = Number(item[2]);
        content.append(list);
      }
      const entry = node("li");
      appendInline(entry, item[3]);
      list.append(entry);
      continue;
    }
    if (!line) continue;
    list = null;
    if (/^(---+|\*\*\*+)$/.test(line)) {
      content.append(node("hr"));
      continue;
    }
    const standalone = /^\*\*([^*]+)\*\*$/.exec(line);
    const paragraph = node(heading || standalone ? "h4" : "p");
    appendInline(paragraph, heading?.[1] || standalone?.[1] || line);
    content.append(paragraph);
  }
  return content;
}

function citeLabel(source) {
  return `[${source.position}] ${source.title}${source.location ? " · " + source.location : ""}`;
}

function taskExportText(answer, sources) {
  const readable = answer.replace(/^\s*#{1,6} +/gm, "")
    .replace(/\*\*([^*]+)\*\*|__([^_]+)__|`([^`]+)`/g, (_, bold, underline, code) => bold ?? underline ?? code);
  const references = sources.map((source) => citeLabel(source) + "\n" + source.text).join("\n\n");
  return [readable.trim(), references && "참고 자료\n" + references].filter(Boolean).join("\n\n");
}

function downloadFile(filename, blob) {
  const url = URL.createObjectURL(blob);
  const link = node("a");
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function saveTaskPdf(title, text) {
  const response = await fetch("/api/exports/pdf", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Library-Request": "1" },
    body: JSON.stringify({ title, text }),
  });
  if (!response.ok) {
    const error = await response.json();
    throw new Error(error.error || "PDF를 저장하지 못했습니다.");
  }
  downloadFile(title + ".pdf", await response.blob());
}

function renderTaskResult(task, { answer, sources }, target = $("task-result")) {
  const title = taskTitles[task];
  const text = taskExportText(answer, sources);
  const actions = node("div", "", "actions task-export");
  actions.append(
    button("TXT 다운로드", () => downloadFile(title + ".txt", new Blob([
      "\ufeff", [title, text].filter(Boolean).join("\n\n").replace(/\r?\n/g, "\r\n"), "\r\n",
    ], { type: "text/plain;charset=utf-8" }))),
    button("PDF 저장", attempt(() => saveTaskPdf(title, text))),
  );
  const report = node("article", "", "task-report");
  const heading = node("h3", title);
  heading.tabIndex = -1;
  report.append(heading, actions, formatTaskAnswer(answer));
  if (sources.length) {
    report.append(node("h4", "참고 자료", "task-reference-heading"));
    for (const source of sources) {
      const citation = node("details", "", "task-source");
      citation.append(node("summary", citeLabel(source)), node("p", source.text),
        button("자료 열기", attempt(() => detail(source.id, source.number))));
      report.append(citation);
    }
  }
  target.replaceChildren(report);
  return heading;
}

async function runTask(task, request = { task, ids: [...state.selection], extra: $("task-extra").value.trim() }) {
  if (state.taskRunning) return;
  const submittedSelection = [...request.ids].sort().join(",");
  state.taskRunning = true;
  $("task-retry").hidden = true;
  $("task-status").textContent = "AI 작업 중입니다.";
  $("task-result").replaceChildren();
  renderTasks();
  try {
    request.job_id ??= crypto.randomUUID();
    const result = await write("ai-tasks", "POST", request);
    if (selectionKey() !== submittedSelection) {
      await refresh();
      return;
    }
    const heading = renderTaskResult(task, result);
    if (state.view === "tasks") heading.focus();
    if (result.unsaved) {
      $("task-status").textContent = "결과가 생성됐지만 서랍에 보관하지 못했습니다.";
      const save = button("결과 다시 보관", attempt(async () => {
        await write("ai-tasks/save", "POST", { id: result.id, result });
        save.remove();
        $("task-status").textContent = "AI 결과를 서랍에 보관했습니다.";
        await refresh();
      }));
      heading.after(save);
    } else {
      $("task-status").textContent = "AI 결과를 서랍에 보관했습니다.";
      await refresh();
      const item = state.all.find((entry) => entry.id === result.id);
      const card = item && recommendationCard(item);
      if (card && selectionKey() === submittedSelection) $("task-result").append(card);
    }
  } catch (error) {
    if (selectionKey() !== submittedSelection) return;
    $("task-status").textContent = error.message;
    $("task-retry").hidden = false;
    $("task-retry").onclick = attempt(() => startTask(task, request));
  } finally {
    state.taskRunning = false;
    renderTasks();
  }
}

function openCapture(noteOnly = false) {
  const form = $("capture-form");
  form.reset();
  $("capture-title").textContent = noteOnly ? "메모 쓰기" : "자료 추가";
  $("capture-url-label").hidden = noteOnly;
  $("capture-file").hidden = noteOnly;
  $("capture-error").textContent = "";
  form.elements.text.required = noteOnly;
  $("capture").showModal();
  if (noteOnly) form.elements.text.focus();
}
async function upload(files, external = false) {
  clearNotice();
  const scope = noticeScope;
  if (!files.length) return;
  let saved = 0, duplicates = 0;
  const failed = [];
  for (const [index, file] of Array.from(files).entries()) {
    notify(`업로드 중 ${index + 1}/${files.length} · ${file.name}`, scope);
    try {
      const result = await api("files?" + new URLSearchParams({ name: file.name, external: external ? "1" : "0" }),
        { method: "POST", body: file });
      if (result.created) {
        saved++;
        if (state.view === "home") {
          const card = node("span", file.name, "drawer-falling");
          $("drawer-motion").append(card);
          if (matchMedia("(prefers-reduced-motion: reduce)").matches) card.remove();
          else setTimeout(() => card.remove(), 650);
        }
      }
      else duplicates++;
    } catch (error) { failed.push(file.name + ": " + error.message); }
  }

  notify(`저장 ${saved}건 · 중복 ${duplicates}건` + (failed.length ? ` · 실패 ${failed.length}건 (${failed.join(", ")})` : ""), scope);
  await refresh();
}

async function detail(id, selected = null) {
  const path = "items/" + id;
  if (location.hash !== "#/" + path) navigate(path, { fromApp: true, passage: selected });
  paintView("detail");
  await loadDetail(id, selected);
}

function updateDetailStatus(item) {
  const active = processingGroup(item) === "active";
  $("detail-processing-status").textContent = [item.name, item.category, active ? "처리 중" : status(item)].join(" · ");
  $("detail-processing-reason").textContent = active ? "" : item.reason || item.ai_reason || "";
  $("detail-retry").disabled = active;
  const analyze = $("detail-analyze");
  if (analyze) {
    analyze.disabled = active;
    analyze.hidden = Boolean(item.recommendation?.generated_by_ai);
  }
  const container = $("detail-learning");
  if (container) {
    const snapshot = JSON.stringify(item.recommendation || null);
    if (container.dataset.recommendation !== snapshot) {
      container.dataset.recommendation = snapshot;
      const card = recommendationCard(item);
      container.replaceChildren(...(card ? [card] : []));
    }
  }
}

async function loadDetail(id, selected) {
  const panel = $("detail-content");
  panel.replaceChildren(node("p", "자료를 불러오는 중입니다."));
  let item;
  try {
    item = await api("items/" + id);
  } catch (error) {
    if (location.hash !== "#/items/" + id) return;
    panel.replaceChildren(node("p", error.message), button("검색으로 이동", () => switchView("library")));
    return;
  }
  if (location.hash !== "#/items/" + id) return;
  const heading = node("div", "", "dialog-head");
  heading.append(node("h2", item.title), button("뒤로", () => history.state?.fromApp ? history.back() : switchView("library")));
  const actions = node("div", "", "actions");
  const selectedPassage = item.passages.find((passage) => passage.number === selected);
  if (item.task_result) {
    const report = node("div");
    const removeResult = button("AI 결과 삭제", attempt(async () => {
      if (!confirm("이 AI 결과를 삭제할까요? 원본 자료는 그대로 보관됩니다.")) return;
      removeResult.disabled = true;
      try {
        await write("items/" + id, "DELETE");
        switchView("library");
        await refresh();
      } finally {
        removeResult.disabled = false;
      }
    }));
    actions.append(removeResult);
    panel.replaceChildren(heading, actions, report);
    renderTaskResult(item.task_result.task, item.task_result, report);
    const recommendation = recommendationCard(item);
    if (recommendation) panel.append(recommendation);
    return;
  }
  const browserPreview = /\.(txt|md|csv|tsv|pdf|png|jpe?g|gif|webp)$/i.test(item.name);
  const original = node("a", item.url ? "원본 링크 열기" : "원본 보기", "button");
  if (!item.url) {
    const download = node("a", "원본 다운로드", "button");
    download.href = `/api/items/${id}/download`;
    actions.append(download);
  }
  original.href = item.url || `/api/items/${id}/original${/^\d+페이지$/.test(selectedPassage?.location) ? "#page=" + parseInt(selectedPassage.location) : ""}`;
  original.target = "_blank";
  original.rel = "noopener noreferrer";
  if (item.url || browserPreview) actions.prepend(original);
  const retry = button("다시 처리", attempt(async () => {
    notify("");
    await write("items/" + id + "/retry", "POST");
    if (location.hash === "#/items/" + id) await loadDetail(id, selected);
    await refresh();
  }));
  retry.id = "detail-retry";
  actions.append(retry);
  if (item.status === "ready" && !item.recommendation?.generated_by_ai) {
    const analyze = button("AI로 다음 학습 분석", attempt(async () => {
      if (!state.external) { await showAI(); return; }
      if (item.local_only && !confirm("이 자료의 본문을 ChatGPT에 보내 다음 학습 활동을 추천받을까요?")) return;
      analyze.disabled = true;
      try {
        if (item.local_only) await write("items/" + id, "PATCH", { local_only: false });
        await write("items/" + id + "/retry", "POST");
        await refresh();
      } catch (error) {
        analyze.disabled = false;
        throw error;
      }
    }));
    analyze.id = "detail-analyze";
    actions.append(analyze);
  }
  actions.append(button("삭제", attempt(async () => {
    if (!confirm("원본과 메모를 영구 삭제하시겠습니까?")) return;
    await write("items/" + id, "DELETE"); switchView("library"); await refresh();
  })));
  const processingStatus = node("p");
  processingStatus.id = "detail-processing-status";
  processingStatus.dataset.itemId = id;
  processingStatus.setAttribute("aria-live", "polite");
  const reason = node("p");
  reason.id = "detail-processing-reason";
  panel.replaceChildren(heading, processingStatus, actions, reason);
  if (item.summary) panel.append(node("h3", item.ai_status === "external" ? "AI 요약" : "본문 발췌"), node("p", item.summary));
  const learning = node("div");
  learning.id = "detail-learning";
  panel.append(learning);
  updateDetailStatus(item);
  const form = node("form");
  for (const [key, label, value] of [
    ["title", "제목", item.title], ["category", "카테고리", item.category],
    ["tags", "태그 (쉼표로 구분)", item.tags.join(", ")], ["note", item.authored ? "메모 본문" : "개인 메모", item.note],
  ]) {
    const field = node("label", label);
    const input = node(key === "note" ? "textarea" : "input");
    input.name = key; input.value = value;
    if (key === "note") input.maxLength = 5000;
    if (key === "title") input.required = true;
    field.append(input); form.append(field);
  }
  const consent = node("label", "", "inline-consent");
  const allow = node("input");
  allow.type = "checkbox";
  allow.checked = !item.local_only;
  consent.append(allow, node("span", "이 자료의 외부 AI 처리를 허용합니다"));
  form.append(consent);
  const save = node("button", "변경 저장", "primary");
  const editError = node("p", "", "edit-error");
  editError.setAttribute("role", "alert");
  form.append(editError, save);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    attempt(async () => {
      const values = Object.fromEntries(new FormData(form));
      if (allow.checked === item.local_only) values.local_only = !allow.checked;
      values.tags = values.tags.split(",").map((tag) => tag.trim()).filter(Boolean);
      editError.textContent = "";
      save.disabled = true;
      try {
        await write("items/" + id, "PATCH", values);
      } catch (error) {
        editError.textContent = error.message;
        return;
      } finally {
        save.disabled = false;
      }
      await detail(id, selected); await refresh();
    })();
  });
  const editor = node("details", "", "editor");
  editor.append(node("summary", "제목·태그·메모 편집"), form);
  if (item.versions.length) {
    const versions = node("details");
    versions.append(node("summary", "이전 수정 기록"));
    for (const [index, version] of item.versions.entries()) {
      versions.append(button(`${index + 1}번 복구 · ${version.title}`, attempt(async () => {
        await write("items/" + id + "/restore", "POST", { version: index });
        await detail(id, selected); await refresh();
      })));
    }
    panel.append(versions);
  }
  if (item.passages.length) {
    const source = node("details");
    source.open = selected !== null;
    source.append(node("summary", "추출 본문"));
    const passages = item.passages.slice(0, 70);
    if (selected !== null && !passages.some((p) => p.number === selected)) {
      const match = item.passages.find((p) => p.number === selected);
      if (match) passages.unshift(match);
    }
    for (const passage of passages) {
      source.append(node("div", passage.location + "\n" + passage.text, "source" + (passage.number === selected ? " highlight" : "")));
    }
    panel.append(source);
  }
  const related = relation.neighbors.get(id) || [];
  if (related.length) {
    const neighbors = node("div", "", "related");
    neighbors.append(node("h3", "연관 자료"));
    for (const { item: match, reason } of related) {
      const link = button("", attempt(() => detail(match.id)), "related-link");
      link.append(node("strong", match.title), node("small", reason));
      neighbors.append(link);
    }
    panel.append(neighbors);
  }
  panel.append(editor);
  panel.querySelector(".highlight")?.scrollIntoView({ block: "nearest" });
}

function zoomMap(factor) {
  cameraView.scale = Math.max(.65, Math.min(2.6, cameraView.scale * factor));
  scene?.applyView();
}

function renderMapSelection(entries) {
  const selected = state.group && entries.find((entry) => entry.items[0].id === state.mapItem);
  for (const control of $("maplist").children) {
    control.setAttribute("aria-pressed", String(Boolean(selected && control.dataset.mapKey === selected.key)));
  }
  scene?.highlight?.(selected?.key);
  const summary = $("map-selection");
  summary.replaceChildren();
  summary.hidden = !selected;
  if (selected) {
    const item = selected.items[0];
    const related = relation.neighbors.get(item.id) || [];
    summary.append(node("strong", item.title), node("p", related.length ? "연관 자료 " + related.length + "개" : "연관 자료가 없습니다."),
      button("자료 열기", attempt(() => detail(item.id))));
  }
}

function renderMap() {
  $("map-category").value = state.group || "";
  const revision = ++mapRevision;
  if (scene) { scene.dispose(); scene = null; }
  const groups = new Map();
  const matches = new Set(state.results.map((item) => item.id));
  const filtered = Boolean(state.query || state.category || $("kind").value);
  const all = state.group ? state.all.filter((item) => item.category === state.group) : state.all;
  const add = (key, item) => {
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(item);
  };
  for (const item of all) {
    if (state.group) add(item.id, item);
    else add(item.category, item);
  }
  const trail = [button("전체 자료", () => {
    state.group = ""; state.mapItem = null;
    Object.assign(cameraView, { scale: 1, x: 0, y: 0 });
    renderMap();
  })];
  if (state.group) trail.push(node("b", state.group));
  $("trail").replaceChildren(...trail);
  const titleCounts = new Map();
  if (state.group) for (const item of all) titleCounts.set(item.title, (titleCounts.get(item.title) || 0) + 1);
  const entries = Array.from(groups).sort(([a], [b]) => a.localeCompare(b, "ko")).map(([key, items]) => {
    const item = items[0];
    const label = state.group ? item.title : key;
    const matchesHere = items.filter((entry) => matches.has(entry.id)).length;
    const categoryKey = item.category_id ?? item.category;
    const duplicate = state.group && titleCounts.get(label) > 1;
    const detail = duplicate ? item.created.slice(0, 10) + " · " + item.id.slice(0, 6) : "";
    return { key, items, label, detail, count: items.length,
      color: cloudColor(categoryKey, state.group ? item.id : ""),
      selected: state.mapItem === item.id && Boolean(state.group),
      matches: filtered ? matchesHere : null,
      open: () => {
        if (state.group) {
          state.mapItem = item.id;
          scene?.focus?.(key);
          renderMapSelection(entries);
        } else {
          state.group = key;
          state.mapItem = null;
          Object.assign(cameraView, { scale: 1.08, x: 0, y: 0 });
          renderMap();
        }
      } };
  });
  const stage = $("mapstage");
  const maplist = $("maplist");
  stage.replaceChildren(); maplist.replaceChildren();
  $("map-index-title").textContent = ["전체 자료", state.group, state.topic].filter(Boolean).join(" / ");
  $("map-index-description").textContent = state.topic ? "자료를 열어 원문과 연관 자료를 확인하세요." : "항목을 선택해 탐색 범위를 좁히세요.";
  $("view2").setAttribute("aria-pressed", String(state.mode === "2D"));
  $("view3").setAttribute("aria-pressed", String(state.mode === "3D"));
  $("maphelp").textContent = "노드를 선택해 자료를 탐색하세요 · +/− 확대·축소 · ↺ 초기화";
  if (!entries.length) {
    stage.append(node("p", "이 영역에 표시할 자료가 없습니다.", "mapgroups"));
    return;
  }
  const visible = entries.slice(0, 120);
  if (entries.length > visible.length) $("maphelp").textContent += " · 처음 120개 표시";
  const graph = place(visible, relation.links);

  const hint = $("maphelp");
  hint.textContent += ` · 표시된 연관 관계 ${graph.edges.length}개`;
  for (const entry of entries) {
    const target = button("", entry.open, "map-row");
    target.dataset.mapKey = entry.key;
    target.style.setProperty("--cluster", entry.color);
    const name = node("span", entry.label, "map-row-label");
    if (entry.detail) name.append(node("small", entry.detail));
    target.append(node("span", "", "map-key"), name,
      node("small", entry.matches === null ? String(entry.count) : `${entry.matches} / ${entry.count}`));
    maplist.append(target);
  }
  renderMapSelection(entries);
  if (state.mode === "3D") {
    const generation = stage.appendChild(node("span", "3D 지도를 여는 중", "map-loading"));
    generation.setAttribute("role", "status");
    import("/map3d.js").then(({ mount }) => {
      if (revision !== mapRevision || state.view !== "map") return;
      generation.remove();
      scene = mount(stage, graph, cameraView);
      scene.highlight?.(entries.find((entry) => entry.selected)?.key);
    }).catch(() => {
      if (revision !== mapRevision || state.view !== "map" || state.mode !== "3D") return;
      state.mode = "2D";
      renderMap();
      notify("이 환경에서 3D를 열 수 없어 2D 지도를 표시했습니다.");
    });
  } else {
    scene = mountFlat(stage, graph, cameraView);
    scene.highlight?.(entries.find((entry) => entry.selected)?.key);
  }
}

$("home-tab").onclick = () => switchView("home");
$("library-tab").onclick = $("files-tab").onclick = () => switchView("library");
$("tasks-tab").onclick = $("use-ai").onclick = () => switchView("tasks");
$("task-settings").onclick = attempt(() => showAI());
function openPicker(task = null) {
  $("picker-query").value = "";
  $("picker-status").textContent = `${state.selection.size}개 선택됨`;
  $("picker-complete").onclick = attempt(async () => {
    if (task && !state.selection.size) {
      $("picker-status").textContent = "자료를 한 개 이상 선택하세요.";
      return;
    }
    $("picker").close();
    if (task) await startTask(task);
  });
  renderPicker();
  $("picker").showModal();
}

async function startTask(task, request = { task, ids: [...state.selection], extra: $("task-extra").value.trim() }) {
  if (state.taskRunning) return;
  if (task === "custom" && !request.extra.trim()) {
    $("task-status").textContent = "AI에 요청할 내용을 입력하세요.";
    $("task-extra").focus();
    return;
  }
  if (!request.ids.length) {
    openPicker(task);
    return;
  }
  if (!state.external) {
    $("task-status").textContent = "구독 AI를 켠 뒤 같은 작업 버튼을 다시 누르세요.";
    await showAI();
    return;
  }
  const items = request.ids.map((id) => state.all.find((item) => item.id === id));
  if (items.some((item) => !item || item.status !== "ready")) {
    $("task-status").textContent = "본문을 읽을 수 없는 자료를 제외하고 작업을 다시 누르세요.";
    return;
  }
  const needsConsent = items.filter((item) => item.local_only);
  if (!needsConsent.length) {
    await runTask(task, request);
    return;
  }
  $("task-consent-items").replaceChildren(...needsConsent.map((item) => node("li", item.title)));
  $("task-consent-accept").onclick = async () => {
    const accept = $("task-consent-accept");
    if (accept.disabled) return;
    accept.disabled = true;
    $("task-consent-cancel").disabled = true;
    $("task-consent-error").textContent = "";
    try {
      for (const item of needsConsent) await write("items/" + item.id, "PATCH", { local_only: false });
      $("task-consent").close();
      await refresh();
      await runTask(task, request);
    } catch (error) {
      if ($("task-consent").open) $("task-consent-error").textContent = error.message;
      else $("task-status").textContent = error.message;
    } finally {
      accept.disabled = false;
      $("task-consent-cancel").disabled = false;
    }
  };
  $("task-consent-error").textContent = "";
  $("task-consent").showModal();
}

$("pick-items").onclick = () => openPicker();
$("task-consent").addEventListener("cancel", (event) => {
  if ($("task-consent-accept").disabled) event.preventDefault();
});
$("picker-query").oninput = renderPicker;
document.querySelectorAll("[data-task]").forEach((control) => {
  control.onclick = attempt(() => startTask(control.dataset.task));
});
window.addEventListener("popstate", () => renderRoute(true));
$("map-tab").onclick = () => switchView("map");
$("view2").onclick = () => { state.mode = "2D"; renderMap(); };
$("view3").onclick = () => { state.mode = "3D"; renderMap(); };
$("zoom-in").onclick = () => zoomMap(1.2);
$("zoom-out").onclick = () => zoomMap(1 / 1.2);
$("reset").onclick = () => {
  Object.assign(cameraView, { scale: 1, x: 0, y: 0 });
  scene?.reset();
};
$("search").onsubmit = (event) => { event.preventDefault(); clearNotice(); state.query = $("query").value.trim(); listPages.search = 1; attempt(async () => { await refresh(); if (state.view === "library") renderList(); })(); };
$("kind").onchange = attempt(async () => { listPages.search = 1; await refresh(); });
$("quick-text").onclick = () => openCapture();
$("write-note").onclick = () => openCapture(true);
$("processing-tab").onclick = () => switchView("processing");

function applyAIStatus(status) {
  state.external = status.mode === "subscription";
  $("ai-settings").textContent = state.external ? "AI 연결됨" : status.plan_permission ? "구독 AI 켜기" : status.connected ? "AI 연결 상태" : "AI 연결";
}
async function showAI(message = "") {
  const status = await api("ai/status");
  applyAIStatus(status);
  $("external-label").hidden = !state.external;
  $("ai-remote-help").hidden = !status.remote;
  $("ai-login").hidden = Boolean(status.remote);
  $("ai-login-help").hidden = Boolean(status.remote);
  $("ai-logout").hidden = Boolean(status.remote) || !status.connected;
  $("ai-login").textContent = status.connected ? "ChatGPT에 다시 로그인" : "ChatGPT로 로그인";
  $("ai-usage-help").hidden = !state.external;
  $("ai-subscription").hidden = Boolean(status.remote) || !status.plan_permission || state.external || Boolean(status.reconnect);
  $("ai-reconnect").hidden = Boolean(status.remote) || !status.reconnect;
  $("ai-credits-off").checked = false;
  $("ai-enable-message").textContent = "";
  $("ai-connection").textContent = message || status.message || (status.reconnect ? "AI 연결을 복원할 수 없습니다. 인터넷 연결을 확인해 주세요." : "") || (state.external
    ? "ChatGPT에 연결되어 있습니다. AI 작업은 이 계정의 구독 사용량을 사용합니다. " + status.email
    : status.connected
      ? "연결 계정: " + status.email + (status.plan_permission ? " · 크레딧 설정을 확인한 뒤 AI를 켜세요." : " · 구독 사용 권한이 필요합니다.")
      : "로컬 모드입니다. ChatGPT로 로그인한 뒤 구독 사용량을 켤 수 있습니다.");
  renderTasks();
  if (!$("ai-dialog").open) $("ai-dialog").showModal();
}
function aiAction(action) {
  return async () => {
    try { await action(); }
    catch (error) { $("ai-connection").textContent = error.message; }
  };
}
$("ai-settings").onclick = attempt(() => showAI());
$("ai-reconnect").onclick = $("ai-settings").onclick;
$("ai-login").onclick = aiAction(async () => {
  const result = await write("ai/login", "POST");
  location.assign(result.url);
});
$("ai-credits-off").onchange = () => { $("ai-enable-message").textContent = ""; };
$("ai-enable").onclick = async () => {
  const message = $("ai-enable-message");
  if (!$("ai-credits-off").checked) {
    message.textContent = "ChatGPT 사용량 설정에서 크레딧 사용과 자동 충전을 끈 뒤 위 확인란에 체크하세요.";
    $("ai-credits-off").focus();
    return;
  }
  const button = $("ai-enable");
  button.disabled = true;
  message.textContent = "구독 권한을 확인하는 중입니다.";
  try {
    await write("ai/enable", "POST", { credits_disabled: true });
    await showAI();
  } catch (error) {
    message.textContent = error.message;
  } finally {
    button.disabled = false;
  }
};
$("ai-logout").onclick = aiAction(async () => {
  const result = await write("ai/logout", "POST");
  await showAI(result.revoked ? "연결을 해제했습니다." : "이 PC의 연결을 지웠습니다. ChatGPT 설정에서 원격 연결도 확인하세요.");
});
$("file-select").onclick = () => { state.pickingExternal = $("upload-consent").checked; $("files").click(); };
$("capture-file").onclick = () => {
  state.pickingExternal = state.external && $("capture-form").elements.external.checked;
  $("files").click();
};
$("files").onchange = attempt(async () => {
  const files = Array.from($("files").files);
  $("files").value = "";
  if ($("capture").open) $("capture").close();
  $("upload-consent").checked = false;
  await upload(files, state.pickingExternal);
});
$("capture-form").onsubmit = (event) => {
  event.preventDefault();
  clearNotice();
  const scope = noticeScope;
  attempt(async () => {
    const data = new FormData(event.target);
    try {
      await write("capture", "POST", { title: data.get("title"), url: data.get("url"), text: data.get("text"), external: state.external && data.has("external") });
    } catch (error) {
      $("capture-error").textContent = error.message;
      return;
    }
    $("capture").close();
    notify("자료를 저장했습니다.", scope);
    await refresh();
  })();
};
document.addEventListener("click", (event) => {
  if (event.target.dataset.close) $(event.target.dataset.close).close();
});
for (const name of ["dragover", "drop"]) {
  document.addEventListener(name, (event) => {
    if (event.dataTransfer?.types.includes("Files")) event.preventDefault();
  });
}
$("drop").ondragover = (event) => { event.preventDefault(); $("drop").classList.add("drag"); };
$("drop").ondragleave = () => $("drop").classList.remove("drag");
$("drop").ondrop = (event) => {
  event.preventDefault(); $("drop").classList.remove("drag");
  const allow = $("upload-consent").checked;
  $("upload-consent").checked = false;
  attempt(upload)(Array.from(event.dataTransfer.files), allow);
};
document.addEventListener("paste", (event) => {
  if (event.target.matches("input, textarea, [contenteditable]") || document.querySelector("dialog[open]")) return;
  const files = Array.from(event.clipboardData?.files || []);
  if (files.length) {
    event.preventDefault();
    const allow = state.view === "home" && $("upload-consent").checked;
    $("upload-consent").checked = false;
    attempt(upload)(files, allow);
    return;
  }
  const text = event.clipboardData?.getData("text/plain").trim();
  if (!text) return;
  event.preventDefault(); openCapture();
  $("capture-form").elements[/^https?:\/\/\S+$/.test(text) ? "url" : "text"].value = text;
});
attempt(async () => {
  if ("scrollRestoration" in history) history.scrollRestoration = "manual";
  applyAIStatus(await api("ai/status"));
  $("external-label").hidden = !state.external;
  renderRoute();
  await refresh();
  const callback = new URLSearchParams(location.search).get("chatgpt");
  if (callback) {
    history.replaceState(history.state, "", location.pathname + location.hash);
    await showAI(callback === "failed" ? "로그인을 완료하지 못했습니다. 다시 시도하세요." : "");
  }
  let currentDate = localDate();
  setInterval(() => {
    const date = localDate();
    if (date !== currentDate) {
      currentDate = date;
      if (state.view === "library") { listPages.search = 1; renderList(); }
      if (state.view === "home") renderLearningHome();
    }
    if (!document.querySelector("dialog[open]") && (state.view === "processing" || state.view === "map" || $("detail-retry")?.disabled && state.view === "detail" || state.all.some((item) => processingGroup(item) === "active"))) attempt(refresh)();
  }, 900);
})();
