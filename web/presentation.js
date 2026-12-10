export function reviewDue(item, today) {
  const rec = item.recommendation;
  return rec?.kind === "review" && rec.state === "scheduled" && Boolean(rec.date) && rec.date <= today;
}

export function newestPage(items, requestedPage, preserveOrder = false, reviewDate = "") {
  const ordered = [...items].sort((a, b) => {
    if (reviewDate) {
      const reviewPriority = Number(reviewDue(b, reviewDate)) - Number(reviewDue(a, reviewDate));
      if (reviewPriority) return reviewPriority;
    }
    if (preserveOrder) return 0;
    const difference = Date.parse(b.created) - Date.parse(a.created);
    return difference || b.id.localeCompare(a.id);
  });
  const total = Math.max(1, Math.ceil(ordered.length / 10));
  const current = Math.max(1, Math.min(total, requestedPage));
  return { items: ordered.slice((current - 1) * 10, current * 10), total, current };
}

export function cloudColor(categoryId, itemId = "") {
  const hash = (value) => Array.from(String(value)).reduce((sum, char) => Math.imul(sum ^ char.charCodeAt(0), 16777619) >>> 0, 2166136261);
  const hue = hash(categoryId) % 360;
  if (!itemId) return `hsl(${hue}, 62%, 76%)`;
  const value = hash(itemId);
  return `hsl(${(hue + value % 81 - 40 + 360) % 360}, ${56 + value % 21}%, ${70 + value % 12}%)`;
}

export function shelfColumns(width) {
  return Math.max(1, Math.min(5, Math.floor((width + 12) / 156)));
}

export function shelfRows(items, columns) {
  return Array.from({ length: Math.ceil(items.length / columns) },
    (_, row) => items.slice(row * columns, (row + 1) * columns));
}
