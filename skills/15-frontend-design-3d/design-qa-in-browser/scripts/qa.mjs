#!/usr/bin/env node
// Browser QA for a web page or a static site folder: console/page errors, failed requests, broken images,
// horizontal overflow and small tap targets at several viewport widths, plus an axe-core accessibility scan
// and full-page screenshots. Free tools only.
//
// Setup (once, in your project):   npm i -D playwright @axe-core/playwright && npx playwright install chromium
// Usage:
//   node qa.mjs ./dist                          # serves the folder on 127.0.0.1 (random port) and checks it
//   node qa.mjs http://localhost:3000           # checks a running dev server
//   node qa.mjs ./dist --out qa-report --widths 375,768,1440 --fail-on serious --no-screenshots
//
// Network: a folder target is served only on 127.0.0.1; the browser loads whatever the page requests.
// Exit code: 0 = pass, 1 = QA failures (see --fail-on), 2 = setup/usage error.

import { createServer } from "node:http";
import { readFile, stat, mkdir, writeFile } from "node:fs/promises";
import { existsSync, statSync } from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

const MIME = {
  ".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
  ".mjs": "text/javascript; charset=utf-8", ".json": "application/json", ".svg": "image/svg+xml",
  ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp",
  ".avif": "image/avif", ".ico": "image/x-icon", ".woff": "font/woff", ".woff2": "font/woff2", ".ttf": "font/ttf",
  ".glb": "model/gltf-binary", ".gltf": "model/gltf+json", ".txt": "text/plain; charset=utf-8",
  ".webm": "video/webm", ".mp4": "video/mp4",
};
const IMPACT_ORDER = ["minor", "moderate", "serious", "critical"];

