# DL-0087 — First human RiskScore (#310)

## Request

Implement #310: allow an authorized human to create the first RiskScore for a
newly proposed threat, using the existing review workspace and calculator.
Coordinate the additive frontend contract with #305; AI project generation and
operation-ID persistence belong to #309.

## Produced

- An explicit `create_risk_score` object in the existing rating/combined-save API,
  with a server-generated ID, exact threat/damage context, explicit optional
  stakeholder and at least one real human impact rating.
- Context options and a separate creation permission. Existing impact updates
  retain their exact-ID and scope checks.
- Validation before atomic commit, consistent saved-revision views, first-score
  duplicate prevention, persistence/reopen checks and executable synthetic mocks.
- Updated generated review fixtures for the additive context fields. Existing
  frontend parsers ignore these additions; production creation controls are not
  implemented here. `engine/HUMAN_REVIEW.md` carries the proposed contract.

The shared Desktop checkout reported damaged Git pack files. Work uses an
independent clone and worktree based on main `91a1ec6`; no shared pack, existing
worktree, user file or library pin was repaired or changed.

## Decisions and rejected approaches

- Keep the existing schema and formula. No default human ratings, mitigation
  completion or automatic AI/canonical approval.
- Use an explicit creation object. Overloading an unknown/missing existing
  RiskScore ID could turn a typo into an unintended assessment.
- Limit this operation to the first score for a threat. Existing matching or
  other-scope scores are surfaced for exact updates, not overwritten or padded
  with another assessment. Broader multi-scope authoring is a separate feature.
- Validate damage choices through the same effective relationships as the risk
  engine. Stakeholders are explicit existing model Party choices (or null),
  never an automatically inferred owner/reviewer.
- Do not copy just the selected route into the new RiskScore: that could exclude
  a higher-risk alternative. Keep the calculator's whole-threat route scope.
- Do not mix a creation with existing-impact updates. Initial values belong to
  the creation object; reviews and legitimate feasibility updates can share its
  one atomic save.

## Human review and integration status

At the initial implementation, the user authorized starting #310. No implementation
approval, frontend contract agreement, human research sign-off or proposal acceptance is claimed. Synthetic
ratings/reviews are test inputs only. The contract and mocks are prepared for
review with @kriishnaa-18; no message was posted on another person's behalf.

Validation results are recorded after the checks below complete. Publishing and
opening a PR require the user's separate confirmation under the saved workflow.

## Validation

- The first-score request is refused by unchanged main at `91a1ec6`; its context
  exposes no creation permission. New regression cases exercise that missing path.
- **40 creation/validation tests**, plus real authenticated HTTP/save/reopen and
  executable mock coverage. The first focused service/HTTP pass has **113 passed**.
- Full engine suite: **2,043 passed, 24 skipped**. The source-suite invocation
  explicitly targets `engine/tests`; collecting the entire repository also
  collects the library's standalone test script, which exits during collection.
- Pinned LinkML 1.12.1 integration/contract run: **4 passed**. Real project
  creation persists the score, keeps original YAML and assertions unchanged,
  rejects a stale replay and reopens the same saved views after server restart.
- Rebuilt standalone engine, all smoke checks and **10 packaged tests passed**,
  including both existing-score updates and first-score creation/save/reopen
  with no system Python or LinkML on the launched process's PATH.
- Frontend typecheck and production build pass. All **929 frontend tests pass**
  with `--maxWorkers=1`; the parallel run has **928 passed and one existing
  canvas popover-focus failure**. All **26 canvas browser tests** pass in
  isolation, and **58 focused review tests** pass. No unrelated canvas source
  change is included.
- The existing frontend still reads its established permission fields; a
  compatibility test verifies all five explicitly instead of requiring its
  parser to adopt an additive capability before its form ships. A new handoff
  test consumes the first-score context and saved views. The development-only
  read-only mock explicitly disables the new capability. No production creation
  form or parser integration is claimed.
