# 01 — Landscape: Agent Skill Repositories on GitHub

> Research snapshot: **2026-12-18**. Star counts come from the GitHub REST API on that date.
> Numbers will drift; the *shape* of the landscape is what matters.

## 1. What an "agent skill" is

A skill is a folder containing a `SKILL.md` file (YAML frontmatter + Markdown instructions),
plus optional `scripts/`, `references/` and `assets/`. A coding agent (Claude Code, Codex CLI,
Gemini CLI, Cursor, Copilot, OpenCode, …) sees only each skill's `name` + `description` at
start-up and loads the full body **only when the task matches**. This is called *progressive disclosure*.

The open format is specified at [agentskills.io](https://agentskills.io/specification)
(repo: `agentskills/agentskills`, ~28K★). Install tooling such as Vercel's `npx skills add <owner/repo>`
copies skills into ~40 different agents' skill folders.

## 2. The big general-purpose collections

| Repo | ★ | Type | What it teaches us |
|---|---|---|---|
| mattpocock/skills | 352K | Engineering workflow | Small, composable, opinionated skills |
| obra/superpowers | 340K | SDLC methodology | Skills chained into a full lifecycle (brainstorm → plan → TDD → review) |
| anthropics/skills | 209K | Official reference | Canonical `SKILL.md` structure, `skill-creator` |
| addyosmani/agent-skills | 126K | Production engineering | Practical, senior-engineer voice |
| ComposioHQ/awesome-claude-skills | 82K | Awesome list | Discovery, not authorship |
| hesreallyhim/awesome-claude-code | 60K | Awesome list | Curation of the wider ecosystem |
| sickn33/agentic-awesome-skills | 52K | Mega-catalogue (3,800+) | Scale and categorisation, with little verification |
| anthropics/claude-plugins-official | 50K | Plugin marketplace | Plugin/marketplace packaging |
| wshobson/agents | 44K | Plugins + skills | Multi-agent compatibility |
| github/awesome-copilot | 42K | Copilot ecosystem | Instructions/agents for Copilot |
| vercel-labs/agent-skills | 36K | Frontend/React | High quality in one narrow domain |
| openai/skills | 30K | Codex catalogue | Codex conventions |
| agentskills/agentskills | 28K | **Specification** | The format we must follow |

**Observation:** General software-engineering workflow skills are a solved, saturated market.
A new repo there would be noise.

## 3. AI / ML / data-specific repos (our neighbourhood)

| Repo | ★ | Focus | Gap we observed |
|---|---|---|---|
| Orchestra-Research/AI-Research-SKILLs | 15.3K | 22 categories: architecture → serving → MLOps | **Library-centric** ("how to use vLLM/DeepSpeed"). Little diagnosis or decision guidance, and no measured evals per skill |
| huggingface/skills | 11.5K | HF ecosystem (TRL, datasets, Spaces, SageMaker) | Vendor-centric; several skills assume paid HF Jobs / AWS |
| mukul975/Anthropic-Cybersecurity-Skills | 37.7K | 817 general cybersecurity skills | Classic infosec; AI-system security is a small slice |
| NVIDIA/SkillSpector | 30K | Security scanner *for* skills | Tool, not skills; it shows that skill supply-chain risk is a real concern |
| NVIDIA/SkillEvaluator | 5K | Framework to evaluate skills | Tool; confirms that skill quality measurement is an emerging need |
| BBuf/AI-Infra-Auto-Driven-SKILLS | 1.3K | LLM serving benchmarks, GPU traces | Narrow, expert-level |
| data-goblin/power-bi-agentic-development | 1.1K | Power BI | Proprietary BI tool |
| abdiraimov-otabek/dashboard-design-skill | 1.5K | Dashboard UI | Single skill |
| TYH-labs/unsloth-buddy | 285 | Fine-tuning with Unsloth | Single skill |
| vllm-project/vllm-skills | 108 | vLLM | Official but early |
| intel/gpu-ai-skills | 58 | Intel GPUs | Vendor hardware |
| ai-evals-course/evals-skills | — | 9 eval skills incl. `evaluate-rag` | High quality, narrow |
| timwukp/MLOps-agent-skills | small | 25 MLOps/LLMOps skills | Unverified |
| Arize-ai/arize-skills | 78 | Arize product | Vendor-locked |

AI-security skill repos found (all small, < 1K★): `WaiperOK/ai-agent-security-skills`,
`UnitOneAI/SecuritySkills`, `RedHatProductSecurity/prodsec-skills`, `mattpartida/agent-security`,
`seb1n/awesome-ai-agent-skills` (agent-red-teaming), `alirezarezvani/claude-skills` (ai-security).

## 4. Reference projects that are *not* skills but shape our content

| Repo | ★ | Why it matters |
|---|---|---|
| rasbt/LLMs-from-scratch | 110K | Proves massive demand for "build an LLM yourself" learning paths |
| karpathy/nanoGPT | 66K | Canonical small-GPT pretraining reference |
| karpathy/nanochat | 61K | End-to-end ChatGPT-style pipeline on a budget |
| BerriAI/litellm | 65K | De-facto open-source LLM gateway |
| promptfoo/promptfoo | 28.6K | Evals + red-teaming CLI (MIT) |
| confident-ai/deepeval | 20.3K | LLM evaluation framework |
| vibrantlabsai/ragas (moved from explodinggradients) | 16.6K | RAG evaluation metrics + test-set generation |
| Portkey-AI/gateway | 13.5K | Open-source gateway with guardrail hooks |
| Arize-ai/phoenix | 12.7K | OSS observability & evals |
| data-privacy-stack/presidio (moved from microsoft) | 12.4K | PII detection/redaction |
| NVIDIA/garak | 10.5K | LLM vulnerability scanner |
| NVIDIA-NeMo/Guardrails (moved) | 7.7K | Programmable guardrails |
| microsoft/PyRIT | 5.4K | Red-teaming automation |

## 5. Takeaways

1. **General coding skills are saturated.** We should not compete there.
2. **AI-engineering skills exist but are scattered** across dozens of small repos with different
   formats, quality levels and assumptions (often paid clouds). No single trusted home exists.
3. **The largest AI-specific repo is library documentation.** Frontier models already know library
   APIs. What agents get wrong is **judgment**: diagnosis, trade-offs, safe defaults, and verification.
4. **Measuring skill quality is the emerging frontier** (NVIDIA SkillEvaluator, skillops-eval,
   agent-skills-eval). Almost no collection publishes per-skill evidence that it helps.
5. **AI security is under-served** relative to its importance. The existing skill repos are small, and
   the tooling landscape is moving fast (see [03-ai-security-landscape.md](03-ai-security-landscape.md)).

## Sources

- GitHub REST API (`/repos/{owner}/{repo}`), queried 2026-12-18
- Agent Skills specification — https://agentskills.io/specification
- Vercel, *Introducing skills* — https://vercel.com/blog/introducing-skills
- Hugging Face skills docs — https://huggingface.co/docs/hub/agents-skills
- ai-evals-course/evals-skills — https://github.com/ai-evals-course/evals-skills
- timwukp/MLOps-agent-skills — https://github.com/timwukp/MLOps-agent-skills
- WaiperOK/ai-agent-security-skills — https://github.com/WaiperOK/ai-agent-security-skills
- UnitOneAI/SecuritySkills — https://github.com/UnitOneAI/SecuritySkills
