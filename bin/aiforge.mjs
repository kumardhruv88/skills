#!/usr/bin/env node
// AIFORGE launcher: `npx github:kumardhruv88/skills <args>` shows our banner and runs the Python installer
// (tools/skillctl/install.py) that ships in this package. No npm publish, no dependencies.
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import path from "node:path";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const installer = path.join(root, "tools", "skillctl", "install.py");
const args = process.argv.slice(2);
const userArgs = args.length ? args : ["--list"];

// Python launchers to try, in order. `py -3` is the Windows launcher.
const candidates = process.platform === "win32"
  ? [["py", ["-3"]], ["python", []], ["python3", []]]
  : [["python3", []], ["python", []]];

for (const [cmd, pre] of candidates) {
  const probe = spawnSync(cmd, [...pre, "-c", "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"],
    { stdio: "ignore" });
  if (probe.status !== 0) continue;
  // Install into the directory the user ran npx from, not npx's cache folder.
  const run = spawnSync(cmd, [...pre, installer, "--project-dir", process.cwd(), ...userArgs],
    { stdio: "inherit" });
  process.exit(run.status ?? 1);
}

console.error("AIFORGE needs Python 3.10+ (free: https://www.python.org/downloads/). " +
  "Install it, then run this command again.");
process.exit(1);