/** Serve a folder on 127.0.0.1 with a random port. Returns { url, close }. */
export async function serveStatic(root) {
  const base = path.resolve(root);
  const server = createServer(async (req, res) => {
    try {
      const urlPath = decodeURIComponent(new URL(req.url, "http://x").pathname);
      let file = path.resolve(base, "." + urlPath);
      if (file !== base && !file.startsWith(base + path.sep)) { res.writeHead(403).end(); return; }
      if (existsSync(file) && statSync(file).isDirectory()) file = path.join(file, "index.html");
      const body = await readFile(file);
      res.writeHead(200, { "content-type": MIME[path.extname(file).toLowerCase()] || "application/octet-stream" });
      res.end(body);
    } catch {
      res.writeHead(404, { "content-type": "text/plain" }).end("not found");
    }
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address();
  return { url: `http://127.0.0.1:${port}/`, close: () => new Promise((r) => server.close(r)) };
}

async function loadDeps() {
  try {
    const { chromium } = await import("playwright");
    const axeMod = await import("@axe-core/playwright");
    return { chromium, AxeBuilder: axeMod.default ?? axeMod.AxeBuilder };
  } catch (e) {
    const err = new Error("Missing dependencies. Run: npm i -D playwright @axe-core/playwright && npx playwright install chromium");
    err.code = "DEPS";
    throw err;
  }
}

/**
 * Run QA on a URL or a folder.
 * @returns {Promise<object>} report
 */
export async function runQa({ target, widths = [375, 768, 1440], outDir = null, screenshots = true, axe = true,
                              axeWidth = null, timeoutMs = 30000 } = {}) {
  const { chromium, AxeBuilder } = await loadDeps();
  let server = null;
  let url = target;
  if (existsSync(target) && (await stat(target)).isDirectory()) {
    server = await serveStatic(target);
    url = server.url;
  }
  if (outDir) await mkdir(outDir, { recursive: true });
  const browser = await chromium.launch();
  const report = { target, url, widths: {}, axe: null, generatedAt: new Date().toISOString() };
  try {
    for (const width of widths) {
      const context = await browser.newContext({ viewport: { width, height: 900 } });
      const page = await context.newPage();
      const consoleErrors = [], pageErrors = [], failedRequests = [];
      page.on("console", (m) => { if (m.type() === "error") consoleErrors.push(m.text().slice(0, 300)); });
      page.on("pageerror", (e) => pageErrors.push(String(e.message || e).slice(0, 300)));
      page.on("requestfailed", (r) => failedRequests.push(`${r.failure()?.errorText ?? "failed"} ${r.url()}`.slice(0, 300)));
      page.on("response", (r) => { if (r.status() >= 400) failedRequests.push(`HTTP ${r.status()} ${r.url()}`.slice(0, 300)); });
      let loadError = null;
      try {
        await page.goto(url, { waitUntil: "networkidle", timeout: timeoutMs });
      } catch (e) {
        loadError = String(e.message || e).slice(0, 300);
      }
      const dom = loadError ? null : await page.evaluate(() => {
        const vw = window.innerWidth;
        const overflowing = [];
        for (const el of document.querySelectorAll("body *")) {
          const r = el.getBoundingClientRect();
          if (r.width > 0 && r.right > vw + 1 && getComputedStyle(el).position !== "fixed") {
            const id = el.id ? `#${el.id}` : "";
            const cls = typeof el.className === "string" && el.className.trim() ? "." + el.className.trim().split(/\s+/).slice(0, 2).join(".") : "";
            overflowing.push(`${el.tagName.toLowerCase()}${id}${cls}`);
            if (overflowing.length >= 5) break;
          }
        }
        const brokenImages = [...document.images].filter((i) => i.complete && i.naturalWidth === 0).map((i) => i.currentSrc || i.src).slice(0, 10);
        const small = [];
        for (const el of document.querySelectorAll("a[href], button, input, select, textarea, [role=button], [tabindex]:not([tabindex='-1'])")) {
          const r = el.getBoundingClientRect();
          const visible = r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== "hidden";
          const inline = getComputedStyle(el).display === "inline" && el.closest("p, li");
          if (visible && !inline && (r.width < 24 || r.height < 24)) small.push(`${el.tagName.toLowerCase()} ${Math.round(r.width)}x${Math.round(r.height)}`);
        }
        return {
          title: document.title,
          lang: document.documentElement.getAttribute("lang"),
          viewportMeta: !!document.querySelector('meta[name="viewport"]'),
          h1Count: document.querySelectorAll("h1").length,
          horizontalOverflow: document.documentElement.scrollWidth > vw + 1,
          overflowingElements: overflowing,
          brokenImages,
          smallTargets: small.slice(0, 10),
          smallTargetCount: small.length,
          text: document.body ? document.body.innerText.slice(0, 20000) : "",
          actions: [...document.querySelectorAll("a[href], button, input[type=submit], [role=button]")]
            .filter((el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; })
            .map((el) => (el.innerText || el.value || el.getAttribute("aria-label") || "").trim().slice(0, 80))
            .filter(Boolean).slice(0, 60),
        };
      });
      let screenshot = null;
      if (screenshots && outDir && !loadError) {
        screenshot = path.join(outDir, `w${width}.png`);
        await page.screenshot({ path: screenshot, fullPage: true });
      }
      report.widths[width] = { loadError, consoleErrors, pageErrors, failedRequests, screenshot, ...(dom || {}) };
      const isAxeWidth = axe && !loadError && width === (axeWidth ?? Math.max(...widths));
      if (isAxeWidth) {
        const results = await new AxeBuilder({ page })
          .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"])
          .analyze();
        const counts = { critical: 0, serious: 0, moderate: 0, minor: 0 };
        const violations = results.violations.map((v) => {
          counts[v.impact ?? "minor"] += v.nodes.length;
          return { id: v.id, impact: v.impact, help: v.help, nodes: v.nodes.length,
                   targets: v.nodes.slice(0, 3).map((n) => n.target.join(" ")) };
        });
        report.axe = { width, counts, violations };
      }
      await context.close();
    }
  } finally {
    await browser.close();
    if (server) await server.close();
  }
  if (outDir) await writeFile(path.join(outDir, "report.json"), JSON.stringify(report, null, 2));
  return report;
}

/** Returns a list of failure strings given a report and a minimum axe impact that fails ("none" disables). */
export function failures(report, failOn = "serious") {
  const out = [];
  for (const [w, r] of Object.entries(report.widths)) {
    if (r.loadError) out.push(`[${w}px] page failed to load: ${r.loadError}`);
    if (r.consoleErrors?.length) out.push(`[${w}px] ${r.consoleErrors.length} console error(s)`);
    if (r.pageErrors?.length) out.push(`[${w}px] ${r.pageErrors.length} uncaught page error(s)`);
    if (r.horizontalOverflow) out.push(`[${w}px] horizontal overflow: ${r.overflowingElements.join(", ") || "document"}`);
    if (r.brokenImages?.length) out.push(`[${w}px] ${r.brokenImages.length} broken image(s)`);
  }
  if (failOn !== "none" && report.axe) {
    const min = IMPACT_ORDER.indexOf(failOn);
    for (const v of report.axe.violations) {
      if (IMPACT_ORDER.indexOf(v.impact ?? "minor") >= min) out.push(`axe ${v.impact}: ${v.id} (${v.nodes} node(s)) ${v.help}`);
    }
  }
  return out;
}

function printSummary(report, fails) {
  console.log(`QA: ${report.target}`);
  for (const [w, r] of Object.entries(report.widths)) {
    const flags = [
      r.loadError ? "LOAD ERROR" : null,
      `console:${r.consoleErrors?.length ?? 0}`, `pageerr:${r.pageErrors?.length ?? 0}`,
      `failedreq:${r.failedRequests?.length ?? 0}`, `overflow:${r.horizontalOverflow ? "YES" : "no"}`,
      `brokenimg:${r.brokenImages?.length ?? 0}`, `smalltargets:${r.smallTargetCount ?? 0}`,
    ].filter(Boolean).join("  ");
    console.log(`  ${String(w).padStart(5)}px  ${flags}`);
  }
  if (report.axe) {
    const c = report.axe.counts;
    console.log(`  axe @${report.axe.width}px  critical:${c.critical} serious:${c.serious} moderate:${c.moderate} minor:${c.minor}`);
  }
  console.log(fails.length ? `\nFAIL (${fails.length})\n  - ${fails.join("\n  - ")}` : "\nPASS");
}

function parseArgs(argv) {
  const args = { target: null, out: null, widths: [375, 768, 1440], failOn: "serious", screenshots: true, axe: true };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a === "--out") args.out = argv[++i];
    else if (a === "--widths") args.widths = argv[++i].split(",").map((n) => parseInt(n, 10)).filter(Boolean);
    else if (a === "--fail-on") args.failOn = argv[++i];
    else if (a === "--no-screenshots") args.screenshots = false;
    else if (a === "--no-axe") args.axe = false;
    else if (a === "-h" || a === "--help") args.help = true;
    else if (!args.target) args.target = a;
    else throw new Error(`unexpected argument: ${a}`);
  }
  if (!["critical", "serious", "moderate", "minor", "none"].includes(args.failOn)) throw new Error(`bad --fail-on ${args.failOn}`);
  return args;
}

async function main() {
  let args;
  try {
    args = parseArgs(process.argv.slice(2));
  } catch (e) {
    console.error(String(e.message)); process.exit(2);
  }
  if (args.help || !args.target) {
    console.log("usage: node qa.mjs <url-or-folder> [--out DIR] [--widths 375,768,1440] [--fail-on critical|serious|moderate|minor|none] [--no-screenshots] [--no-axe]");
    process.exit(args.help ? 0 : 2);
  }
  try {
    const report = await runQa({ target: args.target, widths: args.widths, outDir: args.out ?? (args.screenshots ? "qa-report" : null),
                                 screenshots: args.screenshots, axe: args.axe });
    const fails = failures(report, args.failOn);
    printSummary(report, fails);
    process.exit(fails.length ? 1 : 0);
  } catch (e) {
    console.error(e.code === "DEPS" ? e.message : `error: ${e.stack || e}`);
    process.exit(2);
  }
}

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) main();
