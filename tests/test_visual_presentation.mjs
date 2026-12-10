import assert from "node:assert/strict";
import { cloudColor, newestPage, reviewDue } from "../web/presentation.js";

for (const size of [0, 1, 10, 11, 21]) {
  const records = Array.from({ length: size }, (_, index) => ({
    id: String(index).padStart(2, "0"), created: "2026-01-01T00:00:00Z",
  }));
  const page = newestPage(records, 1);
  assert.equal(page.items.length, Math.min(10, size));
  assert.equal(page.total, Math.max(1, Math.ceil(size / 10)));
  const all = Array.from({ length: page.total }, (_, index) => newestPage(records, index + 1).items).flat();
  assert.deepEqual(all.map(({ id }) => id), records.toReversed().map(({ id }) => id));
  assert.equal(newestPage(records, 99).current, page.total);
}
assert.equal(newestPage([
  { id: "a", created: "2026-01-01T01:00:00+09:00" },
  { id: "b", created: "2026-01-01T00:00:00Z" },
], 1).items[0].id, "b");
assert.equal(cloudColor(12), cloudColor(12));
assert.notEqual(cloudColor(12), cloudColor(42));
assert.notEqual(cloudColor(12, "file-a"), cloudColor(12, "file-b"));
console.log("Newest ordering, pagination boundaries and stable cloud colors passed.");
const reviewItems = [
  { id: "fresh", created: "2026-12-03" },
  { id: "due", created: "2026-11-29", recommendation: { kind: "review", state: "scheduled", date: "2026-12-01" } },
  { id: "future", created: "2026-12-02", recommendation: { kind: "review", state: "scheduled", date: "2026-12-02" } },
  { id: "done", created: "2026-12-01", recommendation: { kind: "review", state: "done", date: "2026-11-30" } },
];
assert.equal(reviewDue(reviewItems[1], "2026-11-30"), false);
assert.equal(reviewDue(reviewItems[1], "2026-12-01"), true);
assert.equal(reviewDue(reviewItems[3], "2026-12-01"), false);
assert.deepEqual(newestPage(reviewItems, 1, true, "2026-12-01").items.map(({ id }) => id),
  ["due", "fresh", "future", "done"]);
