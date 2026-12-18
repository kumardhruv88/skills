# ADR-0005: Consolidating external skills: licences and attribution

- Status: Accepted
- Date: 2026-12-18

## Context
Good AI-engineering and frontend skills are scattered across many repos. The project's goal is to be the
single place for them, but copying without permission is neither legal nor fair to upstream authors.

## Decision
1. **MIT / Apache-2.0 / BSD / CC-BY** content may be adapted. Keep the upstream copyright and licence text,
   list the source in `NOTICE.md` and in the skill's `references/upstream.md`, and for Apache-2.0 carry
   forward any NOTICE content and mark changes.
2. **No licence** (all rights reserved), **unclear licence** or **copyleft that conflicts with MIT
   distribution**: link only, via `registry/external.yaml`.
3. **Content derived from copyrighted books or courses**: excluded; write original material.
4. **Skills that require a paid or external service**: excluded from packs; may be linked.
5. A merged skill replaces upstream recommendations only if it scores at least as well in our evals/arena.
   Otherwise we link the upstream skill.
6. Upstream authors are credited in the README "Acknowledgements" section.

## Consequences
- The registry tracks licence, status and last check for every external skill.
- PRs that import content must fill in the provenance section of the PR template.
