# #289 — Local human review backend

## Request

Start #289: implement human review and annotation of attack paths, including
corrections, scoped ratings, atomic persistence and consistent risk/view refresh,
while #288 supplies workspace storage and #290 supplies the interface.

## Produced

- Storage-neutral review service using the existing Review, Assertion, Party,
  AttackPath and RiskScore schema, plus the existing #63 calculation.
- Proposed workspace protocol with explicit schema validation, immutable revision
  history and atomic compare-and-save responsibilities for #288.
- Opt-in authenticated local operations; normal startup remains read-only until
  the desktop host supplies a verified session and real workspace adapter.
- Exact route/Assertion binding, correction of one's own review, scoped rating
  updates, structured errors and same-revision report/graph/path/risk results.
- Shared contract, synthetic YAML/JSON examples and automated service/HTTP checks.
- Reused the existing report summary calculation for supplied workspace documents.

This branch includes #269's pending exact-link/risk-scope fixes as a dependency.
No canonical proposal acceptance, schema change or physical storage implementation
was added. The initial implementation left the concrete #288 adapter and native
session integration pending. The follow-up below supplies the contract adapter
and native commands; activation still requires #288. The local identity policy
is proposed for team review, not an accepted ADR.

## Human acceptance and rejection

The user authorized starting #289. No human review of this implementation, API
contract, workspace interface or identity integration has been recorded yet.
The example review verdicts are synthetic test inputs, not human sign-offs.
The user subsequently authorized the initial push and draft PR #291. These
authorizations do not grant permission for later pushes.

## Validation

- Full engine suite: 900 passed, 10 skipped, including 51 new service/HTTP checks.
- Ruff lint and format checks passed; in-process CLI health passed.
- Pinned LinkML validator accepted the initial synthetic model, a saved review
  and rating update, and a revision with cleared feasibility/impact ratings.
- Existing TypeScript report builder consumed the saved-revision report DTO.
- TypeScript/Pages build and generated preview freshness passed without changes
  to published artifacts (10 models, 685 library records).
- Architecture validation, published identity/link guards and whitespace checks
  passed. The pinned library validated with zero errors and 99 existing warnings.

Production save/reopen and packaged-app review testing require #288 and #290
integration. The initial draft PR subsequently passed all 13 hosted checks on e30dc7f.
Those checks do not validate the later local follow-up below.

## PR integration with current main

Opening the draft PR exposed generated-preview conflicts with the branding and
welcome changes merged in #278. Merged current main without changing those
source features, then regenerated the preview using the publishing playbook.
No authored source conflicts required manual resolution. Type checking, all
701 frontend tests, 124 publishing tests, preview freshness, architecture and
published identity/link guards passed. The #289 engine implementation is unchanged.
Whitespace checks against current main passed for authored files; generated
bundled JavaScript retains its upstream template whitespace.


## Earlier finish request: project adapter and native host follow-up

Historical status before #298 merged; the integration below supersedes its pending list.

The user requested finishing #289. Reviewed issue #288 and the published #290
screens in PR #295 (de70e15), including its copy of the workspace contract. The
actual #288 storage implementation is not in any published branch inspected;
#295 describes it as a separate worktree dependency. Its source is required to
finish real persistence integration. The user confirmed that the teammate is
still working on #288; no parallel physical store was created.

Produced locally:

- Merged #269's latest exact damage-scope and human review projection fixes
  (d5647ff); regenerated the browser preview to resolve generated-file conflicts.
- `ProjectReviewWorkspace` delegates to the published `save_version` contract,
  storing optional descriptions and calculated-risk summaries with review changes
  in one operation. The summary retains incomplete counts and unknown categories.
- Imported/read-only models can refresh without an existing reviewer Party.
  Only a verified native principal can create its own person Party on first save,
  in the same candidate as the review/rating updates. Existing agent/organization
  Parties cannot be reclassified; previous documents and provenance are preserved.
- `HostReviewAPI` binds the private native session to the real OS user's
  installation identity and only the host's registered opaque model IDs. It does
  not grant canonical proposal acceptance.
- Native `project_host_session` and `project_host_step` implement #290's command
  names, native path pickers and approved source forms. A fresh HMAC challenge
  verifies the owned engine before revealing its bearer token or selected paths.
  An unrelated/external engine gets no session. Private reviewer identity persists
  across launches; session tokens change per launch. A read-only engine declines
  the session immediately, preserving the existing app startup.
