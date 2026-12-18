#!/usr/bin/env node
// Arena self-test: the scorer must rank the good fixture high and the flawed fixture low, and must detect the
// specific planted flaws. Needs playwright + chromium (CI installs them). Exit 1 on any failed expectation.
import path from "node:path";
import { fileURLToPath } from "node:url";
import { scoreSite } from "../score.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const expectations = [];
const expect = (cond, msg) => expectations.push([Boolean(cond), msg]);

const good = await scoreSite({ brief: "01-landing-page", site: path.join(HERE, "good-site") });
const bad = await scoreSite({ brief: "01-landing-page", site: path.join(HERE, "flawed-site") });
const g = good.result, b = bad.result;
console.log(`good-site:   ${g.score}/100\n  ${g.issues.join("\n  ") || "(no issues)"}`);
console.log(`flawed-site: ${b.score}/100\n  ${b.issues.join("\n  ")}`);

expect(g.score >= 90, `good-site scores >= 90 (got ${g.score})`);
expect(b.score <= 50, `flawed-site scores <= 50 (got ${b.score})`);
expect(g.score - b.score >= 40, "gap between good and flawed >= 40");
const has = (re) => b.issues.some((i) => re.test(i));
expect(has(/overflow/), "detects horizontal overflow");
expect(has(/console\/page error/), "detects the uncaught script error");
expect(has(/broken image|HTTP 404/), "detects the broken image");
expect(has(/forbidden: Placeholder/), "detects lorem ipsum");
expect(has(/missing <html lang>/), "detects missing lang");
expect(has(/h1 elements/), "detects multiple h1");
expect(has(/axe (critical|serious)/), "axe reports serious/critical issues");
expect(has(/no visible action/), "detects missing Book action");

let failed = 0;
for (const [ok, msg] of expectations) {
  console.log(`${ok ? "PASS" : "FAIL"}  ${msg}`);
  if (!ok) failed++;
}
process.exit(failed ? 1 : 0);
