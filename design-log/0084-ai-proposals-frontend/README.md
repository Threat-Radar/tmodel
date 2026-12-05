---
schema: "archdoc/v1"
id: DL-0084
title: "AI proposal generation in the desktop project workspace"
type: process
status: draft
version: "0.2.1"
date: "2026-11-28"
updated: "2026-12-04"
record: DL-0084
human_owner: kriishnaa-18
defers_to: ARCH-0001
bears_on: [R-014, R-018, R-019, R-021, DL-0075, DL-0077, DL-0078, DL-0080, DL-0081, DL-0082]
---

# DL-0084 — AI proposals in the project workspace

## Question asked

Issue #302 needs the desktop workflow from an imported product or existing project
to local, human-reviewable attack-path proposals. This change adds the frontend for
generation, preview and an engine-confirmed saved version. The production integration
connects those controls to the bundled sidecar and adds the first human assessment
to the existing workbench.

## Integration status

PR #305 incorporates #296 at `f9c1d6b`, including #295 at `6544c4c`
and #291 at `898f9c8`. The stack includes #303 through its merge into main
at `aff8d9a`. Import, native project grants and authenticated human review run
together. The library checkout matches the stack's
`f0411710a7d571a285808d51124f4082fbdeb753` pin. The built sidecar contains
CWE 4.21 and CAPEC 3.9.

The final fetch found #291 merged into main at `c9fd3bf` and #295 advanced to
`36ea669`. The review, AI and workspace contracts used here match those tips.
#305 takes its dependencies through #296, whose tip is still `f9c1d6b`.

The packaged macOS build imported the Alpine SBOM and Grype scan for
`linux/arm64/v8`, created Version 1 and reopened it from disk. Suggest Attack
Paths reported that generation from the saved version requires engine support.
A separate synthetic review project retained a rejection and impact edit during
navigation. Saving created Version 2 and changed calculated safety risk from
3 to 2. Reopening restored Version 2, and Version 1 remained read-only with its
original risk. The judgments were test inputs for the synthetic project.
Frontend tests cover cancellation, timeouts, stale versions, operation-ID
recovery, graph fitting and light/dark browser layouts. All 972 passed in the
single-worker run. Parallel reruns intermittently failed the Library popover
focus assertion, whose test and inputs match #296. The native AI workflow still
requires the engine work below. The packaged engine reported
`ollama_not_running` for the configured Qwen model on the test Mac.

## Placement and behavior

The **Suggest Attack Paths** action sits in the existing Attack Paths toolbar.
The inline panel identifies the project and version, checks local AI readiness, and shows
the contract’s setup instructions with a copy action for the model pull command.
Generation reports an indeterminate wait with a five-minute deadline. **Stop waiting**
cancels the client request and discards its eventual response. The engine may finish
the request independently and return busy on an immediate retry.
The engine reports an exhausted context as HTTP 422 with code `generation_failed`
and reason `context_full`. The panel explains the context limit and asks users
to increase the context length in their local model settings or import a smaller
threat model before trying again. **Retry After Adjusting Settings** lets users
retry the same project revision. The guidance stays with that revision through
availability checks until the next generation attempt. Ordinary generation
failures, including those with missing or unrecognized reasons, retain the
existing guidance and allow another attempt.
The panel uses app-authored messages and keeps engine diagnostics out of alerts.

The primary toolbar action uses the existing button tokens and a small sparkle icon.
The compact preview groups counts with its AI-proposed label and keeps the heading
and dismissal in view while the Attack Paths workspace scrolls through the draft.
The save action is in the footer immediately after Model Details. Numbered path disclosures group threats, damage scenarios, ordered steps, and
CWE and CAPEC tags. Amber warnings stay visible. The model name stays in the preview,
and Model Details expands to show the full digest, prompt version, time, and attempts. It
renders text through the app’s escaping template and leaves the candidate YAML
opaque. **AI-proposed** stays visible. After a verified save, the shared project
controller refreshes the version list and loads the confirmed revision’s report,
path results, graph, risk and review inventory. It matches the generated threat
ID, authored path ID and ordered steps to an effective inventory entry, then
selects that entry's route ID in Review & Edit. The project status row confirms
the save and reports when the generated review targets are unavailable.
The review selector reaches the other routes. The save handoff focuses the path
selector and resets the path workspace scroll after Review & Edit is visible.
The diagram is fitted using the review layout’s canvas dimensions on that frame.
The authenticated proposal save and the human review save are separate operations.

