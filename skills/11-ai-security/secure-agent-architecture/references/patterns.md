# The patterns in detail

Sources: Beurer-Kellner et al., *Design Patterns for Securing LLM Agents against Prompt Injections*
(arXiv:2506.08837, 2025); Debenedetti et al., *Defeating Prompt Injections by Design* (CaMeL,
arXiv:2503.18813, 2025); Meta AI, *Agents Rule of Two* (2025). Summaries below are in our own words.

All six patterns accept the same premise: once an LLM agent has read untrusted input, that input must not be
able to trigger consequential actions. Each pattern gives up some flexibility to get that guarantee.

## Action-selector
**How:** the model maps a request to one of a fixed set of actions (or a fixed sequence). Tool results never
go back to the model. It works like a switch.
**Gives up:** everything that is not on the menu; no reasoning over tool results.
**Limit:** the user's own prompt can still pick a bad menu item. Keep menu actions safe for any user to
call, or combine with context-minimization.
**Fits:** customer-service routers ("track my order" maps to a fixed API call), intent to command.

## Plan-then-execute
**How:** before reading any untrusted data, the agent commits to a fixed list of tool calls. Tool outputs can
fill arguments of later calls but cannot add, remove or reorder calls. This is control-flow integrity.
**Gives up:** plans that adapt to what the data says.
**Limit:** the paper is explicit that injected data can still change arguments, for example the body or
recipients of an email. Pair it with a provenance policy (as in `scripts/plan_executor.py`).
**Fits:** email/calendar assistants ("send today's schedule to my boss"), report pipelines.

## LLM map-reduce
**How:** each untrusted item goes to its own isolated LLM call with no harmful tools (map). The results are
combined (reduce) by code, or by an LLM only if the map outputs are constrained (bool, number, enum,
validated schema).
**Gives up:** cross-item reasoning and free-text output from the map step.
**Limit:** a malicious item can still control its own map result (a resume can rate itself highly). It
cannot affect the other items or trigger actions.
**Fits:** screening resumes, classifying reviews, scanning many files for a property.

## Dual LLM
**How:** a privileged LLM plans and calls tools but never sees untrusted text. A quarantined LLM processes
untrusted text with no tools. Its output comes back as a symbolic variable (`$VAR1`) that the orchestrator,
not a model, substitutes into tool arguments; or as a tightly constrained value.
**Gives up:** the privileged LLM cannot read or reason about the content behind a variable.
**Limit:** the quarantined LLM can still be injected and produce attacker-chosen output. The variable is
still untrusted data: do not let it reach sensitive arguments (use provenance labels).
**Fits:** general assistants that summarize or extract from documents and then act on the user's instruction.
Origin: S. Willison, 2023.

## Code-then-execute
**How:** the agent writes a program (in a restricted language) that calls tools and calls unprivileged LLMs
to process untrusted text. The program is fixed before untrusted data is seen. It generalizes
plan-then-execute with loops and branches.
**Gives up:** engineering effort: you need a safe interpreter.
**Limit:** as with plan-then-execute, injected data can still change arguments. CaMeL closes this with
capabilities and policies.
**Fits:** high-assurance agents with multi-step, data-dependent tasks.

## Context-minimization
**How:** after the user's prompt has been turned into an action or query, remove it from the context so it
cannot steer later steps or the final answer.
**Gives up:** a reply that reacts to details of the prompt.
**Limit:** it addresses injection in the user's own prompt, not untrusted data from other sources.
**Fits:** public chatbots that turn a question into a database query, then answer only from the query result.

## CaMeL in one page
- **P-LLM** (privileged) turns the user's query into code. It sees only the query.
- **Q-LLM** (quarantined) parses untrusted data into a structured value. It has no tools and can say it lacks
  the information instead of guessing.
- A custom **interpreter** runs the code and attaches **capabilities** to every value: where it came from
  (sources) and who may read it (readers). Values derived from other values inherit their capabilities,
  including through control flow (a branch on untrusted data taints what happens inside it).
- **Security policies** are functions checked before each tool call, for example "the recipient of an email
  must come from the user" or "a document may only be shared with people who can already read it".
- The paper reports that CaMeL solves 77% of AgentDojo tasks with provable security, against 84% for the
  undefended system: some utility is lost, by design.

## How `scripts/plan_executor.py` maps to this
| CaMeL idea | In the script |
|---|---|
| P-LLM writes a fixed program | The plan JSON, parsed into immutable objects before any tool runs |
| Data cannot change control flow | Tool outputs are stored as JSON data and only reached through `ref` |
| Capabilities on values | Each value is labelled trusted (plan literals) or untrusted, with source step ids |
| Label propagation | `"output": "inherit"` gives untrusted output when any input is untrusted |
| Policies before tool calls | Per-argument `trusted` / `any` / `allow_values`, checked statically and again before each call |
| Not modelled | Readers (confidentiality), control-flow dependencies (plans have no branches), a code interpreter |

## Choosing between dual LLM and plan-then-execute
Use plan-then-execute when the whole tool sequence is known from the request. Use dual LLM (or both) when the
agent must also understand untrusted content, for example to pick out a date or draft a reply. In both,
anything a quarantined model returns is untrusted.
