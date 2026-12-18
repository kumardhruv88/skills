# Description Patterns

The `description` decides whether the skill is ever used. Agents see only `name` + `description` until they
choose to load a skill.

## Formula

```
<What it does, concretely>. Use when <situations>, e.g. <user phrasings / symptoms / tool names>.
```

## Bad → good

| Bad | Why | Good |
|---|---|---|
| "Helps with machine learning." | No job, no trigger | "Diagnose PyTorch training where loss becomes NaN/Inf, spikes or stops decreasing, using an ordered triage (data → LR → precision → gradients → init). Use when the user reports NaN loss, exploding gradients, loss spikes or a stuck training curve." |
| "Use this for all frontend work." | Over-broad: loads everywhere | "Audit a web page for WCAG 2.2 AA accessibility issues (contrast, keyboard, focus, ARIA, labels) with axe-core and manual checks. Use when the user asks about accessibility, a11y, screen readers, contrast or an accessibility audit." |
| "RAG skill." | Name-only | "Build, review and version a golden evaluation dataset for a RAG system… Use when the user asks how to evaluate RAG, wants test questions, or says answers seem worse." |
| "Advanced, best-in-class, production-grade security." | Marketing words don't match how users ask | "Review an agent skill or plugin before installing… Use when the user wants to install a third-party skill or asks 'is this skill safe?'" |

## Trigger testing worksheet

| Prompt | Should trigger? | Did it? |
|---|---|---|
| (a realistic phrasing) | yes | |
| (a symptom description) | yes | |
| (a tool-name mention) | yes | |
| (a nearby task for another skill) | no | |
| (a generic request) | no | |

Rewrite the description until the table is all correct. Then copy the "should" and "should not" prompts
into `evals/cases.yaml`.