## State and security

- Generation starts on the current editable project version. Read-only files and
  historical versions explain the restriction. Bundled examples have no action.
  Unsaved human-review input stays with its existing workbench. The action asks users
  to save or discard those changes before generating a proposal draft.
- The generation transport receives only the opaque project ID and exact revision.
  Aborts, timeouts and a project or revision change invalidate the active reply.
  Drafts stay in memory, keyed by both IDs, and closing the panel preserves a draft
  for that source. A historical draft can be inspected and its uncertain save reconciled.
- The persistence boundary carries the expected source revision, opaque candidate
  text and a unique operation ID. A conflict preserves the draft and offers to load
  the current version. A lost, malformed or mismatched confirmation preserves the
  draft and allows outcome lookup for the same operation. A confirmed save with a
  failed refresh retries loading the saved revision without submitting another save.
- #296 proves engine ownership and sends the import on the same verified native
  connection. Its upload capability is scoped to import. #298’s exact revision read
  returns a JSON projection of the document. The native operation for generation
  needs canonical model text or an engine-owned lookup for that revision. Neither a
  loopback URL nor a report projection provides that operation.
- The native host keeps the shared project credential in memory. The webview receives
  a session-availability flag and parsed responses. Workspace and review commands use
  a fixed native operation list. The development replay remains separately opt-in.

## Native transport

- `project_host.rs` factors the existing HMAC challenge and one-use socket out of
  the import operation. The proof must be valid and the same socket must stay
  open. The import probe sends only its fixed headers and fresh challenge.
  The reader bounds headers, requires a single Content-Length, and checks
  the declared body length against the response budget remaining after the
  headers before parsing JSON. The proof has a two-second absolute read
  deadline and a 4 KiB combined budget. The upload keeps its existing
  response length behavior.
- `ai-native.ts` adapts four host bindings to the existing readiness, generation,
  save, and outcome-lookup interfaces. It opens a resource for the specific
  operation before passing the project revision or candidate to the host. It
  preserves the source and operation identifiers used by conflict and recovery
  handling. An explicit refusal while opening the save resource leaves the
  draft eligible to retry. An ambiguous failure after the save is sent still
  requires outcome lookup. The production bindings use the project routes from DL-0086.
- `native-connection.ts` shares resource cleanup with import. Abort closes an
  active socket, releases a resource if its proof finishes after cancellation,
  and discards a late response. The existing five-minute generation timer
  covers opening the resource and waiting for its response. Socket cancellation
  ends the desktop wait while the engine can finish independently.
- Regressions cover external-engine refusal, single use on the proved socket,
  bounded and incomplete responses, socket shutdown, and the UI deadline.
  The earlier native macOS WKWebView rehearsal used the development replay
  for SBOM and scan selection, project creation, proposal preview, and mock save. Version 2
  opened in Review & Edit with `attack-paths/v2` provenance and keyboard focus on
  the selected path. The replay uses in-memory versions.

## Contract and development replay

