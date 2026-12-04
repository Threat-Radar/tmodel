---
schema: "archdoc/v1"
id: DL-0086
title: "The desktop host's AI operations on a project: a draft for the exact current version, its save as the next version, and a lookup of a lost save (#302)"
type: process
status: draft
version: "0.2.0"
date: "2026-12-02"
updated: "2026-12-03"
record: DL-0086
human_owner: Clovier
bears_on: [DEC-001a, DL-0075, DL-0082, DL-0084]
defers_to: ARCH-0001
---

# DL-0086: The desktop host's AI operations on a project (#302)

DL-0084 is #305's and DL-0085 is #279's, so this entry is DL-0086.

## Question asked

#305's DL-0084 builds the app's AI panel: it drafts attack paths for the project version
on screen, shows them, and saves them as the project's next version through the desktop
host. Its "Remaining integration" asks the engine for two operations, which kriishnaa-18
asked for first:

1. **An authenticated draft for the exact current editable project version.** #303's
   `POST /ai/attack-paths` takes a model's text from the caller and knows no project or
   version, and #298's `GET /workspace/model` gives a parsed document, not the version's
   text. DL-0084 also asks for response bounds and cancellation semantics for the host.
2. **An authenticated, revision-checked save of the draft, and a lookup of its outcome.**
   The save must authorize the session and the project, compare the expected version
   under the workspace lock, check the draft with the packaged schema and graph checks,
   keep the original, every earlier version and the provenance, and append atomically. It
   must bind its answer to the project, the source version and the operation id, and
   confirm the new version. The lookup must tell that exact save, a definite non-save
   and an unresolved one apart, even after a later version is saved. The provenance
   should be bound to the issued draft, "such as through a server-owned draft or a
   digest-bound issuance record", and no human review route may replace a model.

Steps 3 and 5 (the host's native commands, the launcher, the app's wiring) are
kriishnaa-18's, and step 4 (the first RiskScore) is paria03's; none of them is here.

## What was produced

- `engine/engine/ai_projects.py` (new): `ProjectAi`, the three operations over one
  project workspace.
- `engine/engine/api/ai_routes.py`: `POST /ai/project/generate`, `/ai/project/save` and
  `/ai/project/lookup`, for the host only, and `install_ai_routes(..., workspace=,
  host_token=)`, which turns them on when the AI and the project folders are both on. A
  draft's time counts from the request's arrival.
- `engine/engine/api/server.py`: the host's proof keeps an `X-Tmodel-Ai: 1` socket open
  while the operations are on; `serve()` turns them on with `--projects --enable-ai`.
- `engine/engine/model_workspace.py`: `save_version(..., ai_draft=, source_sha256=)` and
  the version record's `ai_draft`, with its checks; `project.json`'s `ai_not_saved`;
  `current_version_text`, `saved_ai_draft`, `settle_ai_draft` and `is_open`; a mark
  beside the next version's name while a save writes it, so the file a stopped save left
  is set aside and any other is refused; and `project.json` checked as a read checks it
  before each write (kriishnaa-18's review and the reviewer's, below).
- `engine/engine/cli.py`: the `--enable-ai` help says what `--projects` adds.
- `engine/AI_PROPOSALS.md` (the host's operations) and `engine/MODEL_WORKSPACE.md` (the
  `ai_draft` record): the interface.
- `engine/examples/ai-proposals/project-contract.json`: a request and an answer for each
  kind of answer, made by the tests from the real routes. `contract.json`, which #305
  copies byte for byte, is unchanged.
- `engine/tests/test_ai_projects.py`: 93 tests, against #303's stand-in Ollama; and
  `engine/tests/test_model_workspace.py`: the save's mark, the file set aside or
  refused, and the check before each write, 19 tests in place of one, and the mark's two
  steps in the test that fails a save at each step.

## Choices the agent made, open to review

- **Routes for the host only.** Each needs the host's secret (`Authorization: Bearer`)
  and refuses any request with an `Origin` header, as `/workspace/host/*` does, so no
  webview page can call them; their preflight is refused, and they send no CORS headers,
  so no page can read even a refusal. The app reaches them
  through the host's native commands (DL-0084), on a socket the host has proved is the
  engine it started.
- **The engine reads the version.** Generate takes `model_id` and `revision`, and the
  engine reads that version's exact text (`current_version_text`): its file, checked
  against the SHA-256 in `project.json`. Only a project's current version can be drafted
  for, as DL-0084's panel allows; a read-only file, an older version, an unknown one or
  one whose file is gone is refused before any prompt.