- Bounded draining of modest oversized review requests preserves the structured
  validation error instead of resetting the connection with unread body bytes.
- Regenerated the shared synthetic response after #269's graph changes; its test
  now compares the entire deterministic save response, including all refreshed views.

Validation of the local follow-up:

- Full engine suite: 919 passed, 10 skipped; 59 targeted service/HTTP checks.
- Frontend type check and all 709 tests passed.
- All 124 publishing tests passed; preview freshness, architecture validation,
  published identity/link checks and authored whitespace checks passed.
- Pinned LinkML validation accepted a saved model containing the native host's
  reviewer Party and Review. This validates the candidate schema, not disk storage.
- Nine native unit tests pass. Native formatting and Clippy with warnings denied
  are checked separately. Native checks use a Tauri configuration override with
  no external binary; they do not claim a packaged C7 end-to-end test.

Still required before #289/C7 can be marked complete:

1. Obtain #288's actual implementation, verify the adapter against it, and wire
   `HostReviewAPI` into its server and trusted opened-model registry.
2. Enable `serve --projects` in the native launcher when #288 supplies that flag.
   Passing it before the dependency exists would break ordinary app startup, so
   this follow-up deliberately leaves the launcher in read-only mode.
3. Test real YAML save/reopen, immutable history, stale/concurrent saves and failed
   writes through the production workspace, with full schema validation.
4. Integrate #295, regenerate its additional revision fixture, and ensure version
   history reads the saved assessment/incomplete counts (its current metadata
   parser only reads derived_risk). Exercise actual native pickers and the complete
   review/rating/save/recalculation flow in the packaged app.

This follow-up remains local pending authorization to push. The existing PR stays
in draft; neither storage-double tests nor earlier hosted CI establish completion.


## Runtime integration after #298