- The source is [#303 at 14de86c](https://github.com/Threat-Radar/tmodel/tree/14de86ca72f74b3eb9be6fdbdaf597ba5be9ff91).
  The fixture `apps/desktop/src/fixtures/ai-proposals-contract.json` is a byte-for-byte
  copy of `engine/examples/ai-proposals/contract.json` at that head. The status
  parser also covers Ollama stopped, which the implementation returns with
  `ollama.running: false` and `model.installed: false`, plus invalid engine settings.
  Timeout and internal errors are tested against the documented error envelope.
- **Rechecked against #303 at
  [ad1699a](https://github.com/Threat-Radar/tmodel/tree/ad1699a)** (2026-11-29, Claude Code, at
  @Clovier's request; integration step 1 below): the fixture is now a byte-for-byte copy of the
  contract at that head. It adds one status, `model_unverified` (Ollama running and the model
  installed and local, but its list gives no SHA-256 digest), which the parser read as an
  unreadable answer; it now accepts it with its setup steps, the panel names it, and a test
  reads every status answer the contract holds, so a reason the engine adds cannot slip past.
  The draft answer's only change is `generated_by.prompt` (`attack-paths/v2`), which the
  parser already took; its errors and their codes are unchanged. The review replay below is
  regenerated from the new fixture (only the prompt version changes).
- The fixture from `ad1699a` also matched [#303 at `2c64bbb`](https://github.com/Threat-Radar/tmodel/tree/2c64bbb)
  byte for byte. The backend's route test reproduced it at that head.
- [#303 at `173459a`](https://github.com/Threat-Radar/tmodel/tree/173459adb34fe9bee9e84b317afec94113e5c311)
  adds `error_context_full`. The fixture is a byte-for-byte copy at that head.
  The successful generation example still yields the same review and risk replay.
- The merged #303 route test reproduced the current engine fixture byte for byte.
  The desktop generator copies that fixture and runs its source and proposed YAML
  through #291's `ReviewService`. The replay records both revisions' tagged
  `review_targets` and obtains the saved contexts from the exact threat and route
  IDs in that inventory. Run the generator with the engine's Python from the
  repository root. Omit `--check` to write both fixtures.

  ```sh
  engine/.venv/bin/python apps/desktop/scripts/render-ai-proposal-revisions.py --check
  ```

- A Vite development server requires both `?projectSource=mock&aiSource=mock`.
  **Open Project** seeds the synthetic AI example. Under the same opt-in, the import
  mock returns that same example so the existing create-project flow can be
  exercised. The chosen file does not determine the mock result. Only the initial
  synthetic model text matches the recorded generation response.
- **Save Mock Version** appends a version in the same in-memory mock workspace, so
  the refreshed views and Review & Edit use the real identifiers and provenance in
  the example. The mock makes the replayed AI review context read-only. Existing
  standalone review mocks retain their existing behaviors. Mock versions disappear
  when the app reloads.

## Production integration

1. **Project generation** uses the reviewed [#309 engine](https://github.com/Threat-Radar/tmodel/pull/309).
   It reads the current source in the workspace and echoes the requested model and
   revision. A mismatched response is an invalid draft.
2. **Project persistence** sends the decoded draft text unchanged. A save gets one
   operation ID and a private native journal record before dispatch. Lookup resolves
   uncertain outcomes using that ID. The journal holds the project folder and its
   identity, source revision and operation ID. A restart reopens the original project
   and checks the pending save. A confirmed successor is opened before clearing its
   record. A definitive non-commit releases the record and a fresh process requires
   generation again. Interrupted or unavailable lookup leaves the record recoverable.
3. **Native host and launcher** enable AI on the owned sidecar and prove each status,
   generate, save and lookup socket using `X-Tmodel-Ai: 1`. The host sends one authenticated
   operation per proved socket, with bounded HTTP framing and absolute deadlines.
   Cancellation shuts down the native socket. The engine can still finish a dispatched
   operation, so the save journal stays available for lookup.
4. **First human RiskScore** uses the reviewed [#311 engine](https://github.com/Threat-Radar/tmodel/pull/311).
   Review & Edit exposes damage and stakeholder choices inside Scenario impact. A
   route-less threat uses explicit null selection. Creation and any explicitly entered
   allowed route ratings or reviews save atomically. The saved context resolves the
   created score ID for later edits. Drafts retain their source revision. Recovery
   from an ambiguous combined save requires a matching Review authored by the
   current principal in the immediate successor, and a match for all changes
   in a first-assessment save. Ratings alone cannot identify the writer.
5. **Frontend composition and rehearsal** connect the native operations to the existing
   toolbar, save recovery and Review & Edit handoff. The recorded-response rehearsal
   exercises the real bundled engine, project persistence and human inputs while a
   local fixture supplies the Ollama responses. A live rehearsal requires a running
   Ollama installation and the configured local model.

The local integration base uses #305 at `18d57f5`, main at `91a1ec6`, and the
reviewed heads of [#293](https://github.com/Threat-Radar/tmodel/pull/293) at `d7464e3`,
[#309](https://github.com/Threat-Radar/tmodel/pull/309) at `720a788`, and
[#311](https://github.com/Threat-Radar/tmodel/pull/311) at `2a2d828`. The library
pin remains `f0411710a7d571a285808d51124f4082fbdeb753`.

## December 4 verification

The isolated dependency stack and the local #305 branch after merging main
at `5baa901` have identical implementation trees. Current main contains
#293, #309 and #311. The temporary dependency merges stay on the integration
branch.

The packaged macOS rehearsal used the real Alpine SBOM and vulnerability
scan. The bundled engine imported 17 components and 15 vulnerabilities.
Recorded Ollama responses produced a proposal that saved to Version 2 and
opened in Review & Edit. Synthetic Safety impact, route feasibility, a
decision, rationale and annotation saved together as Version 3. The
calculated Safety risk was 2. The other three impact categories stayed
unrated. Reopening Version 3 retained the review history, annotation, ratings
and proposal provenance. A separate route-less YAML project saved a partial
impact assessment and retained unresolved calculated risk.

For committed restart recovery, the test restored the pending record for
the already committed Version 2 operation. The packaged app reopened
Version 2 and its review target while Version 3 remained current. For
non-commit settlement, a real project lock caused a second save to return
unknown. The pending record survived quitting the app. After relaunch,
lookup settled it in project metadata and the native host cleared the
record. The original three versions remained.

The recorded responses came from a local fixture. Live Ollama inference
was unavailable on this Mac because the runtime and local model were absent.
The production frontend parsers also passed the captured engine responses
for Alpine generation, committed and non-committed lookups, first assessment
and the subsequent human review. The intermittent Chrome popover-focus
failure reproduced on unchanged main.

## Final independent review follow-up

Conflict recovery reloads all current project views even when a restored
copy uses the same revision label. After that reload, the app drops only
the conflicted draft and allows new generation. A save receipt must name
the exact canonical successor. A malformed receipt leaves the original
operation pending for lookup.

When history cannot attribute a first-assessment save, the recovery panel
opens the candidate successor for inspection and retains the draft. The
user can explicitly discard the draft. Ratings and reviews in the saved
version remain available for inspection. Workspace reads now use
cancellable native sockets, and review save keeps its existing outcome
handling. The development replay was regenerated against the merged
engine contract. The shipped engine uses an 8,192-token context, so the
UI asks the user to import a smaller model when input exceeds the limit.

The rebuilt optimized bundle passed the installed-engine checks. With
Ollama and Qwen already installed, a live smoke test through the bundled
engine generated one proposal for the synthetic fixture, saved the exact
draft as Version 2 and returned the same receipt on lookup. The app
launch was also checked. The live generation smoke did not use the
desktop picker workflow.

## Alternatives and limits

A separate AI page would duplicate the project context and human workflow.
The native WKWebView accessibility tree exposed the inline panel’s controls
and focused heading, which were missing when the proposal workflow used a modal.
Rebuilding YAML from a graph or report would lose data. Direct loopback calls or
file writes from the webview would bypass the verified engine boundary. The feature
uses a revision-scoped panel and an explicit development replay. Draft previews
last for the app session. Pending save identifiers survive restart. #303 resolves the
CAPEC label when reusing a record. The preview displays the reference the engine
supplies, and its provenance validation rejects a missing or malformed digest.
