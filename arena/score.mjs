#!/usr/bin/env node
// Design Arena scorer: runs the design-qa-in-browser QA (single source of truth) on a site folder and
// applies the brief's content checks and the deterministic scoring rules documented in arena/README.md.
//
// Usage:
//   node arena/score.mjs --brief 01-landing-page --site path/to/site --label no-skill [--agent X --model Y]
//                        [--min-score 80] [--no-write] [--json]

import { readFile, mkdir, writeFile } from "node:fs/promises";
import { existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { runQa } from "../skills/15-frontend-design-3d/design-qa-in-browser/scripts/qa.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, "..");
const WIDTHS = [375, 768, 1440];
const AXE_PENALTY = { critical: 8, serious: 5, moderate: 2, minor: 0.5 };

export async function loadBrief(brief) {
  const file = path.join(REPO, "arena", "briefs", brief, "checks.json");
  if (!existsSync(file)) throw new Error(`unknown brief ${brief}: ${file} not found`);
  return JSON.parse(await readFile(file, "utf8"));
}

function rx(item) {
  return new RegExp(item.pattern, item.flags ?? "");
}

/** Pure scoring function: (qa report, brief checks) -> { score, breakdown, issues }. */
export function scoreReport(report, checks) {
  const issues = [];
  const breakdown = {};
  const pen = (area, points, cap, why) => {
    const used = breakdown[area] ?? 0;
    const apply = cap === undefined ? points : Math.min(points, cap - used);
    if (apply > 0) {
      breakdown[area] = used + apply;
      issues.push(`-${apply} ${area}: ${why}`);
    }
  };
  const widths = Object.keys(report.widths).map(Number).sort((a, b) => a - b);
  const desktop = report.widths[Math.max(...widths)];
  const mobile = report.widths[Math.min(...widths)];
  if (!desktop || desktop.loadError || !mobile || mobile.loadError) {
    return { score: 0, breakdown: { load: 100 }, issues: ["page failed to load"] };
  }
  const text = desktop.text ?? "";
  for (const item of checks.required ?? []) {
    if (!rx(item).test(text)) pen("content", 6, 48, `missing: ${item.label}`);
  }
  for (const item of checks.actions ?? []) {
    const ok = (desktop.actions ?? []).some((a) => rx(item).test(a)) && (mobile.actions ?? []).some((a) => rx(item).test(a));
    if (!ok) pen("content", 8, undefined, `no visible action: ${item.label}`);
  }
  for (const item of checks.forbidden ?? []) {
    if (rx(item).test(text)) pen("content", 10, undefined, `forbidden: ${item.label}`);
  }
  if (!desktop.lang) pen("basics", 3, undefined, "missing <html lang>");
  if (!desktop.viewportMeta) pen("basics", 5, undefined, "missing viewport meta");
  if (!desktop.title) pen("basics", 2, undefined, "missing <title>");
  if (desktop.h1Count !== 1) pen("basics", 3, undefined, `${desktop.h1Count} h1 elements (want exactly 1)`);

  for (const w of widths) {
    const r = report.widths[w];
    const errs = (r.consoleErrors?.length ?? 0) + (r.pageErrors?.length ?? 0);
    for (let i = 0; i < errs; i++) pen("errors", 5, 15, `[${w}px] console/page error`);
    for (const f of r.failedRequests ?? []) pen("network", 2, 10, `[${w}px] ${f}`);
    if (r.horizontalOverflow) pen("overflow", 6, 18, `[${w}px] horizontal overflow (${(r.overflowingElements ?? []).join(", ")})`);
    for (const img of r.brokenImages ?? []) pen("images", 4, 12, `[${w}px] broken image ${img}`);
  }
  for (let i = 0; i < (mobile.smallTargetCount ?? 0); i++) pen("tap-targets", 1, 5, "small tap target at mobile width");
  for (const v of report.axe?.violations ?? []) {
    pen("accessibility", AXE_PENALTY[v.impact ?? "minor"] ?? 0.5, 35, `axe ${v.impact}: ${v.id}`);
  }
  const total = Object.values(breakdown).reduce((a, b) => a + b, 0);
  return { score: Math.max(0, Math.round((100 - total) * 10) / 10), breakdown, issues };
}

export async function scoreSite({ brief, site, screenshotsDir = null }) {
  const checks = await loadBrief(brief);
  const report = await runQa({ target: site, widths: WIDTHS, outDir: screenshotsDir, screenshots: !!screenshotsDir });
  return { checks, report, result: scoreReport(report, checks) };
}

function parseArgs(argv) {
  const a = { write: true, json: false, minScore: null };
  for (let i = 0; i < argv.length; i++) {
    const k = argv[i];
    const next = () => argv[++i];
    if (k === "--brief") a.brief = next();
    else if (k === "--site") a.site = next();
    else if (k === "--label") a.label = next();
    else if (k === "--agent") a.agent = next();
    else if (k === "--model") a.model = next();
    else if (k === "--min-score") a.minScore = Number(next());
    else if (k === "--no-write") a.write = false;
    else if (k === "--json") a.json = true;
    else throw new Error(`unknown argument ${k}`);
  }
  if (!a.brief || !a.site) throw new Error("usage: node arena/score.mjs --brief <id> --site <folder> --label <name> [--agent A --model M] [--min-score N] [--no-write] [--json]");
  if (!existsSync(a.site)) throw new Error(`site folder not found: ${a.site}`);
  a.label = a.label ?? "unlabelled";
  if (!/^[a-z0-9][a-z0-9._-]*$/i.test(a.label)) throw new Error("label may contain letters, digits, . _ - only");
  return a;
}

async function main() {
  let args;
  try { args = parseArgs(process.argv.slice(2)); } catch (e) { console.error(e.message); process.exit(2); }
  const stamp = new Date().toISOString().replace(/[:.]/g, "-");
  const outDir = path.join(REPO, "reports", "arena", args.brief);
  const shots = args.write ? path.join(outDir, "screenshots", `${args.label}-${stamp}`) : null;
  let scored;
  try {
    scored = await scoreSite({ brief: args.brief, site: args.site, screenshotsDir: shots });
  } catch (e) {
    console.error(e.code === "DEPS" ? e.message : `error: ${e.stack || e}`); process.exit(2);
  }
  const { report, result } = scored;
  const record = {
    brief: args.brief, label: args.label, agent: args.agent ?? null, model: args.model ?? null,
    site: path.relative(REPO, path.resolve(args.site)).split(path.sep).join("/"), scoredAt: new Date().toISOString(),
    score: result.score, breakdown: result.breakdown, issues: result.issues,
    axe: report.axe?.counts ?? null,
  };
  if (args.write) {
    await mkdir(outDir, { recursive: true });
    await writeFile(path.join(outDir, `${args.label}-${stamp}.json`), JSON.stringify(record, null, 2));
  }
  if (args.json) console.log(JSON.stringify(record, null, 2));
  else {
    console.log(`${args.brief} / ${args.label}: ${result.score}/100`);
    for (const i of result.issues) console.log(`  ${i}`);
  }
  process.exit(args.minScore !== null && result.score < args.minScore ? 1 : 0);
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) main();
