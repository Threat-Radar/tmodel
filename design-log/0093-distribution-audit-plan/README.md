# DL-0093: distribution audit plan

## Request

The sponsor (@nymble) asked an agent (Claude Code), on 2026-12-18, for a tool that
measures the packages and code in a distribution release (size, categories, risk,
provenance, review), reads the system and its SBOMs, builds a repo-resident knowledge
graph, and gives per-release dashboard data with a summary at the top. The sponsor asked to look
at m-of-n and tradar for trust schema practice, then at tmodel, chose "tradar
measures, tmodel models" on 2026-12-18 and asked for the plans to be written into the
repositories.

## Produced

| file | what it is |
|---|---|
| `project/PLAN-0005-distribution-audit.md` | The plan for tmodel's part, and the object-model additions an ADR would have to accept |

Companion plans in other repositories: tradar `docs/plans/dist-audit.md` and
trillium-base `docs/proposals/release-audit.md`.

## Choices made here

These are the agent's choices. No person has reviewed them yet.

- **A PLAN, not an ADR.** The additions change the object model, which only an ADR can
  accept (CONTRIBUTING §5), so they are listed as proposals.
- **Placement on the reified `build_composed_of` edge** rather than a new class, to
  keep ADR-0004's stable ids; held open in §5.
- **Review of a component digest** framed as the C1 edge DEC-001b already asks for,
  not as a new mechanism.

## Accepted / rejected

Nothing yet.
