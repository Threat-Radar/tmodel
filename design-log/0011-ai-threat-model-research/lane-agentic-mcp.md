---
schema: "archdoc/v1"
id: DL-0011-lane-agentic-mcp
title: "RPT-0014 agentic/MCP WAVE 1 bibliography completion (#78)"
type: process
status: draft
version: "0.1.4"
date: "2026-11-25"
updated: "2026-12-02"
record: RPT-0014
issue: 78
defers_to: ARCH-0001
---

# Agentic/MCP lane: WAVE 1 bibliography

Owner: @paria03. This records the bibliography completion pass requested for
[#78](https://github.com/Threat-Radar/tmodel/issues/78). It does not rerun the
independent calibration or claim human review of newly added metadata.

## Prior work and remaining gap

- Calibration: merged [#117](https://github.com/Threat-Radar/tmodel/pull/117),
  with three pairs of calibration `record.yaml` / `summary.md` files.
- Subset-1: merged [library#22](https://github.com/Threat-Radar/library/pull/22),
  with 19 summarized records; S-0848 reused `cisa-ai-in-ot-principles`.
- Existing source review: @kriishnaa-18 checked five records against their sources
  in [this comment](https://github.com/Threat-Radar/library/pull/22#issuecomment-6355715327).
  Those comments remain the evidence of the earlier check; no new signature or
  approval is inferred from them.
- The remaining WAVE 1 checkbox covered controlled tags, applicability and
  reference expansion. PR #22 explicitly left the reference stubs unfinished.

## This pass

Work started from tmodel `18e28cd` and independent library `ba336a9`. The library
submodule and its pin are unchanged. The implementation is in the library branch
`fix/78-agentic-bibliography-closeout`; this note is on
`docs/78-agentic-bibliography-closeout` in tmodel.

1. Reconciled all 20 assigned subset-1 rows in `wave1-assignments.csv` with their
   library records. Checked the six summary sections, the three applicability
   axes and all four RPT-0014 topic rows. Added the missing lane applicability
   table to the reused CISA summary, explicitly as proposed ratings; retained
   that record's full extraction, tags, primary topic and source metadata.
2. Promoted the lane's 14 AI subject terms to the controlled tag list. Removed
   the redundant `academic`, `community` or `vendor` shelf labels from 17
   source records. Added `prior-art` to `owasp-agentic-threats-mitigations-v1-1`
   and `owasp-mcp-top10-2025`. These are intentional tag-metadata changes; the
   [library audit](https://github.com/Threat-Radar/library/blob/c99758b80aa6f6ebc2cc8075c213af8d0cb54aa4/docs/agentic-mcp-wave1.md)
   records their scope, but its historical wording incorrectly says shelf labels
   were removed from 19 lane-authored tag sets. Only 17 of those 19 records had a
   shelf label to remove; the other two already had none. The removal count here
   is 17. [Library#56](https://github.com/Threat-Radar/library/pull/56) contains the
   corrected audit wording but is still unmerged; this note does not present that
   correction as part of the immutable `c99758b` snapshot. Added an owned topic
   that includes all assigned sources.
3. Read the assigned sources' bibliography or linked security references. Used
   publisher URLs, versioned PDFs, reference numbers and named bibliography
   entries as locators. Compared source identities against all existing library
   records and the 1,181-entry `sources.md` corpus before ingestion.
4. Recorded 147 distinct first-hop works in 190 citation edges. After review
   corrections and resolution of merged references these comprise 12 held
   records, 58 corpus works and 77 new bibliography stubs. Three newly held
   citations resolve to canonical records delivered in merged
   [library#51](https://github.com/Threat-Radar/library/pull/51). `cites` records
   source facts. Reverse library `cited_by` links are removed to follow the
   library reference policy; the conflicting instruction in `LANES.md` is
   corrected in this follow-up.
5. Used `bin/ingest --stub` for each new record. Left every new record at
   `status: stub`, `confidence: low`, with no invented applicability, acceptance
   or `bears_on` claims. @paria03 owns their future reading in #78; any full
   extraction is #73 work after #84. No third-party source document is committed.

The reviewable evidence lives alongside the actual library records:

- `docs/agentic-mcp-wave1.md`: scope, decisions, limitations and ownership;
- `docs/agentic-mcp-wave1/sources.csv`: 20-source assignment and capture audit;
- `docs/agentic-mcp-wave1/references.csv`: 190 citations with source-side locators,
  target identity and disposition.

These artifacts are in [library#53](https://github.com/Threat-Radar/library/pull/53);
this companion note is [tmodel#271](https://github.com/Threat-Radar/tmodel/pull/271).
This tmodel note intentionally does not duplicate the CSVs or bump the library pin.

## Accepted and rejected findings

- **Version drift:** the Khodayari unversioned PDF moved to v2. Fetching v1
  recovers the original recorded SHA-256. Twelve source PDFs, including CISA,
  match their original hashes. Six current HTML pages differ; Lenovo and
  Tracebit required indexed publisher text. Original hashes are preserved,
  rather than silently substituting later pages for prior evidence.
- **Identity changes:** current titles, older citation titles and stable arXiv
  identifiers are distinguished. SecGPT / IsolateGPT and the renamed prompt
  extraction paper do not create duplicate works. The Cursor FAQ does not stand
  in for the two original research publications it cites.
- **Access failures:** four cited targets could not be retrieved. They remain
  explicitly identified, low-confidence stubs without source digests; retrieval
  failure is not presented as a completed reading or a verified paper claim.
- **Source errors:** Jones [5] misidentifies WebArena's arXiv number. Jones [18]
  and Habler [20] provide no verified primary locator for the claimed work.
  Unverifiable claims are documented instead of manufacturing records for them.
- **Scope:** no recursive snowballing, optional news sweep, generic AI/ML methods
  or broad policy bibliography. The library audit gives source-specific
  exclusions and treats catalog sections as parts, not separate publications.
- **Review boundary:** no previous review is repurposed as approval of this pass.
  New metadata, the tag promotion, reference semantics and the added CISA
  applicability rows need review through the normal PR process.

## Review follow-up — 2026-11-26

Address the findings from @Clovier and @Maimcghee on library#53 and tmodel#271:

- Correct Habler [4] to OWASP's Multi-Agentic System Threat Modeling Guide,
  source-corpus S-0761. The other OWASP paper is a different work. Preserve the
  source's OWASP URL as a title/locator frontier citation. The former 10-held
  claim counted one record twice; correcting it restores 147 distinct works
  with nine held identities and 59 corpus works.
- Shorten 14 new overlong/truncated ids and disambiguate Lakera's ChainGuard
  before the unmerged records acquire permanent ids. Retain full issue number
  2106, every content URL, capture hash, title and existing review state. The
  library audit includes the complete id-change CSV.
- Remove duplicate stub additions for arXiv 2305.13860 and 2306.08833. Keep their
  factual citations as frontier entries with explicit pending ids and ownership
  in library#51. This does not edit the other lane's records or create dangling
  links. After #51 merges, those entries can resolve to its canonical ids. This
  change adds 77 stubs rather than 79.
- Remove inverse library `cited_by` links from new stubs, retain forward `cites`,
  and clarify `LANES.md` so later lanes follow the same rule.
- Replace pre-publication statements with PR links and exact CI status.

These are corrections to the proposal in response to review. They do not
record fresh human approval or sign anyone's `reviewed_by` field.

## Validation

Library baseline: 686 records, 381 written, 305 scaffold, 42 fully extracted,
24 topics, 0 errors and 99 warnings. After review corrections: 763 records,
381 written, 382 scaffold, 42 fully extracted, 25 topics, 0 errors and the same
99 warnings. The increase is exactly 77 intentional stubs, not 77 read sources.

Local checks:

- `bin/validate` and `bin/test_yaml.py`;
- `bin/check-requirements` and `bin/check-artifacts` using the pinned validation
  environment;
- `bin/export`, then `bin/reindex`, with one bibliography entry per record and
  no dangling relations;
- `bin/check-pr-extraction ba336a9`, preserving the existing CISA extraction;
- assignment IDs, summary sections, applicability axes, controlled tags,
  reference dispositions, new-stub ownership and forward citations reconciled;
- tmodel `python3 bin/validate-archdoc` and `git diff --check` in both repos.

An isolated trial merge with library#51 at `8fc3878` is conflict-free. Its
combined 1,045 records validate with zero errors and the same 99 warnings;
the two cross-lane arXiv duplicates no longer add warnings. The check does
not modify the peer branch.

The reviewed tmodel head `2ec7cf4` passed all six named hosted CI checks.
@Clovier approved both that head and companion library head `4dc474e` on
2026-11-27. At that time, the old library head `4dc474e` had no hosted
results. Actions were restored under
[#283](https://github.com/Threat-Radar/tmodel/issues/283), and library#55 passed
`validate` and `dco`. The later library#53 head `3f4d12b` passed both hosted
checks and merged as `c99758b` on 2026-11-28; post-merge validation also passed.
The earlier missing result describes only `4dc474e`, not the merged work.

## Final bibliography follow-up — 2026-11-28

Merged current `main` into both branches without changing the tmodel library
pin. Library#51 has now merged, so the pending citations for arXiv 2305.13860
and 2306.08833 resolve to its permanent ids. The same identity check found
Brundage's report, arXiv 1802.07228 / S-0726, now held in that merged work;
Liu's survey citation also resolves to its id. No target record is modified.
Original cited titles, locators, capture limitations and existing reviews remain
unchanged. The audit now has 12 held works, 58 corpus works and 77 new stubs:
147 works / 190 edges, with zero pending PR references.

The combined library has 1,045 records (404 written, 641 scaffold,
42 fully extracted), 25 topics, zero errors and the same 99 warnings. Current
`main` supplies the other lanes' records; this PR still adds only 77 stubs.
The earlier isolated merge experiment is superseded by the actual merge.
The independent reviewer signatures tracked by #284 remain required. That
task is now coordinated by @paria03; library#56 contains the source-check
evidence and corrections. The owner's checklist acceptance does not replace
the partner signature required by R-018. The three earlier corrections on
library#22 are present, with confirmation linked on that PR. No partner
`reviewed_by` value is inferred here. @paria03's reciprocal five-record review
is complete under #285.

Local verification of this follow-up passes: 15 YAML reader tests,
53 requirements files, 181 artifact files (zero errors and 38 existing
warnings), export/reindex, 1,045 bibliography entries and the extraction gate.
The evidence audit reconciles all 20 source records, 190 citations, 77 owned
stubs and 97 topic members. Source content URLs, digests and prior review
fields are unchanged; the tag-metadata cleanup is described explicitly above.
The architecture check passes (29 documents, zero errors), as do
whitespace checks in both repos.

Check the latest exact-head CI results on library#53 and tmodel#271 before
merging. The earlier approval and CI status above apply to their named commits
only; merge the library PR before this companion note.

## Review follow-up — 2026-12-02

Address @kriishnaa-18's remaining documentation note on #271: explicitly identify
and explain the historical audit's 19-versus-17 shelf-removal discrepancy above.
Retain the immutable merged-library reference and distinguish it from the proposed
correction in unmerged library#56. Bibliography totals, source provenance, the
library pin, independent reviewer signatures and the #84 gate are unchanged.

Validation: `python3 bin/validate-archdoc` and `git diff --check`. Compare the linked
historical audit at `c99758b` with the
[proposed correction at `5fa22a9`](https://github.com/Threat-Radar/library/blob/5fa22a9ca7be937cc3339797fb37073586f73eca/docs/agentic-mcp-wave1.md);
both commit references remain immutable. No new human review or source-signature acceptance
is inferred from this documentation correction.

## Issue status and next stage

Once the bibliography change is reviewed and merged, the remaining **WAVE 1**
checkbox can be checked with links to both PRs. Keep #78 open: the sponsor's
[#84 gate](https://github.com/Threat-Radar/tmodel/issues/84) requires comparable
calibration units before scaling extraction and explicitly keeps the lane issues
open. This pass does not declare that gate passed.

Later WAVE 2 work remains the six extraction units listed on #78, their complete
file sets and reconciled `verify.md` files, the required news sweep, and real
review-partner signatures. Neither the calibration comparison nor another
person's review duty is silently assigned a completion status here. The required
five-source signature is tracked in #284, coordinated by @paria03. Recording
the partner's signature remains a separate reviewer action.

Publication uses **Part of #78**, not **Closes #78**. This note does not claim
the independent partner signature or any WAVE 2 completion.