The user requested continuing #289 after #288's implementation became available.
Merged current main (including #298) and the exact #301 schema-validation follow-up
(8cb60a4) as a dependency. #301 must merge before this PR: activating project writes
in a standalone engine without its schema check would not meet #288's acceptance
criteria. No change was made to the separate storage implementation.

Produced:

- `make_desktop_server` configures one real `ProjectWorkspace`, its workspace
  routes, and the native `HostReviewAPI` over the same registry. `serve` uses the
  factory. The CLI reads the host identity only with `--projects`; a token alone
  retains workspace operations without granting review permissions.
- The native launcher now enables `--projects` when it has private credentials.
  Missing private identity storage preserves read-only browsing. Existing external
  engines receive no native write grant.
- Aligned optional version descriptions with #288's 500-character limit. Longer
  or blank descriptions fail before writes; rationale/annotation limits stay 4096.
- Eight production-workspace integration cases cover a combined review/rating
  save, all four views at one revision, a review correction, persistent history,
  exact reopening after a server restart, immutable original/earlier versions,
  stale/concurrent saves, failed disk writes, permissions and host CLI identity.
- Added a packaged-engine regression: copy only the executable to a temporary
  directory, with no system Python on PATH or LinkML, verify the native-session
  proof, create a project from a YAML source, save review/rating changes, reject a
  stale save, restart and reopen the exact same saved response.
- Updated HUMAN_REVIEW.md to describe the active runtime rather than manual future
  wiring. Compared #295's published r1 refresh/r2 context fixture with the backend;
  it still matches, as does the complete shared save response.

Validation:

- Full Python 3.13 engine suite: **1457 passed, 14 skipped** without LinkML, after
  installing current main's newly required pyoxigraph dependency. The first run
  stopped at collection because the older validation environment lacked it; this
  was an environment dependency, not a test assertion failure.
- Targeted workspace/review checks: **47 passed**. The eight new real-workspace
  cases also passed with pinned LinkML validation enabled.
- Standalone engine build and all its smoke checks passed; **8 packaged tests
  passed**, including the new authenticated review/restart/reopen case.
- **9 Rust tests**, Rust formatting and Clippy with warnings denied passed using
  the actual built sidecar; the debug macOS app bundle built successfully.
- Type checking and **709 frontend tests** passed; **124 publishing tests**,
  preview freshness, architecture and published identity/link checks passed.

The backend can now be reviewed against real storage. The PR still depends on
#269 and #301; do not merge it ahead of those dependencies. C7's frontend/native
picker rehearsal belongs to the combined #290/#295 integration and is not claimed
by the backend/package tests. In particular, #295's persisted-summary parser
should retain assessment/incomplete counts, not just category values.

No new human verdict or implementation approval is recorded. These updates remain
local until the user authorizes pushing them to the existing draft PR #291.


## Hosted packaging-test correction

The first hosted run on 837a706 passed the Python, frontend, preview, architecture,
TARA and security checks, but its macOS packaged-resource test failed. The new
black-box test imported source-suite helpers, which indirectly imported PyYAML;
the packaging runner deliberately installs only pytest. The failure was in the
test driver, before exercising the executable, not a successful C7 test.

Removed all source-suite/engine imports from that packaging test. Its HTTP client,
fixture byte copy, native-session proof, save, conflict and restart/reopen checks
now use only the Python standard library. The runner still installs only pytest.
A fresh environment confirmed that yaml, linkml and pyoxigraph were unavailable;
all **8 packaged-engine tests passed** there against the engine from the built
macOS app (93.60 seconds). Ruff lint/format and whitespace checks passed. Fresh
hosted CI must validate the corrected head; the failed run is not reported green.


## Integration with main after the import and catalog changes

The user requested updating #291 for integration. Merged main at `ec3a9ca`,
including the import route (#297), CAPEC table (#294), bundled CAPEC (#304),
CWE 4.21 and the current dependency updates. Resolved the shared server and CLI
conflicts by retaining both independent route configurations on one server:
import uses its bounded upload reader and own preflight contract, while reviews
retain native authentication, OS-bound reviewer identity and structured errors.
Workspace routing continues to delegate to both handlers. The build keeps the
CWE and CAPEC smoke checks as well as the project/schema startup smoke check.
Regenerated the browser preview from the merged sources and pinned library.

Added production-workspace regressions that import an actual SBOM/scan, create
and refresh an imported project without a reviewer Party, then save a separate
review and rating on that same server. They also verify that import can be
turned off independently, that review saves still require authentication, and
that the CLI forwards the import switch together with project credentials.

The schema checker remains the unchanged #301 dependency (`8cb60a4`). Its open
review findings are not fixed by this merge. Keep #291 in draft until the
corrected dependency is integrated and reviewed. The frontend/native rehearsal
with #295/#296 and authenticated AI proposal persistence with #303/#305 remain
separate integration work; passing backend tests does not close those tasks.
The first broader test run caught a startup-signature conflict: the older review
branch accepted a fourth positional argument, while main requires switches by
name. Restored main's keyword-only boundary; its existing regression and the
complete targeted suite pass. No human implementation approval or new push
authorization is recorded here.


Validation of this integration update:

- Full Python 3.13 engine suite without LinkML: **1,547 passed, 15 skipped**.
- Combined import/workspace/review HTTP checks: **133 passed**. The ten real-workspace integration cases also pass with pinned LinkML enabled.
- Rebuilt standalone engine: every build smoke check and **9 packaged tests passed**, including authenticated review/rating save, stale-save rejection and restart/reopen without system Python or LinkML.
- **792 frontend tests**, type checking and production build passed.
- **9 Rust tests**, Rust formatting and Clippy with warnings denied passed.
- Debug macOS app bundle built; strict code-signature verification and bundled-notice check passed. Its engine payload matches the rebuilt executable after removing code-signature differences.
- **124 publishing tests**, preview freshness, architecture validation, published identity/link guards, Ruff lint/format and authored whitespace checks passed.

These are local results for the integration update. Fresh hosted CI must run after an authorized push; the previous PR head's CI is not evidence for this commit.


## Corrected schema dependency integrated (2026-11-30)

The user requested checking the completed #301 and continuing #291. #301 merged
at `510e270` after the author's fixes (`3c2d7c6`), independent approval and passing
hosted checks. Merged current main, including those fixes, the CWE reconciliation
and store exports. No conflicts required manual resolution; no schema-checker
implementation or normative schema was changed by this follow-up.

Added real-project HTTP coverage for the previously disputed timestamps: date-only
text, a datetime without an offset and an unquoted YAML datetime are refused before
a model is registered; lowercase RFC 3339 and explicit-offset strings open and
survive an authenticated review/rating save without changing original provenance.
The packaged regression checks the refusal and successful lowercase-timestamp
review/save/reopen without system Python or LinkML. Removed the stale documentation
claim that #301 is still an unmerged prerequisite. Frontend/native integration and
AI proposal persistence remain separate from these schema/backend checks.


### Shared native import transport

Combining the reviewed #295/#296 screens with the updated backend exposed the
need to retain #296's opt-in keep-alive proof protocol. The native uploader must
upload on the same socket whose engine it verified; the older #291 proof closed
it. Reused that protocol in the shared server, while preserving current main's
import route, static-origin response headers and real workspace configuration.
A real-server regression first failed on the closed connection and now proves
HMAC verification followed by the actual SBOM upload on the same socket. The two
non-opt-in cases remain closed. The native launcher enables `--enable-import`
alongside `--projects` only with its private credentials; no AI flag or proposal
persistence implementation is added.

A separate, unpublished checkout combines #291 with #295/#296 for build and
frontend validation. Those frontend changes are not part of this backend branch.
The actual native file-picker/review click-through remains pending: the desktop
could be unlocked, but computer-use access was unavailable. Build and API/package
checks do not claim that manual rehearsal was performed.


Validation of the corrected-schema/native transport follow-up:

- Full Python 3.13 engine suite without LinkML: **1,701 passed, 19 skipped**.
- Real workspace/review integration with pinned LinkML: **18 passed**; the focused
  review and host-proof checks also pass (**22 passed**).
- The schema comparison reports **0 disagreements** on the fixture documents and
  **138,889 edited example models**.
- Rebuilt the standalone engine and passed every smoke check and **9 packaged
  tests**. The enhanced stdlib-only case then passed against the engine inside the
  combined app: HMAC proof and actual SBOM import on the same socket, invalid
  timestamp refusal, valid provenance, authenticated review/rating save, stale-save
  refusal, restart and exact reopening. No Python or LinkML is available to that
  launched executable through PATH.
- Backend-branch frontend typecheck and **792 tests passed**. In the unpublished
  combined checkout, typecheck/build pass; the final full frontend run has **915
  passed and one recurring canvas popover-focus failure**. Both browser files pass
  in isolation (**28 passed**); no unrelated frontend source fix is claimed here.
- Rust format, Clippy with warnings denied and **9 native tests pass**. The combined
  debug app builds and passes strict signature and bundled-notice checks.
- **124 publishing tests**, Ruff lint/format, architecture validation, published
  identity/link checks and authored whitespace checks pass.

Fresh hosted CI is required after an authorized push. The previous `013fade`
checks do not validate these local commits. Keep the PR in draft pending review
and the real native UI rehearsal; no new human implementation approval, sponsor
acceptance or AI proposal persistence is recorded by these tests.


## Hosted Python 3.11 framing-test correction (2026-12-01)

The first hosted run on `cb487a8` passed eleven checks, including macOS build and
packaged-resource tests, but Python 3.11 failed the malformed Transfer-Encoding
case with a client-side BrokenPipeError. urllib sent the chunked request in
several writes while the server deliberately rejected its framing and closed the
connection. The client could therefore fail while writing, before reading the
422 response the regression intended to assert.

Changed only that test driver: send the complete malformed HTTP/1.1 request in
one socket write and read its explicit response. The test still requires 422,
validation_error, the framing error message and an unchanged model revision. Added
Transfer-Encoding/Content-Length ambiguity and duplicate Content-Length cases.
No production request validation, limits or rejection policy was relaxed.

On Python 3.11, all **43 focused HTTP/project/host tests pass**. A 300-request
stress check of the three malformed-framing cases also passes with 422 and no
saved revision. The review HTTP suite passes on Python 3.13; Ruff lint/format and
whitespace checks pass. Fresh hosted CI must validate the correction; the failed
run is not described as green.


## Review corrections (2026-12-01)

The user authorized addressing the four findings in the review of `fee5bfe`.

- Keep a revision-tagged `review_targets` inventory independent of effective
  graph/path/risk outputs. Canonical Assertion-only relationships remain exact
  selectable review targets after a negative human verdict, without restoring
  their contribution to effective risk. Correction uses the original route and
  Assertion IDs; unrelated shared-path threats remain isolated. The #295 interface
  needs to consume this additive inventory instead of only effective risk routes.
  This backend update does not alter the separate frontend branch.
- Native project path grants now prove the engine and submit the privileged
  request on one TCP connection. Require a fresh valid MAC, bounded unambiguous
  framing and explicit keep-alive before disclosing credentials or a path. Never
  reconnect after proof or retry a privileged payload. Project proof keep-alive
  works independently of the import flag; browser Origin/host checks remain.
- Review history compares each Review ID with the preceding revision. Repeated
  accepted/rejected/accepted transitions are preserved even when content repeats;
  unchanged review records on rating-only saves are not duplicated.
- Imported YAML uses a private temporary source outside the selected project
  folder. Its exact bytes are handed to the workspace, and only the owned staging
  file/directory are cleaned on return. Remove the second Save dialog that could
  populate the otherwise empty new project folder.

Regression tests reproduce the two review-service failures before the fixes.
Additional checks cover correction through a production YAML save/restart/reopen,
shared-route isolation, verified native transport, invalid proof/framing without
credential disclosure, refusal to reconnect after proof, private staging and
cleanup. The native reviewer independently reported a successful combined-app
rehearsal; these changes do not claim a new automated native picker click-through.
No AI proposal persistence, sponsor-only canonical acceptance or risk formula
change is included. New changes remain local until a separately authorized push.

Validation of the review corrections:

- Full Python 3.13 engine suite: **1,709 passed, 19 skipped**.
- Focused Python 3.11 service/HTTP/workspace checks: **85 passed**.
- Production workspace integration with pinned LinkML: **19 passed**. The first
  concurrent run timed out on two source-file opens while the full suite and
  standalone build ran; the complete subsequent run passes without changing
  timeouts or validation rules.
- Rebuilt standalone engine, all smoke checks and **9 packaged tests passed**.
  Host path-grant calls in the packaged regression now prove the engine and send
  their credentials/payload on that exact verified socket.
- **13 native tests**, formatting and Clippy with warnings denied passed.
- The debug macOS app builds; strict signature and bundled-notice checks pass.
  This is a backend-branch build, not a new combined frontend/native UI rehearsal.
- Ruff lint/format, architecture validation (**30 documents, 0 errors**) and
  authored whitespace checks pass. No frontend source or published preview input
  changed. Hosted CI must run on the new head after authorization to push.


## Feasibility owner isolation after re-review (2026-12-02)

The user requested fixing and pushing the new feasibility-scope finding. The
broader review graph could bind a rejected Assertion-only path to a route with
identical steps and incorrectly treat it as a writable feasibility owner, even
though it was effective only for another threat. Added regressions that fail on
the previous head, then separated those responsibilities:

- Exact Assertion correction targets still come from the authored inventory.
- Displayed feasibility, `rating_paths`, context AttackPaths and write permissions
  come only from the selected threat's effective route.
- A fully inactive review target retains its exact correction context but has
  no feasibility owners/value and cannot accept feasibility updates.
- An out-of-scope rating in a combined review/rating save fails before any write.
  Legitimate updates to threat A preserve threat B's persisted rating and risk.

The service regression covers two threats with identical steps, a rejected link,
standalone/combined rating requests, unchanged revisions on rejection, valid own
ratings and subsequent correction. A real YAML/HTTP test checks atomic rejection,
legitimate saving and exact reopening with the other threat's rating unchanged.
No new schema, risk formula or proposal acceptance policy is introduced.

Merged current main at `aff8d9a` (#303) to resolve the server/CLI conflicts.
Preserved the OS-bound review workspace factory, import proof protocols and every
new opt-in AI route/CLI switch. AI configuration is validated before binding;
AI routes wrap the same configured workspace/review/import handler. The native
launcher still does not automatically enable AI, and authenticated proposal
persistence remains separate. Real-server regressions exercise optional AI on/off,
import, project opening and a review/rating save through the merged `serve` entry.

Validation before pushing this integration:

- Focused review, workspace, host, HTTP and AI suites: **288 passed**. The latest
  review-service file also passes all **40 tests** after strengthening its displayed
  feasibility assertions with deliberately different ratings.
- Production workspace integration with pinned LinkML: **22 passed**, including
  the new rating-isolation/reopen and combined server regressions.
- Rebuilt standalone engine, all smoke checks and **9 packaged tests passed**.
- **13 native tests**, Rust formatting, Ruff lint/format, authored whitespace and
  architecture validation (**30 documents, 0 errors**) pass.
- A full engine run is continuing on the merged tree; fresh hosted checks must
  validate the pushed head. These local checks do not record teammate approval.