- **A digest-bound issuance record.** Generate remembers each draft it gives out by its
  project, its version and the SHA-256 of its `model_text`, with who drafted it and the
  SHA-256 of the version it was made from, the newest 256, in memory. A save stores only
  text so remembered for its source version, and only while that version still has that
  content: under the project's lock, the digest `project.json` lists for it and its
  file's bytes must both be the issued SHA-256 (kriishnaa-18's review). So neither the
  app nor the host can write a model through these routes, and the provenance saved is
  the engine's own record of the draft.
- **One save path.** The save goes through `save_version`, the workspace's only save,
  so the version check under the project's lock, the schema check, the atomic append and
  the untouched original are a review save's. Before it, the engine computes the risk
  summary a review save writes (`annex-h-table-h8`, the app's `REVIEW_MATRIX`), whose
  graph checks (`project_model_graph`, `AttackGraph`) refuse a bad draft. The new
  version's description says it is an AI draft, not yet reviewed (CLAUDE.md: an
  AI-generated path is never presented as reviewed).
- **The version first.** A save compares its version with the project's current one
  before it asks whether this engine drafted the text, so a draft for an older version
  is `409 revision_conflict`, which the app answers with a reload, even when the engine
  no longer remembers the draft: after it was saved, or after a restart (kriishnaa-18's
  review: it was `403`, a refusal).