- **40 publishing tests**, preview freshness (10 models, 686 library records),
  identity/link guards, architecture validation (**30 documents, 0 errors**),
  Ruff lint/format, CLI health and authored whitespace pass.
- The unchanged pinned library validates: **686 records, 0 errors, 99 existing
  warnings**. No library record or pin was edited.

The new API documentation and mocks are proposed, ready to share for frontend
review. Fresh hosted CI and a teammate's implementation/contract review are
required after an authorized push; local checks do not substitute for either.

## Review follow-up — 2026-12-03

@Clovier approved the original implementation on `42d70a4`. @kriishnaa-18
verified matrix behavior, persistence and the #305/#309 integration and agreed
with the additive request/response direction, but requested changes before final
contract sign-off. The user authorized addressing these findings locally.

- **Final candidate scope:** the original pre-save check could be invalidated by
  a review in that same transaction. A new score's damage is now checked against
  the final candidate's effective relationships after all review/rating updates,
  before validation, view calculation or commit. Losing the only effective link
  rejects the whole save; an independent surviving authored link remains valid.
- **Impact-only threat target:** refresh exposes existing threats separately as
  `review_targets.threats`. Explicit `route_id: null` selects only impact context,
  including creation and subsequent exact-ID updates. It grants no Assertions
  or feasibility owners. Missing/forged route IDs never become threat selections.
  No synthetic attack path, feasibility default or alternate risk rule is added.
- **Stakeholder policy:** the engine offers and accepts only existing people or
  organizations for new scores, plus explicit null. Software agents remain
  provenance authors, not new stakeholder choices. Existing scores retain their
  original scope and remain editable by exact ID, even with a legacy agent scope.
- **Handoff:** the contract documents null selection, final-candidate errors and
  impact-plus-feasibility saves. A new executable impact-only fixture includes
  discovery, creation, exact-ID updates, permissions and invalid scope cases;
  the existing route mocks stay compatible. Production form adoption stays #305.

Rejected approaches: require a fake path to rate impact; silently fall back from
invalid route IDs; rely only on schema validation for effective damage scope;
filter stakeholders in the UI alone; rewrite legacy scores to satisfy a policy
for new choices. Each either broadens permissions, loses valid input or changes
existing evidence. Research acceptance and sponsor approval are unaffected.

Regression checks reproduce the original defects (seven selected cases fail on
the original implementation) and pass after the fixes. Real HTTP tests exercise
schema-valid impact-only save/restart/exact-ID update and verify all workspace
files remain unchanged when a combined save invalidates its damage scope.
Final frontend contract sign-off and a fresh implementation review remain pending;
the earlier approval covers only the original head.

### Follow-up validation

- Full engine suite: **2,061 passed, 24 skipped**. The 62 first-score tests now
  include 15 additional service regressions, two additional real-project HTTP
  cases and the new executable impact-only contract case.
- Pinned LinkML 1.12.1 integration/contract checks: **7 passed**, including
  impact-only project save/restart/update and atomic invalid-scope rejection.
- Rebuilt standalone engine and its smoke checks pass. All **11 packaged tests
  pass**, including the added impact-only save/reopen case with no system Python
  or LinkML in the launched process's environment.
- Frontend typecheck/build and the **929-test frontend suite** pass. The updated
  contract file's **14 tests** pass with the additional impact-only saved-view
  compatibility case. The route context parser remains unchanged; #305 adopts
  null selection and creation controls separately.
- **40 publishing tests**, preview freshness, identity/link guards, architecture
  validation (30 documents, zero errors), full-engine Ruff lint/format and
  whitespace checks pass. The unchanged library pin validates with 686 records,
  zero errors and the existing 99 warnings.
- Hosted CI must run on the follow-up commit after an authorized push. No native
  UI creation-form rehearsal or completed #305 integration is claimed here.
