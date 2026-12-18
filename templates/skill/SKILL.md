---
name: your-skill-name
description: One or two sentences saying WHAT this skill does and WHEN to use it. Include the words a user would actually type (symptoms, tool names, goals). Max 1024 characters.
license: MIT
compatibility: e.g. Python 3.10+; Docker optional; works on cpu tier.
metadata:
  domain: NN-domain-name
  type: playbook
  tier: bronze
  hardware: cpu
  tags: tag-one,tag-two
  verified: "YYYY-MM-DD"
  version: "0.1.0"
---

# Skill Title

## When to use
- Situations and user phrasings that should trigger this skill.

## When not to use
- Nearby situations where another skill fits better (link it).

## Inputs to gather first
1. Facts the agent must check or ask before acting.

## Procedure
1. Step with a concrete action and expected observation.
2. Decision point:

   | If | Then |
   |---|---|
   | condition A | do X |
   | condition B | do Y |

## Verification
- How the agent proves the result is correct (command, metric, test, threshold).

## Security notes
- Required if the skill touches models, data, tools or user input. Link the relevant
  `skills/11-ai-security/...` skill.

## Common mistakes
- Mistake → why it's wrong → what to do instead.

## References
- [references/details.md](references/details.md): deeper material, loaded only when needed.
- External sources with versions.