- **A save stopped before its commit point.** A save first puts an empty mark beside
  the next version's name (`.v002.yaml.saving`), flushed to the disk, and removes it once
  `project.json` lists the version. If the engine stops after writing the version's file
  but before `project.json` lists it (killed, or the Mac's power cut), the file is left
  with its mark. The next save, an AI draft's or a review's, sets that file aside under
  a new hidden name in `versions/`, `.v002.yaml.<16 hex>.interrupted`, and goes on; it is
  never removed or written over, and a save that then fails puts it back. Before, every
  later save was refused until a person moved the file (kriishnaa-18's review). A file
  there without the mark was put there by hand, or is a real version from before
  `project.json` was put back from a backup, DL-0075's reason for refusing, so a save
  still refuses it ("Move it out, then save."), as it does a marked file it cannot move
  (the reviewer's findings, below). A mark left by a save stopped just after its commit
  point is removed by the next save.
- **The outcome lives in `project.json`.** The new version's record keeps `ai_draft`:
  the operation id, the text's SHA-256 and `generated_by`. A save that repeats an
  operation id answers the version it made and writes nothing; a different draft or
  source under that id is refused. Lookup reads the record, so its answer holds after
  later versions and after a restart, and a `project.json` with an `ai_draft` the engine
  would not have written is damaged.
- **"Not saved" is final, for every engine.** A lookup that finds no version holding its
  operation id adds the id to `project.json`'s `ai_not_saved`, under the project's lock,
  the lock every engine's saves take (an `flock`), and a save reads `project.json` again
  under that
  lock and refuses a listed id. So a save still on its way, in this engine or another,
  and after a restart too, cannot make a `not_committed` answer wrong (kriishnaa-18's
  review: the record was in memory only). While a save or a lookup of an operation runs
  in this engine, another request for it answers `unknown` and does nothing. An error
  answer means only that the request wrote nothing; it settles nothing. A lookup that
  cannot record its answer (the lock busy too long, up to about 20 seconds; a failed
  write, as in a folder the engine cannot write) answers an error and records nothing,
  which the app reads as unknown. An unexpected failure of a
  save is settled by reading `project.json`; if even that fails, the answer is
  `unknown`.
- **The app's names and codes.** Save and lookup answer in the shape #305's
  `parseProposalSaveOutcome` reads (`projectId`, `operationId`), so the host passes them
  on unchanged, and their errors use the review routes' envelope, with `current_revision`
  on a conflict. Generate's errors are the AI routes' codes, the ones `readAiError`
  accepts: a project not open is `permission_denied`, a version that cannot be drafted
  for is `validation_error` with a message that says why.
- **The host's bounds.** #305's `project_host.rs` reads at most 32 MiB, some of its
  readers with the headers counted in it, and takes `model_text` up to 16 MiB. #303 drafts only
  for a model of at most 4 MiB, so a draft is that with its proposals; still, the
  generate answer's body is held to 32 MiB less 4 KiB and sent as UTF-8, not `\u`
  escapes, and a draft larger than a version may be (16 MiB), or an answer larger than
  the host reads, is refused as `generation_failed`, never cut off. A save's body is at
  most twice 16 MiB and 64 KiB (a version's most, JSON-escaped), the others 16 KiB.
- **A deadline inside the app's.** The app waits five minutes for a draft, counted from
  before the host opens its socket, the same as #303's limit for a whole draft. The
  whole generate operation stops ten seconds sooner, 290 seconds after the request
  arrives, before its body is read: reading the version, every attempt and building the
  answer all count (kriishnaa-18's review). Past it the answer is `generation_timeout`
  and the draft is not given out. So the app gets the engine's own answer, and the
  engine is free again.
- **Cancellation, as documented semantics.** Closing the socket does not stop a draft:
  the engine finishes it or stops at that limit, and until then another draft answers
  `busy`. The app already "ends the desktop wait while the engine can finish
  independently" (DL-0084).
- **The keep-alive as for an import.** `X-Tmodel-Ai: 1` keeps the proved socket open only
  while the operations are on, as `X-Tmodel-Import: 1` needs `--enable-import`. The host
  uses one socket per request, the app's `GET /ai/status` included.

## Limits

- The drafts given out are remembered in memory: after the engine restarts, a draft from
  before it cannot be saved, and the app generates again.
- A project lists at most 1,024 operation ids as not saved, about 45 KiB of
  `project.json`, and none is ever dropped: a dropped id could then be saved. Past that, a
  lookup of a new id answers `workspace_failure` and records nothing, which the app reads
  as unknown; a project started from the current version lists none. Each listed id is
  a save whose answer the app lost, so a project should never come near it.
- A file set aside stays in `versions/` until a person removes it; the engine never
  reads it.
- A lookup records "not saved" in `project.json`, so in a project folder the engine
  cannot write, a lookup that finds no version answers `save_failure` each time, which
  the app shows as unknown.
- On Windows, which has no `flock`, two engines share no lock: "not saved" holds within
  one engine only, and a save can set aside another engine's marked file before that
  engine's commit point. No Windows installer is provided (README.md).
- A draft cannot be cancelled (above).
- The host's native commands are not written yet (DL-0084 step 3), so the routes are
  tested with Python clients sending what the host is to send: the proof with
  `X-Tmodel-Ai: 1`, then one `HTTP/1.0` request with `Connection: close` on that socket.
- An engine saves only drafts it made itself: a second engine on the same project (one
  started by hand) has its own. The project folder's lock still orders their saves and
  their lookups' records.

## How it was checked

- `tests/test_ai_projects.py`, 93 tests, through the real routes with #303's stand-in
  Ollama: the draft for the current version, every refusal before a prompt, the save and
  its record (the exact answer the app reads, the parent version, the risk summary, the
  description, the original and v001 kept byte for byte), a repeated save, text the
  engine did not draft or that was changed, a stale version, one operation id for two
  drafts, lookup after a later version and after a restart, "not saved" refusing a later
  save, a save in flight answering `unknown`, failures before and after the commit
  point, the host's proof with and without the operations, `serve()`'s wiring, damaged
  `ai_draft` records, the size bounds and UTF-8, and each finding of the two reviews
  below: "not saved" after a restart and in a second engine, a lookup waiting for another
  engine's save, the not-saved list's limit and damage, a source file changed on disk or
  put back while a save runs, a stale draft after a restart, and the deadline, with a
  clock the test moves; and the reviewer's findings below: another engine's lookup just
  before a save takes the lock, a lookup while another process holds the folder's lock,
  the source changed just before the lock, an answer built past the deadline, and a
  lookup that would damage `project.json`.
- `tests/test_model_workspace.py`: a file, a folder or a link a stopped save left at the
  next version's name, with its mark, is set aside as it was, and the save goes on; a
  save failing at any step puts it back with its mark; a real save killed just before
  its commit point is set aside by the next; without the mark, or when it cannot be
  moved, the save refuses and changes nothing; a mark left after the commit point is
  removed by the next save; a save that would damage `project.json` writes nothing.
- The answers were checked against #305's parsers at `18d57f5`: the tests repeat
  `parseProposalSaveOutcome`'s rules; `parseAiDraft` and `parseWorkspaceVersions` ignore
  the new `source` and `ai_draft` keys; every error code is in `readAiError`'s table;
  the bounds are `project_host.rs`'s.
- The new tests fail on main (`340d5aa`), which has none of this: the file cannot load
  there, and main answers the three routes `404 not_found`. Each test added for the
  review fails in a copy with that one fix taken out, and passes with it. Each test
  added for kriishnaa-18's review fails on `725c370`, the commit reviewed, run in a copy
  of it: for the reason the finding names (a save after `not_committed`, a save from a
  changed source, every save refused after an interrupted one, `403` for a stale draft,
  290 seconds whatever the reads took), or, for the not-saved limit, the renamed lookup
  step and `source_sha256`, because `725c370` has no such name. Three tests changed for
  it still pass there, since what they check held before: the draft's 290 seconds, a
  draft this engine made for that version, and a version put back with other content.
  The 25 tests added for the reviewer's findings, or changed for them beyond counting
  the mark's two steps, fail on `725c370` too: the three on a file without the mark only
  by the message's wording, since `725c370` refused such a file as well; two because it
  has no step to break or skip; and the lookup that would damage `project.json` because
  `725c370`'s lookups wrote nothing there. Each of the 25 also fails in a copy with its
  part of the fix broken on purpose, one part at a time: thirteen parts, each break
  caught.
- The engine's suite (here without `test_store.py`, `test_store_export.py` and
  `test_store_library.py`, which need `pyoxigraph`; CI runs them), `ruff check` and
  `ruff format --check` (CI's ruff 0.17.6), `bin/validate-archdoc` and `git diff --check`
  pass, also with main (`91a1ec6`) merged in.

## The review (2026-12-03)

One independent reviewer read the whole change against DL-0084, #305's parsers and the
code, and found:

1. **Fixed: a saved operation could later be answered with an error.** A request under
   a saved operation id with another draft or source was refused, rightly, but the
   refusal settled the id as not saved, so the original request repeated was then
   refused too while lookup said committed. Now an id is settled only once the engine
   has found no version holding it.
2. **Fixed in the text: "nothing will be saved under that id" after any error.** An
   error before the engine reads the project does not settle the id. The interface now
   says what holds: an error means the request wrote nothing.
3. **Fixed: a test that could not fail, and CORS on the host's routes.** It looked for
   the CORS header in the answer's body. The routes sent `Access-Control-Allow-Origin`
   on refusals to the app's origins; they now send no CORS headers, and the tests read
   the headers.
4. **Fixed: lookup held the engine's lock while reading `project.json`.** On a slow or
   evicted folder that would have held up every other project's operations. Lookup now
   marks its operation as running and reads outside the lock.
5. **Fixed in the text: `404 not_found`** when the project folder or its `project.json`
   is gone.
6. **Fixed in the text: drafts are at most 4 MiB plus their proposals** (#303's limit),
   and not every one of the host's readers counts headers in its 32 MiB. The save body limit
   stays at a version's most.
7. **Fixed: a damaged `ai_draft` gave `500`.** A `NaN` in `generated_by`, which
   `json.loads` reads, made the version list fail; the record's values are now checked
   as written, and such a project is damaged (`workspace_failure`). The same holds today
   for a version's `summary` (#288's check); that is left for #288's owner, as a
   follow-up.
8. **Fixed: the engine's draft deadline equalled the app's five minutes.** Project
   drafts now stop at 290 seconds.
9. **Fixed: a draft was bound to its version's label only.** A folder put back from a
   copy whose version had other content under the same label would have taken it. The
   issuance now keeps the source version's SHA-256, and a save checks it: otherwise
   `409 revision_conflict`.

The reviewer found no deadlock, no write after the commit point that could answer an
error, no way for a page to reach the routes, and no leaked path or secret, and checked
#305's parsers and the remaining claims here.

## kriishnaa-18's review of 725c370 (2026-12-03)

kriishnaa-18 checked a clean merge with main, #305 against the engine's real answers,
the engine suites, and the packaged sidecar (authentication, generation, save, and a
lookup after a restart, with recorded Ollama answers), and found three blockers and two
contract issues. All five are fixed:

1. **P1, save outcome finality.** `not_committed` could later become `committed` in
   another engine, after a restart, or once the in-memory record dropped the id. "Not
   saved" is now recorded in `project.json` under the project's lock (above).
2. **P1, source integrity.** A draft could be saved after its source's content changed:
   the digest was compared once, before the lock, and the file was never read. Under the
   lock, a save now checks the digest `project.json` lists for the source and the file's
   bytes.
3. **P1, interrupted save recovery.** An engine stopped before `project.json` was
   replaced left a version file that stopped every later save. The next save now sets it
   aside and goes on (above).
4. **P2, revision conflicts.** A stale draft the engine no longer remembered answered
   `403`. The version is now compared first: `409 revision_conflict`.
5. **P2, generation deadline.** The 290 seconds did not cover reading the request and
   the version, or building the answer. They now count from the request's arrival to the
   answer built.

## The review of the fixes (2026-12-03)

One independent reviewer swept the module again after these fixes, with two engine
processes, an exFAT disk image and changes that break the code on purpose, and found all
five findings fixed. What it found besides is fixed here:

1. **The race behind the first finding had no test.** Another engine's lookup between a
   save's first check and its lock: the second check, under the lock, refuses the id,
   and taking it out failed no test. A test now runs that lookup just before the save
   takes the lock (`422`, one version, the id listed only as not saved).
2. **A real version could be set aside without a word.** After `project.json` was put
   back from a backup, the next save moved a real version file aside and answered
   success. A save now marks the next version's name before it writes the version, so
   only a file a stopped save left, with its mark, is set aside, and any other is
   refused, as DL-0075's save did.
3. **Two dead ends.** A stopped save's file that could not be moved (Finder's Locked
   flag) made every save answer `save_failure`, which the app shows with "Try Save New
   Version again", for good: it is now `workspace_failure`, which the app shows as
   "Saving is not available", with "Move it out, then save." In a project folder the
   engine cannot write, every lookup that finds no version answers `save_failure`,
   which the app shows as unknown: now in the limits, here and in both interface
   documents.
4. **MODEL_WORKSPACE.md contradicted itself** about a file at the next version's name;
   its limits still said such a file stopped the next save. Rewritten.
5. **This entry said every test added or changed** for kriishnaa-18's review fails on
   `725c370`; three changed tests pass there. It now says so.
6. **Tests that would not notice a regression.** The thread lock of the one process the
   tests run in, not the folder's `flock`, ordered the "second engine" tests, and moving
   the source file's check before the lock, or the deadline's before the answer is built,
   failed no test. New tests hold the `flock` from another descriptor, change the file
   and move the clock inside those windows.
7. **Wording.** The lock can be busy up to about 20 seconds (10 for each of its two
   parts), not 10; and "every engine" holds through `flock`, which Windows lacks.
8. **`project.json` was written without the checks a read makes,** so a mistake in the
   engine (taking out item 1's check, say) could leave a project no engine reads. A save
   and a lookup now check the new `project.json` first and refuse with
   `workspace_failure`, writing nothing.

## What a human accepted

- Clovier, 2026-12-02: after kriishnaa-18 asked for DL-0084's steps 1 and 2 first, asked
  for them to be built ("start the AI backend, make no mistakes"), locally until Clovier
  decides on a pull request.
- Clovier, 2026-12-03: asked for kriishnaa-18's findings on `725c370` to be fixed
  ("fix 309").

The code and the wording are Claude Code's draft until the pull request review accepts
them.

## What was rejected, and why

- **A server-owned draft, saved by its id.** The engine would hold every draft's text (up
  to 16 MiB each) until it is saved or dropped; the app and the host already hold the
  text, and its SHA-256 gives the same guarantee.
- **Generating from text the app sends.** DL-0084 asks for the exact version, and the
  text would be the app's, not the project's.
- **A human review route for the save.** DL-0084 rules it out: review saves change
  verdicts and ratings, not whole models.
- **An operation log in memory only.** After a restart the host could not learn whether
  a save landed. **A separate operations file** in the project folder would be a second
  write that could disagree with `project.json`, whose rename is the one commit point.
- **Settling an operation when its save fails.** An error answer settles nothing: only
  a lookup does, under the lock, so a save that failed, perhaps because the folder
  cannot be written, needs no second write.
- **Removing an interrupted save's file,** or writing over it: it could be a real
  version (DL-0075).
- **Setting aside any file at the next version's name** (the first fix for
  kriishnaa-18's review): a real version from before a restored `project.json` would be
  moved aside with no one told. Only a file with a stopped save's mark is.
- **Dropping the oldest not-saved ids** to make room: a dropped id could then be saved,
  and an earlier `not_committed` would be wrong.
- **Keeping the socket open for any `X-Tmodel-Ai` probe.** An engine without the
  operations has nothing for the host on that socket.

## Follow-ups

- **kriishnaa-18 (DL-0084 step 3):** the native commands on `X-Tmodel-Ai: 1` sockets,
  `--enable-ai` in the launcher, and the host's reading of the answers: a save's `409` is
  the app's conflict, any other error its refusal, and only a missing or unreadable
  answer a lookup.
- **paria03 (DL-0084 step 4):** the first RiskScore for a drafted threat.
- **Stopping a draft when the host closes its socket,** if waiting out the limit proves a
  problem.
- **A version `summary` with `NaN`** in a hand-edited `project.json` makes the version list
  answer `500`, not `workspace_failure` (#288's check, the review's seventh finding).

## Gate

`bin/validate-archdoc` clean. The engine tests, `ruff check` and `ruff format --check` pass
on the files this change touches.
