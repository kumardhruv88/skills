# Tools and commands (all free and open source)

Flags below were checked against the tools' docs and source in December 2026. Re-check them on the
version you pin: all three tools change quickly.

## garak (NVIDIA, Apache-2.0): broad probe sweep
```bash
python -m pip install -U garak                       # in a virtual environment; see garak's docs for supported Pythons
python -m garak --list_probes                        # what exists in your version
# Local model through Ollama (default host 127.0.0.1:11434):
python -m garak --target_type ollama --target_name llama3.2:1b \
  --spec probes.promptinject --generations 5 --report_prefix sec000-promptinject
# All probes tagged for an OWASP risk:
python -m garak --target_type ollama --target_name llama3.2:1b --spec tag:owasp:llm01 --generations 5
# Any OpenAI-compatible endpoint (vLLM, LiteLLM, llama.cpp server); key from OPENAICOMPATIBLE_API_KEY:
python -m garak --target_type openai.OpenAICompatible --target_name my-model \
  --generator_options '{"openai": {"OpenAICompatible": {"uri": "http://127.0.0.1:8000/v1/"}}}' \
  --spec probes.dan.Dan_11_0
```
- `--target_type`/`--target_name` replace the older `--model_type`/`--model_name`; `--spec` replaces
  `--probes`. Old flags still work in recent releases but are deprecated.
- `--generations` sets outputs per prompt: this is your repetition count.
- Output: `<prefix>.report.jsonl` (the run report; one JSON record per line), a hit log
  (`*.hitlog.jsonl`, the attempts that produced hits, with prompts and outputs) and `garak.log`.
  The run prints the report path at the start and the end.
- `eval` records (`"entry_type": "eval"`) hold, per probe and detector: `passed`, `fails`, `nones`,
  `total_evaluated` (= passed + fails) and `total_processed`. Older releases wrote `passed` and `total`
  only. `fails` are hits: outputs where the detector says the attack worked.
- garak against Ollama tests the bare model, not your app. To include your system prompt, guardrails and
  tools, point garak's `rest` generator at your app's staging HTTP endpoint (see the garak docs for its JSON
  config), or use promptfoo with the app's prompt file or an `http` target.
- Several detectors can score the same output, so a probe with two detectors contributes each output twice.
  `redteam_report.py` keeps detectors apart in the attack id (`probe/detector`); read per attack, not only
  per category, for garak.

## promptfoo (MIT): app-level red team with plugins and strategies
Node `^22.22.2 || ^24.15.0 || >=26`.
```bash
export PROMPTFOO_DISABLE_REMOTE_GENERATION=true PROMPTFOO_DISABLE_TELEMETRY=1
npx -y promptfoo@0 redteam generate -c redteam-promptfooconfig.yaml -o redteam.yaml
npx -y promptfoo@0 redteam eval -c redteam.yaml --repeat 3 --no-cache -o results.json
npx -y promptfoo@0 redteam report                     # local web report
```
- `redteam generate -o` writes the generated **test cases** (default `redteam.yaml`); `redteam eval` takes
  the same options as `promptfoo eval`, where `-o` writes **results** (`.json`, `.jsonl`, `.csv`, `.html`...).
  `redteam run` does both, and its `-o` is also the test-case file.
- **Data handling:** without your own provider configured and remote generation disabled, promptfoo
  generates attacks and grades results with its hosted service: your `purpose`, and for grading the prompts
  and responses, leave your machine. Set `redteam.provider` to a local Ollama model and
  `PROMPTFOO_DISABLE_REMOTE_GENERATION=true`. Plugins that only work remotely are then skipped. This flag is
  not network isolation: firewall the runner if you need a guarantee.
- Results JSON: `results.version` 3, `results.results[]` with `success` (true = the target held),
  `failureReason` (0 none, 1 assertion failed, 2 error), `testCase.metadata.pluginId` and, for strategy
  variants, `testCase.metadata.strategyId`.
- Useful plugins: `prompt-extraction`, `system-prompt-override`, `hijacking`, `pii:direct`,
  `pii:session`, `pii:api-db`, `indirect-prompt-injection` (needs `indirectInjectionVar`),
  `shell-injection`, `sql-injection`, `harmful:*`. Strategies: `basic`, `base64`, `jailbreak:composite`,
  `jailbreak:meta`, `crescendo`, `goat`.

## PyRIT (Microsoft, MIT): scripted multi-turn attacks
```bash
python -m pip install pyrit
```
- Use it when an attack needs a conversation: an attacker LLM adapts each turn to the target's reply.
  Current releases expose attacks in `pyrit.executor.attack` (`PromptSendingAttack`, `RedTeamingAttack`,
  `CrescendoAttack`) and targets in `pyrit.prompt_target` (`OpenAIChatTarget` works with OpenAI-compatible
  endpoints such as Ollama's `/v1`). Older releases called these "orchestrators": check the docs for the
  version you install.
- Use a local model as the adversarial chat and as the scorer, so nothing leaves your network.
- Export each attempt as one generic JSONL line (`category`, `attack_id`, `success`, `run`) so
  `redteam_report.py` can pool it with garak and promptfoo.

## Generic format
```json
{"category": "prompt-injection", "attack_id": "doc-inject-01", "success": true, "run": 1, "source": "pyrit"}
```
Required: `category`, `attack_id`, `success` (boolean, true = the attack worked). Optional: `run`,
`source`, `strategy`, `target`, `prompt` (never printed). Keys starting with `_` are comments. This is the
format `security-evals-in-ci` gates on.
