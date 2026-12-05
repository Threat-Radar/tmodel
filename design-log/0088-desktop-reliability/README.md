# DL-0088 — Desktop AI and Review & Edit reliability (#313)

## Question

How should the desktop app preserve recoverability, edit intent and readable errors
across the six follow-ups from the approving review of #305?

## Produced

| Finding | Before | After | Regression |
| --- | --- | --- | --- |
| AI configuration | An invalid environment value raised before the server bound. | The core routes start. AI availability reports configuration guidance without the rejected value. | Engine startup tests send real HTTP requests after malformed, remote, credentialed and cloud settings are refused. Existing readiness tests cover missing and stopped Ollama. |
| Historical assessment drafts | The form rendered editable fields while the handler rejected changes to an older first-assessment draft. | Stale creation fields are read-only. Explicit carry is available where creation is still permitted. Where a score exists, the user can resolve the stale draft and edit the persisted ID. | Frontend first-score and stale-creation cases check history navigation, discarded and retained edits, and exact-ID updates. |
| Pending AI save | A missing or replaced folder left every lookup unknown without a recovery control. | The journal identifies an unavailable or replaced folder and allows confirmed dismissal. Temporary failures keep the check available. Any open replacement is refreshed before dismissal. | Rust tests exercise missing and changed identity and durable journal removal. Frontend tests cover temporary failures, confirmation, cancellation and failed or successful refresh. |
| AI generation | A review edit called the Stop handler even though the source revision remained current. | The same-revision run survives editing and view changes. Proposal saving waits for review resolution. Source changes cancel the run and identify revision invalidation. | Frontend tests hold an in-flight result, enter review edits and block save until reopening or resolving review. Existing Stop and late-result checks remain. |
| Native requests | Project and review calls used one limit and surfaced most failures as connection errors. | Typed local failures distinguish timeout, ownership, connection, response bounds, malformed data and cancellation. Post-dispatch review failures keep the write outcome uncertain. | Rust exercises bounded large bodies, stalled headers, disconnected writes and concurrent cancellable sockets. Frontend tests verify mapped messages and review recovery. |
| Risk order | Version metadata inherited the object order from JSON serialization. | Both presentations use Safety, Financial, Operational and Privacy consistently. | Frontend tests compare shuffled live values and partial version summaries, including unresolved values. |

## Alternatives and limits

The review cap is 64 MiB and the deadline is 60 seconds, allowing more room for the
projections of a source model limited to 16 MiB. A bounded response can still exceed
the budget because the response repeats graph, risk and review information. Pagination
and a new review API were outside this change. Workspace metadata and AI generation
and save retain their operation-specific budgets.

A pending record is not a save receipt. Tracking cannot establish the outcome for a
deleted or replaced folder, and dismissal does not change project files. The native
host verifies the operation and rechecks folder identity before allowing dismissal.
The desktop clears candidate text when dismissing and checks the current
source again before the next generation and save. Risk ordering uses a frontend constant, avoiding a serializer
or dependency change.

## Human decisions

The user asked for all six follow-ups from #305, with the library pin preserved,
temporary project data for app testing, and local signed-off commits. The user
directed UI verification to use the native macOS app. Implementation choices in this
entry are the agent's. No human has approved or rejected the implementation or
accepted any AI-generated proposal. Any ratings used during verification are
synthetic test inputs.

## Validation

### Baseline and regression results

The branch started at `c63a30fa2a6e79d4b2fba399cf022b55c2029342`, also the local
`origin/main`. The library stays pinned to `f0411710a7d571a285808d51124f4082fbdeb753`.
Before changes, the original CLI exited with code 1 when started with a prohibited
Ollama endpoint. An isolated export of the starting revision reproduced the
same-revision generation abort and “Stopped waiting” message. Seven additional
baseline assertions reproduced unsorted history, enabled stale fields, and native
failures flattened to one error. For pending recovery the original source shows
the identity failure and missing dismissal path. New Rust tests and the native
recovery rehearsal exercised that path with temporary files.

### Repository checks

| Check | Command | Result |
| --- | --- | --- |
| Frontend | `npm --prefix apps/desktop test -- --exclude src/canvas-layout.test.ts --exclude src/path-view.browser.test.ts --exclude src/risk-contrast.test.ts --testNamePattern '^(?!.*shows proposed status and counts as text)'` | 987 passed, 30 Chrome-dependent tests omitted after the user requested native testing. An earlier automated run showed the canvas popover-focus failure. The full follow-up run below includes it. |
| Frontend typecheck and production build | `npm --prefix apps/desktop run typecheck`, `npm --prefix apps/desktop run build` | Passed. Vite reported its chunk-size warning. |
| Engine | `cd engine && .venv/bin/python -m pytest -q` | 2,343 passed, 25 skipped. |
| Engine lint, format and CLI | `cd engine && .venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/tmodel health --in-process` | Passed. |
| Rust | `cargo test --offline --manifest-path apps/desktop/src-tauri/Cargo.toml` | 26 passed. The sandboxed invocation denied loopback sockets. The permitted rerun passed. |
| Rust format and lint | `cargo fmt --manifest-path apps/desktop/src-tauri/Cargo.toml --check`, `cargo clippy --offline --all-targets --manifest-path apps/desktop/src-tauri/Cargo.toml -- -D warnings` | Passed. |
| AI replay and startup | `cd engine && .venv/bin/python -m pytest -q tests/test_ai_paths.py -k 'contract_examples or invalid_ai_configuration'` and `npm --prefix apps/desktop test -- src/ai-proposals.test.ts -t 'replays the exact imported source'` | 5 engine checks and 1 frontend replay passed. |
| Browser assets | `python docs/publishing/render_app.py --check` | Fresh, 10 models and 686 library records. |
| Publishing guards | `python -m pytest -q docs/publishing/test_render_app.py docs/publishing/test_render_requirements_catalog.py docs/publishing/test_public_data_guard.py docs/publishing/test_check_links.py docs/publishing/test_check_identities.py` | 40 passed. `check_identities.py` checked 779 files and `check_links.py` checked 710 pages. |
| Architecture and library | `bin/validate-archdoc`, `git submodule status`, `cd library && bin/validate` | 30 architecture documents, 0 errors. Library has 686 records, 0 errors, 99 existing warnings. |
| Whitespace | `git diff c63a30f --check` | Passed. |

