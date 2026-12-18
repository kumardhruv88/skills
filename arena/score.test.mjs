// Unit tests for the pure scoring function (no browser needed): node --test arena/score.test.mjs
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { scoreReport } from "./score.mjs";

const checks = JSON.parse(readFileSync(new URL("./briefs/01-landing-page/checks.json", import.meta.url), "utf8"));
const GOOD_TEXT = "Elmford Table Tennis Club. Friday, 7:00pm – 9:30pm at Elmford Community Hall, 12 Mill Lane. " +
  "£4 per session, your first session is free. Beginners welcome. Bring indoor trainers and a water bottle. " +
  "Email bookings@elmford-tt.example";

function page(overrides = {}) {
  return { loadError: null, consoleErrors: [], pageErrors: [], failedRequests: [], horizontalOverflow: false,
           overflowingElements: [], brokenImages: [], smallTargetCount: 0, lang: "en", viewportMeta: true,
           title: "Elmford TTC", h1Count: 1, text: GOOD_TEXT, actions: ["Book your free session"], ...overrides };
}
const report = (w = {}, axe = { counts: {}, violations: [] }) =>
  ({ widths: { 375: page(w[375]), 768: page(w[768]), 1440: page(w[1440]) }, axe });

test("perfect page scores 100", () => {
  assert.equal(scoreReport(report(), checks).score, 100);
});

test("load error scores 0", () => {
  assert.equal(scoreReport(report({ 375: { loadError: "timeout" } }), checks).score, 0);
});

test("missing facts cost 6 each", () => {
  const r = report({ 1440: { text: GOOD_TEXT.replace("12 Mill Lane", "").replace("£4", "") } });
  assert.equal(scoreReport(r, checks).score, 88);
});

test("missing book action and lorem", () => {
  const r = report({ 1440: { actions: ["Contact"], text: GOOD_TEXT + " lorem ipsum" } });
  assert.equal(scoreReport(r, checks).score, 82);
});

test("caps apply: overflow at all widths max -18, errors max -15", () => {
  const bad = { horizontalOverflow: true, consoleErrors: ["a", "b"], pageErrors: ["c"] };
  const r = report({ 375: bad, 768: bad, 1440: bad });
  assert.equal(scoreReport(r, checks).breakdown.overflow, 18);
  assert.equal(scoreReport(r, checks).breakdown.errors, 15);
});

test("axe penalties per rule with cap", () => {
  const violations = Array.from({ length: 10 }, (_, i) => ({ id: `r${i}`, impact: "critical" }));
  assert.equal(scoreReport(report({}, { counts: {}, violations }), checks).breakdown.accessibility, 35);
  const one = [{ id: "color-contrast", impact: "serious" }];
  assert.equal(scoreReport(report({}, { counts: {}, violations: one }), checks).score, 95);
});

test("page basics", () => {
  const r = report({ 1440: { lang: null, viewportMeta: false, title: "", h1Count: 0 } });
  assert.equal(scoreReport(r, checks).score, 87);
});
