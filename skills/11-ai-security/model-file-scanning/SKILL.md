---
name: model-file-scanning
description: Check model and checkpoint files for code-execution risk before loading them - pickle-based PyTorch .pt/.pth/.bin/.ckpt, joblib and .pkl files can run arbitrary code on load. Statically scans pickle opcodes without loading (script included), prefers safetensors/GGUF/ONNX, uses torch.load(weights_only=True), pins Hugging Face revisions, avoids trust_remote_code and Keras Lambda layers, and verifies hashes/signatures. Use when the user downloads a model or dataset from Hugging Face or elsewhere, loads a checkpoint, accepts uploaded models, sets up an ML supply chain, or asks if a model file is safe.
license: MIT
compatibility: Python 3.10+ (stdlib only) for scripts/scan_pickle.py; it never imports torch or loads the file. Optional free scanners - modelscan (Apache-2.0), picklescan (MIT), fickling (LGPL-3.0).
metadata:
  domain: 11-ai-security
  type: review
  tier: bronze
  hardware: cpu
  tags: security,supply-chain,pickle,pytorch,huggingface,safetensors,mlops
  owasp-llm: LLM03,LLM04
  owasp-agentic: ASI04,ASI05
  atlas: AML.T0010,AML.T0018
  verified: "2026-12-18"
  version: "0.1.0"
---

# Model File Scanning

`pickle` is a program, not a data format: loading a pickle can import `os` and call `system`. Most PyTorch
checkpoints, scikit-learn/joblib models and many `.bin` files are pickles. Treat downloading a model like
downloading an executable.

## When to use
- Before loading any model/checkpoint you did not produce: Hugging Face, GitHub releases, Kaggle, colleagues,
  user uploads, an agent that "found a model".
- Setting up a training/inference pipeline or model registry that ingests third-party weights.
- Reviewing code that calls `torch.load`, `pickle.load`, `joblib.load`, `np.load(allow_pickle=True)`,
  `keras.models.load_model`, or `from_pretrained(..., trust_remote_code=True)`.

## When not to use
- Behavioural backdoors (a model that misbehaves on a trigger) can't be found by file scanning; they need
  evals with trigger probes and trusted provenance. Use this skill for code-execution risk, then evaluate.

## Procedure
1. **Prefer formats that can't carry code:** `safetensors` for weights, GGUF for llama.cpp, ONNX (watch for
   custom ops). If a safetensors version exists on the hub, download only that
   (`allow_patterns=["*.safetensors", "*.json"]`).
2. **Scan before loading** anything pickle-based:
   ```bash
   python scripts/scan_pickle.py path/to/model_dir      # exit 1 if dangerous
   ```
   It walks pickle opcodes with `pickletools` (no execution), simulates the stack and memo to resolve
   imports, lists every imported global, and labels it **dangerous** (os, subprocess, builtins eval/exec,
   socket, pickle-in-pickle, `torch.load`, `torch.fx`, unresolvable `STACK_GLOBAL`, ...), **unknown** (needs
   review) or safe (an exact allowlist: torch tensor rebuilds, storages and dtypes, numpy arrays,
   OrderedDict). Handles PyTorch zip archives, concatenated legacy pickles, and `.npy`/`.npz` object arrays;
   unreadable archive members and members larger than `--max-member-bytes` (default 2 GiB) are flagged.
   For a second opinion, run `modelscan -p path` or `picklescan --path path` (both free).
3. **Load defensively even after a clean scan:**
   - `torch.load(f, weights_only=True)` (the default since PyTorch 2.6; never pass `weights_only=False` for
     untrusted files). Add needed classes with `torch.serialization.add_safe_globals` instead.
   - `np.load(f, allow_pickle=False)`; avoid `joblib`/`pickle` for untrusted input entirely.
   - Keras 3 `.keras` files: `load_model(path, safe_mode=True)` (the default), on Keras 3.9 or newer (older
     versions had a safe_mode bypass, CVE-2025-1550). `safe_mode` does **not** cover legacy `.h5` files: reject
     untrusted `.h5` models outright, and avoid Lambda layers.
   - `from_pretrained(..., trust_remote_code=False)`; if remote code is truly needed, read it and pin the
     revision.
4. **Pin and verify provenance:** pin hub downloads to a commit hash (`revision="<sha>"`), record sha256 of
   every file, prefer publishers you can verify, and verify signatures where offered (OpenSSF model signing /
   Sigstore). Re-scan when the pinned revision changes.
5. **Contain the load:** load unvetted files in a throwaway container/VM with no network and no credentials.
   Never load user-uploaded models in the web app process.
6. **Automate:** run the scanner in CI on any model artefact and in your registry's ingestion step; block on
   `dangerous`, require human review on `unknown`.

## Verification
- `scan_pickle.py` exits 0 for every artefact you ship or load, and the result is stored with its sha256.
- Grep shows no `weights_only=False`, `allow_pickle=True` or `trust_remote_code=True` on untrusted paths.
- Hub downloads are pinned to a commit hash.

## Common mistakes
- Trusting a file because it is on a popular hub, or because the hub's scanner showed no warning.
- Renamed pickles: `.bin`, `.ckpt`, `.dat` and even `.safetensors`-named files can be pickles; check content.
- Converting to safetensors by loading the untrusted pickle first (the load is the attack). Convert in a sandbox.
- Assuming `weights_only=True` makes every file safe: it narrows the attack surface but still parses
  attacker input; keep PyTorch updated.

## Security notes
The scanner never unpickles or imports the scanned file and makes no network calls. Static scanning can be
evaded (e.g. novel gadgets, unusual opcode tricks); `unknown` means "review", not "safe". Keep crafted test
pickles out of shared model directories and never load them outside tests.

## References
- [references/formats.md](references/formats.md): format-by-format risk table and safe loading snippets.
- PyTorch `torch.load` security notes; Hugging Face Hub pickle scanning docs; Trail of Bits, *Never a dill
  moment: exploiting ML pickle files*; JFrog and ProtectAI reports on malicious hub models (2024-2025).