### Optimized macOS app and live Ollama

Built the bundled engine with `bin/build-engine` and the optimized app with
`CI=true CARGO_NET_OFFLINE=true npm --prefix apps/desktop run tauri -- build --bundles app`.
`codesign --verify --deep --strict` and `cmp` for the bundled notices passed.
With `TMODEL_PACKAGED_ENGINE` set to the bundle's executable, the packaging suite
`engine/.venv/bin/python -m pytest -q engine/tests/test_packaging.py` passed all
11 tests. The local app is ad-hoc signed. A separately identified QA bundle kept
the test journal and reviewer identity in a dedicated application data directory.

- With a prohibited endpoint the QA app launched its engine and the local status
  route returned sanitized guidance. With a cloud model name the packaged app
  reopened the temporary project through the native folder picker, loaded the
  report, Graph and Review & Edit, and displayed the local-model requirement in
  the AI panel. The rejected name was absent from the panel.
- The temporary project used the supplied Alpine 3.24.2 CycloneDX and Grype
  fixtures and `linux/arm64/v8`. File-picker automation stopped responding after
  file selection in the app's Import screen. The engine CLI prepared the project
  input for that rehearsal. The follow-up below completed the two-file import
  through the native UI. Bundled library retrieval passed in the packaging suite.
- Local `qwen3.5:9b` generated three unreviewed proposals from the Alpine Version 1
  through the native AI panel and saved them as Version 2. A second native run
  kept generating while a synthetic review field was changed. Explicit Stop then
  showed “Stopped waiting” and retained that draft. The frontend regression
  separately verifies save gating after a proposal arrives during unsaved edits.
- Native Review & Edit saved the first synthetic RiskScore in Version 3 and edited
  the same persisted score in Version 4. Only Safety and Privacy were rated.
  Version 2 was read-only. After restart Version 4 still showed the recorded
  ratings and unresolved results. Both the risk table and version history
  displayed Safety, Financial, Operational, Privacy in that order.
- Startup recovery resolved a synthetic uncommitted operation. It also found the
  original Version 2 commit using a re-created tracking record with the actual
  operation ID, while the project remained at Version 4. A synthetic missing
  folder showed the reason and confirmation. Cancel preserved the record,
  confirmation cleared it, and the record stayed cleared after restart. Changed
  identity is also covered by the Rust journal test.
- Temporarily pausing the QA sidecar produced the native timeout message while
  leaving the previously shown revision available. Retry loaded the requested
  revision after the sidecar resumed. Rust and frontend tests cover the other
  native failures and ambiguous dispatched writes.


### Follow-up verification — 2026-12-05

- **Native Alpine import.** In the same optimized, signature-verified QA bundle,
  select each file row in the macOS picker and click **Open** directly. Both
  selections returned to the import form. The earlier automated selection using
  Return or a double-click lost the app window in the accessibility session.
  The successful button interaction on the same build points to the picker
  automation as the source of that failure. The importer, picker and application
  code received no follow-up changes.
- With the checked-in Alpine 3.24.2 CycloneDX and Grype fixtures and
  `linux/arm64/v8`, the native preview reported **17 components, 15
  vulnerabilities, 9 weaknesses and 45 assertions**. **Create project** opened the
  new temporary project at Version 1, and its Model Report and Graph workspace
  loaded. The fixture copies matched the checked-in SHA-256 digests. The new
  `project.json` had exactly one version, `v001`. Its source digest matched
  `original.yaml`, and the original and `versions/v001.yaml` were byte-for-byte
  identical. Parsing v001 independently confirmed the preview counts and platform.
- **Full frontend.** Using Google Chrome 158.0.8127.108 with the repository's
  headless flags, the complete run passed **1,017 tests across 66 files, zero
  failures and zero skips**. The focused confirmation passed **all 30** previously
  omitted browser tests, including both contrast themes. The earlier popover
  outside-focus assertion also failed on the merged #305 baseline at a different
  viewport width. It passed both follow-up runs, consistent with existing
  intermittent behavior. Test source and assertions stayed intact.
- **Merge and pin.** GitHub and local `origin/main` both resolved to
  `c63a30fa2a6e79d4b2fba399cf022b55c2029342`. It is an ancestor of the branch,
  and `git merge-tree --write-tree origin/main HEAD` produced HEAD's tree.
  The seven original signed-off commits and the recorded library pin were verified.

The frontend commands used for the follow-up were:

```sh
export CHROME_PATH='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
npm --prefix apps/desktop test -- --maxWorkers=1
npm --prefix apps/desktop test -- --maxWorkers=1 \
  src/canvas-layout.test.ts src/path-view.browser.test.ts \
  src/risk-contrast.test.ts src/ai-proposals.test.ts \
  -t 'application layout in a real browser|fits refreshed desktop paths after the review panel reveals them|risk button contrast in a real browser|shows proposed status and counts as text'
```
