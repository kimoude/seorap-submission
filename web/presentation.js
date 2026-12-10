export function newestPage(items, requestedPage, preserveOrder = false) {
  const ordered = preserveOrder ? items : [...items].sort((a, b) => {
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
