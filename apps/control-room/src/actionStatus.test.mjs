import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import ts from "typescript";

// Run with node --test on Node 20 without a TS loader or emitted files.
const source = readFileSync(new URL("./actionStatus.ts", import.meta.url), "utf8");
const { outputText } = ts.transpileModule(source, {
  compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 },
});
const { countActions, matchesQueue, queueLabel, statusText } = await import(
  `data:text/javascript,${encodeURIComponent(outputText)}`
);

test("paused execution needs attention but is neither proposed nor ready", () => {
  assert.equal(queueLabel("awaiting_human"), "Awaiting human");
  assert.equal(statusText("awaiting_human"), "Awaiting human");
  const statuses = ["proposed", "awaiting_human", "approved", "executed", "failed", "blocked", "rejected"];
  const counts = countActions(statuses.map(status => ({ status })));
  assert.deepEqual(statuses.filter(s => matchesQueue(s, "needs_you")), ["proposed", "awaiting_human"]);
  assert.deepEqual(statuses.filter(s => matchesQueue(s, "ready")), ["approved"]);
  assert.equal(counts.needsYou, 2);
  for (const status of statuses) assert.equal(counts[status], 1);
  assert.equal(counts.unknown, 0);
});

test("unrecognized statuses remain visible only in All and cannot corrupt counts", () => {
  const statuses = ["future_state", "constructor", "__proto__", "needsYou", "", null];
  for (const status of statuses) {
    assert.equal(queueLabel(status), "Unknown");
    assert.equal(matchesQueue(status, "all"), true);
    assert.equal(matchesQueue(status, "needs_you"), false);
    assert.equal(matchesQueue(status, "ready"), false);
  }
  const counts = countActions(statuses.map(status => ({ status })));
  assert.equal(counts.unknown, statuses.length);
  assert.equal(counts.needsYou, 0);
  assert.ok(Object.values(counts).every(Number.isFinite));
  assert.equal(statusText("future_state"), "Unknown (future_state)");
});
