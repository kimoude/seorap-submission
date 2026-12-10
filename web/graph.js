const ignored = new Set("회사 학교 일상 관심사 미분류 테스트 자료 문서 메모 기록 정리 관련 결과 내용을 대한 위해 함께 이번 다음 있는 했다".split(" "));
const terms = (text) => new Set((text.toLowerCase().match(/[가-힣]{2,}|[a-z]{3,}/g) || []).filter((term) => !ignored.has(term)));

export function relationships(items) {
  const candidates = new Map();
  const byId = new Map(items.map((item) => [item.id, item]));
  for (const item of items) {
    const tags = new Set(item.tags.flatMap((tag) => {
      const key = tag.trim().toLowerCase();
      return key.length >= 2 && !ignored.has(key) ? [key] : [];
    }));
    for (const token of new Set([...tags, ...terms(item.title + " " + item.summary)])) {
      if (!candidates.has(token)) candidates.set(token, []);
      candidates.get(token).push({ id: item.id, tag: tags.has(token) });
    }
  }
  const pairs = new Map();
  for (const [token, matches] of candidates) {
    if (matches.length > 80) continue;
    for (let i = 0; i < matches.length; i++) {
      for (let j = i + 1; j < matches.length; j++) {
        const [left, right] = [matches[i].id, matches[j].id].sort();
        const key = left + ":" + right;
        const pair = pairs.get(key) || { left, right, tags: [], words: [] };
        (matches[i].tag && matches[j].tag ? pair.tags : pair.words).push(token);
        pairs.set(key, pair);
      }
    }
  }
  const links = [...pairs.values()]
    .filter((pair) => pair.tags.length || pair.words.length >= 2)
    .map((pair) => ({ ...pair, score: pair.tags.length * 4 + pair.words.length,
      reason: [pair.tags.length && "공통 태그 · " + pair.tags.slice(0, 4).join(", "),
        pair.words.length && "공통 핵심어 · " + pair.words.slice(0, 4).join(", ")].filter(Boolean).join(" / ") }))
    .sort((a, b) => b.score - a.score || a.left.localeCompare(b.left) || a.right.localeCompare(b.right));
  const neighbors = new Map();
  for (const link of links) {
    for (const [id, other] of [[link.left, link.right], [link.right, link.left]]) {
      const matches = neighbors.get(id) || [];
      if (matches.length < 8) matches.push({ item: byId.get(other), reason: link.reason });
      neighbors.set(id, matches);
    }
  }
  return { links, neighbors };
}

export function place(entries, links) {
  const mapped = new Map(entries.map((entry, index) => {
    const angle = index * 2.399963 - Math.PI / 2;
    const distance = entries.length === 1 ? 0 : Math.sqrt((index + 1) / entries.length);
    entry.x = Math.cos(angle) * distance * .79;
    entry.y = Math.sin(angle) * distance * .73;
    entry.z = Math.sin(index * 1.7) * .16;
    return [entry.key, entry];
  }));
  const buckets = new Map();
  for (const entry of entries) for (const item of entry.items) {
    if (!buckets.has(item.id)) buckets.set(item.id, []);
    buckets.get(item.id).push(entry.key);
  }
  const grouped = new Map();
  for (const link of links) for (const a of buckets.get(link.left) || []) {
    for (const b of buckets.get(link.right) || []) {
      if (a === b) continue;
      const [left, right] = [a, b].sort();
      const key = JSON.stringify([left, right]);
      const edge = grouped.get(key) || { a: mapped.get(left), b: mapped.get(right), count: 0, reason: link.reason };
      edge.count++;
      grouped.set(key, edge);
    }
  }
  const degrees = new Map();
  const edges = [...grouped.values()].sort((a, b) => b.count - a.count).filter(({a, b}) => {
    if ((degrees.get(a.key) || 0) >= 5 || (degrees.get(b.key) || 0) >= 5) return false;
    degrees.set(a.key, (degrees.get(a.key) || 0) + 1);
    degrees.set(b.key, (degrees.get(b.key) || 0) + 1);
    return true;
  });
  return { entries, edges };
}

export function mountFlat(host, graph, view) {
  const surface = document.createElement("div");
  surface.className = "graph-flat";
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 100 100");
  svg.setAttribute("preserveAspectRatio", "none");
  svg.setAttribute("aria-hidden", "true");
  const x = (entry) => 50 + entry.x * 47;
  const y = (entry) => 50 + entry.y * 47;
  for (const {a,b} of graph.edges) {
    const line = document.createElementNS(ns, "line");
    for (const [key, value] of Object.entries({ x1:x(a), y1:y(a), x2:x(b), y2:y(b) })) line.setAttribute(key, value);
    line.dataset.start = a.key;
    line.dataset.end = b.key;
    svg.append(line);
  }
  surface.append(svg);
  for (const entry of graph.entries) {
    const control = document.createElement("button");
    control.type = "button";
    control.className = "graph-node";
    control.dataset.mapKey = entry.key;
    control.style.left = x(entry) + "%";
    control.style.top = y(entry) + "%";
    control.style.setProperty("--node", entry.color);
    if (entry.matches === 0) control.classList.add("dimmed");
    const dot = document.createElement("span");
    dot.className = entry.items.length > 1 ? "graph-dot cluster" : "graph-dot";
    const label = document.createElement("span");
    label.className = "graph-label";
    label.textContent = entry.label;
    if (entry.detail) {
      const info = document.createElement("small");
      info.textContent = entry.detail;
      label.append(info);
    }
    control.title = [entry.label, entry.detail].filter(Boolean).join(" · ");
    control.onclick = entry.open;
    control.append(dot, label);
    surface.append(control);
  }
  if (graph.center) {
    const center = document.createElement("span");
    center.className = "graph-center";
    center.textContent = graph.center;
    surface.append(center);
  }
  const applyView = () => {
    surface.style.transform = `translate(${view.x * 50}%, ${view.y * 50}%) scale(${view.scale})`;
  };
  applyView();
  host.append(surface);
  let drag = null;
  const down = (event) => {
    if (event.target.closest("button") || event.button !== 0) return;
    drag = { pointer: event.pointerId, x: event.clientX, y: event.clientY, left: view.x, top: view.y };
    host.setPointerCapture(event.pointerId);
  };
  const move = (event) => {
    if (drag?.pointer !== event.pointerId) return;
    view.x = drag.left + (event.clientX - drag.x) * 2 / host.clientWidth;
    view.y = drag.top + (event.clientY - drag.y) * 2 / host.clientHeight;
    applyView();
  };
  const stop = () => { drag = null; };
  const wheel = (event) => {
    event.preventDefault();
    view.scale = Math.min(2.6, Math.max(.65, view.scale * (event.deltaY < 0 ? 1.12 : 1 / 1.12)));
    applyView();
  };
  const events = { pointerdown: down, pointermove: move, pointerup: stop, pointercancel: stop, wheel };
  for (const [name, callback] of Object.entries(events)) host.addEventListener(name, callback, { passive: false });
  const highlight = (key) => {
    for (const control of surface.querySelectorAll(".graph-node")) {
      control.setAttribute("aria-pressed", String(control.dataset.mapKey === key));
    }
    for (const line of svg.children) {
      line.classList.toggle("map-linked", Boolean(key && (line.dataset.start === key || line.dataset.end === key)));
      line.classList.toggle("map-unlinked", Boolean(key && line.dataset.start !== key && line.dataset.end !== key));
    }
  };
  return { applyView, highlight, reset: applyView, dispose() {
    for (const [name, callback] of Object.entries(events)) host.removeEventListener(name, callback);
    surface.remove();
  } };
}

