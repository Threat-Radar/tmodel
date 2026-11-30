---
schema: "archdoc/v1"
id: DL-0084
title: "AI proposal generation in the desktop project workspace"
type: process
status: draft
version: "0.1.3"
date: "2026-11-28"
updated: "2026-11-29"
record: DL-0084
human_owner: kriishnaa-18
defers_to: ARCH-0001
bears_on: [R-014, R-018, R-019, R-021, DL-0075, DL-0077, DL-0078, DL-0080, DL-0081, DL-0082]
---

# DL-0084 — AI proposals in the project workspace

## Question asked

Issue #302 needs the desktop workflow from an imported product or existing project
to local, human-reviewable attack-path proposals. This change adds the frontend for
generation, preview and an engine-confirmed saved version. It leaves engine and
launcher changes with their owners. The design remains open for review.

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
controller refreshes the version list, loads the confirmed revision’s report, path
results, graph, risk and review context, and opens the first matching generated
path by ID in Review & Edit. The save confirmation appears in the project status row.
The existing selector reaches the other paths. The save handoff focuses the path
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
- The production composition leaves the AI adapters unregistered. The current
  launcher and session flow apply, and only the explicit desktop development
  replay supplies AI operations.

## Native transport preparation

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
  requires outcome lookup. The host bindings await the backend contract.
- `native-connection.ts` shares resource cleanup with import. Abort closes an
  active socket, releases a resource if its proof finishes after cancellation,
  and discards a late response. The existing five-minute generation timer
  covers opening the resource and waiting for its response. Socket cancellation
  ends the desktop wait while the engine can finish independently.
- Regressions cover external-engine refusal, single use on the proved socket,
  bounded and incomplete responses, socket shutdown, and the UI deadline.
  Native macOS WKWebView rehearsal used the current replay for SBOM and scan
  selection, project creation, proposal preview, and mock save. Version 2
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
- Review and risk data in `ai-proposals-revisions.json` comes from the same
  fixture’s request and response YAML through #296 base
  `a56154732978efcfbecde0422f47218963a46138` and its existing `ReviewService`.
  The projection shares the graph and risk payloads between views. Regenerate or
  check with the engine’s Python from the repository root.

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

## Integration after the backend stack lands

1. **AI engine owner (@Clovier)** publishes an authenticated generation contract
   for the exact current editable project revision, or provides authenticated
   canonical YAML for that revision and an owned-engine operation for generation.
   #303 addressed the redirect, model digest, and deadline review findings by
   `2c64bbb`. Recheck the merged contract and confirm response bounds and
   cancellation behavior for the desktop operations.
2. **AI engine and review owners (@Clovier and @paria03)** agree on the authenticated
   engine operation for proposal persistence. It must authorize the app-owned
   session and project, compare the expected revision under the workspace lock,
   validate the candidate with packaged schema and graph checks, preserve the
   original and all prior revisions and provenance, and append atomically. It must
   bind results to the project, source revision and operation ID and confirm
   the new revision. Outcome lookup must distinguish that exact commit, definite
   non-commit, and unresolved status even if a later version exists. Proposal
   provenance should be bound to the issued draft, such as through a server-owned
   draft or a digest-bound issuance record. Do not use a human review endpoint
   for arbitrary model replacement.
3. **Desktop host and launcher integration** wires the approved adapters to
   verified native operations. Preserve #296's same-socket import handshake as
   the shared server lands. Give each AI command its own native operation scope
   and keep the ownership proof on the connection that carries the request.
   Enable `--enable-import`, `--projects`, and `--enable-ai` after the integrated
   paths pass the packaged app rehearsal.
4. **Review and risk owner (@paria03)** confirms effective human acceptance,
   rejection, and creation of the first scoped impact rating with #291 and the
   #269 risk service. **Packaged schema owner (@Maimcghee)** resolves #301's
   validation review findings so #291 can ship validated project writes. The
   release uses #304’s bundled CAPEC catalog with the pinned CWE release.
5. **Frontend owner (@kriishnaa-18)** wires the approved adapters into the existing
   desktop backend composition and repeats the end-to-end rehearsal in a downloaded
   macOS build. Check setup, import to generation, local-only inference, regeneration,
   concurrent saves and restart recovery, then exercise human verdicts and ratings.
   The assignment and Issue #302 remain open through that integration.

## Alternatives and limits

A separate AI page would duplicate the project context and human workflow.
The native WKWebView accessibility tree exposed the inline panel’s controls
and focused heading, which were missing when the proposal workflow used a modal.
Rebuilding YAML from a graph or report would lose data. Direct loopback calls or
file writes from the webview would bypass the verified engine boundary. The feature
uses a revision-scoped panel and explicit development replay while production
operations are unavailable. Drafts last for the app session. #303 resolves the
CAPEC label when reusing a record. The preview displays the reference the engine
supplies, and its provenance validation rejects a missing or malformed digest.
