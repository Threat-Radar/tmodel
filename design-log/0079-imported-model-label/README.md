---
schema: "archdoc/v1"
id: DL-0079
title: "Imported models: their own kind and label, by the im- prefix (#281)"
type: process
status: draft
version: "0.7.0"
date: "2026-11-27"
updated: "2026-12-04"
record: DL-0079
human_owner: Clovier
bears_on: [R-018]
defers_to: ARCH-0001
---

# DL-0079: the imported-model label

## Question asked

#281, from DL-0068's follow-ups: the app labels every `pv-` model "Proposal example (AI-drafted,
unreviewed)", but a model `tmodel import-sbom` writes (#257) is made by a tool from an SBOM and a
scan, not drafted by AI. How should the app tell an imported model apart, in the model list and
in the report's banner?

## What was produced

- **The kind:** `engine/engine/core.py` picks a model's kind from its file name (`MODEL_KINDS`).
  A file named `im-NN-*.yaml` is now the kind `imported`, labelled "Imported starter model (from
  an SBOM)", and the list shows it after the proposals. (The first label also said
  "unreviewed"; see the review changes below.)
- **The report banner:** `apps/desktop/src/report-render.ts` gives an imported model its own
  notice: it was imported by `tmodel import-sbom` from a container image's SBOM, with its
  vulnerability scan if one was given (see the review changes below), every link in it is
  proposed until a person reviews it, and it is a starter model, not a security assessment. The sentence about recorded reviews still comes from
  the model's Reviews, never from its kind.
- **The list's banner:** the Pages index of models (`apps/desktop/src/model-pages.ts`) says that
  some of its models were imported only when it lists one (`modelListNotice`); with none, as
  today, its text is unchanged word for word.
- **Opening and reviewing them:** `engine/engine/propose.py` adds `im-` to the model prefixes
  the engine's proposal functions accept (`MODEL_PREFIXES`). Without it the list showed an
  imported model, but the Graph tab's saved views (`GET /proposals`), `tmodel propose` and
  `tmodel accept` refused it as "not a model file", and the proposals list left it out.
- **The model picker:** `apps/desktop/src/model-catalog.ts` shows an imported model's count of
  accepted threat reviews, as for every model ("Unreviewed" for one with none accepted until
  kriishnaa-18's second review, below).
- **Three tests that walk spec/vectors:** `test_paths_vectors.py` and `test_graph.py` require
  every model they check to hold attack paths, so they leave `im-` files out, as they leave out
  SDL models (and the paths test `pv-` files): an imported model holds none until someone adds
  them. The order check in `test_models_surface.py` names every kind, so it now names
  `imported`. Without these, the first committed `im-` file would fail all three.
- **The schema check:** `.github/workflows/schema.yml` validates any `im-*.yaml` against the
  proposed container, as #292 does for `pv-*`, and passes when there are none.
- **The docs:** `spec/vectors/README.md` has a section for imported starter models, and the
  `kg-propose` skill names them as a target.
- Tests: `test_an_imported_model_has_its_own_kind_after_the_proposals` and
  `test_an_imported_model_is_proposed_to_and_accepted_like_the_others` (engine); in
  `report-render.test.ts`, "tells an imported starter model apart from a proposal drafted by AI"
  and "names imported models in the list's banner only when the list holds one"; and the
  picker's count check in `model-catalog.test.ts`.

## Choices open to review

- **A file-name prefix, not a field in the model.** Every kind is already chosen by prefix, and a
  marker inside the model would need a schema addition the sponsor reviews. The prefix is short,
  like `mvp-`, `tv-`, `pv-` and `sdl-`.
- **Rejected:** `sbom-` (longer, though plainer), and keeping `pv-` with a marker in the file
  (the schema change above).
- **An imported model is a proposal target.** A person reviews its links as for a `pv-` model:
  an agent or a person proposes, and the sponsor decides with `tmodel accept`. A model the app
  opens but nobody can propose to would leave the importer's proposed links no way to be
  reviewed. Every collection the importer writes is already one a proposal may change, so the
  drift guard in `test_propose_v2.py` holds for it.
- **Not in this change:** the importer's `-o` help still suggests a `pv-` name on #268's branch;
  #287's route change on that branch makes it suggest `im-01-NAME.yaml`.

## How it was checked

- The engine suite, `ruff check` and `ruff format --check`.
- The app's typecheck, tests and build; the browser preview regenerated and
  `render_app.py --check` passes; the publishing tests, `check_links.py` and
  `check_identities.py`.
- A real imported model (#268's alpine fixture, made by `tmodel import-sbom` and saved as
  `im-01-alpine.yaml`), through every engine route the app calls for a model, on a local
  server. Before the prefix change, `GET /proposals` refused it as "not a model file" and the
  proposals list left it out. After it, `/models` labels it, `/graph` (92 nodes),
  `/attack-paths` (no threats) and `/proposals` all answer, and the list includes it.
- A copy of this branch with that model committed, as the first imported model will be. The
  new schema step validates it, `check-refs.py` resolves all 177 of its references, and the
  publishing checks pass with it published. The engine suite passes once the order check names
  the imported kind (this change; it failed before). Of the app tests, only the popover check
  in `canvas-layout.test.ts` failed, in one run of four; it fails at times on `main` too.
- `bin/validate-archdoc` and `git diff --check`.

## Review changes (2026-11-29)

kriishnaa-18 reviewed `5d82c40`: the classification, the proposal operations, the graph, the
schema step and the app's workflow work; two smaller points, and #292's guard:

1. **An SBOM-only import claimed a scan.** `tmodel import-sbom` takes the SBOM alone (`--scan`
   is optional), but the report's banner and the list's banner always said "from a container
   image's SBOM and its vulnerability scan". Such an import holds no vulnerabilities, no
   Assertions and no Parties (alpine's: 17 components and nothing else). The report's banner
   now says a scan was used only when the model holds a scan's findings; with none, it says
   the model names no known vulnerabilities because no scan was given or the scan found none,
   since the model cannot tell which, and that a part with no known vulnerability is not
   proven safe. The list's banner says "with its vulnerability scan when one was given".
2. **The label kept "unreviewed" after a review.** The kind's label was fixed text,
   "Imported starter model (from an SBOM, unreviewed)", shown in the picker and the report
   whatever the model's Reviews said. It is now where the model came from only, "Imported
   starter model (from an SBOM)"; its review state comes from its Reviews (the picker's
   "Unreviewed" until a person's accepted review is recorded, then "1/2 accepted"; the
   report's sentence about recorded reviews). The `pv-` label still says "AI-drafted,
   unreviewed"; that is #281's earlier wording for the committed proposal vectors, left as
   it is here.
3. **An empty model passed the schema step** (#292's review): linkml-validate answers "No
   issues found" for an empty or comments-only file. `spec/schema/check_model_content.py`
   now runs first on every vector and extraction file (`im-` ones included) and refuses one
   that holds no record; `spec/schema/test_check_model_content.py` covers the empty,
   whitespace-only, comments-only, empty-mapping and record-less cases. #292 carries the
   identical script, test and step, so the two merge cleanly in either order.

Tests: the report's banner for an import with and without a scan's findings; the picker's
state for an imported model before and after an accepted review, with the label unchanged;
the engine's label and `reviewed_threats` once a person accepts a threat. The browser
preview (`docs/app/`) is rebuilt for the new bundle. Two browser tests
(`canvas-layout.test.ts`'s popover check and `risk-contrast.test.ts`'s light-mode text) fail
on this Mac with or without the change; CI's frontend job runs them.

## kriishnaa-18's second review (2026-11-29)

kriishnaa-18 found the first round's cases fixed and the shared schema guard working, and
two related labeling cases left:

1. **A vulnerability added by hand implied a scan.** The report's banner chose its words by
   whether the model holds vulnerabilities, so a person adding one to an SBOM-only import
   made it say a scan was used. As she suggested, the banner now calls the scan optional,
   whatever the model holds: "from a container image's SBOM, with its vulnerability scan if
   one was given", and a part with no known vulnerability is not proven safe.
2. **A model whose threats were rejected still said "Unreviewed".** The picker inferred a
   review state from the absence of an accepted review, so rejections looked like no review
   at all. As she suggested, it now shows the accepted count for every kind of model ("0/2
   accepted"), proposals included, which had shown "Unreviewed" since #272 (imported models
   since #281).

Two tests cover these: the banner is the same text with and without vulnerabilities, and
the label is the count for every kind of model (core, worked, proposal, imported, other). The branch is
merged with main (`87dfb44`), and `docs/app` is rebuilt from the merged tree, since main had
moved the library pin, and with it the app's library data, since the last rebuild.

Left for later, since she asked for no engine changes here: the `pv-` kind's label in
`engine/engine/core.py`, "Proposal example (AI-drafted, unreviewed)", still states a review
state from the file's prefix; it is true while no `pv-` file records a Review, and the first
accepted one would make it false. And `engine/engine/import_sbom.py` writes "The scanned
build" into every import, SBOM-only ones too, meaning the build Syft's SBOM describes, not a
vulnerability scan; "The build the SBOM describes" would say so.

## kriishnaa-18's third review, of `417b155` (2026-11-30)

kriishnaa-18 found the labeling cases and the schema guard resolved (13 hosted checks, 796
frontend tests and 93 targeted engine tests passing, checked with #292 and main) and one
blocking problem in what #281 newly allows, `tmodel accept` on an `im-` model:

1. **A decision could corrupt valid YAML whose lists are not indented.** `tmodel accept`
   rewrites only the blocks it touches, and it found and wrote list items as `  - `, the
   example models' layout. YAML that puts a list's items at their key's indent (`- id:` at
   the start of the line), as PyYAML writes by default and as a project's saved versions
   are written (`model_workspace._dump`), broke it: accepting raised an unhandled
   `ParserError`, and rejecting with `--declare-sponsor` wrote invalid YAML, reported
   success and took the proposal off the pending list. Now each edit, removal and addition
   uses the indent the file's own list uses (for a list the file does not have yet, the
   indent of its other lists). And under either verdict, a rewritten model must read back
   as the model the decision makes, and pass the model checks, before the model, the
   proposals or the decision log is written; otherwise the command refuses, says why, and
   writes nothing. A model file that is not valid YAML is refused the same way, not with a
   traceback. `tmodel import-sbom` itself indents its lists, so a fresh import was not hit;
   an import saved as a project version is.

Six test cases cover this, and all six fail on `417b155`: accepting (additions, an edit and
an accepted Assertion), rejecting, and a removal on a model in PyYAML's own layout; a layout
the edits cannot extend (the parties as an inline list), refused with nothing written under
either verdict; and a model file that is not valid YAML. On the real alpine import
(`im-alpine.yaml`, 1,000 lines), both as the importer wrote it and as a project save writes
it, a proposal that adds a party and a mitigation and edits a component was accepted and a
second one rejected, each file staying valid YAML whose graph loads; on `417b155` the saved
layout's edit was refused, as no `  - id:` line was found.

Her non-blocking note is a follow-up: where a model records whether a scan was given, the
Model Report could tell an SBOM-only import from a scan that found nothing. The report
cannot tell them apart today, so the importer would first need to record that in the model.
The safety sentence stays as it is.

A reviewer pass over the rest of `tmodel accept` and `tmodel propose` found more, all
fixed here:

- **Other reads still ended in a traceback:** a proposals file or decision log left with
  merge-conflict markers (as two branches deciding on one model leave them), an empty
  decision log, and a model `tmodel propose` could not read. Each is now refused, naming
  the file (`propose.read_yaml`), and an empty decision log starts a new one. So is a model
  holding an impossible date, which PyYAML refuses with a `ValueError`.
- **A second key passed the read-back check.** A list written `"views": []` was not found
  by the edits, which added a second `views:`, and PyYAML reads the last of two keys. The
  read-back now refuses a mapping that has a key twice.
- **A value holding U+2028** (a line separator, which a project save writes inside a quoted
  value) was split there: `417b155` turned "owns a" into "owns a", and the first fix
  refused the decision. The text is now split at newlines alone.
- **A file that could not be written** (a read-only folder for the decision log) left the
  model changed and the proposal gone, with no decision logged. All three files are now
  written beside their targets first and then put in place, so a write that fails changes
  nothing.
- **Smaller:** an id that only starts with the one edited (`component:render-worker#2`)
  was taken for it; items written `-   id:` (PyYAML with `indent=4`) could not be edited; an
  empty list took `  - ` in a file whose lists have none; `[]` with a comment after it was
  not extended; and rejecting on a model that does not hold together blamed "the proposal".

Thirteen more test cases cover these, all failing on `417b155`. The reviewer's stress run,
1,005 cases (three models, among them the real alpine import, in about a hundred layouts,
every kind of change, both verdicts), now ends in 873 decisions recorded and 94 refused with
all three files unchanged; none writes a wrong file or ends in a traceback. On `417b155`, 151
wrote a wrong file and 9 crashed. The engine suite with Python 3.13 and no pyoxigraph: 1492
passed, 16 skipped, with the two store test files failing for want of pyoxigraph as before.

Left as limits: a file with CRLF line endings is written back with LF ones, and a comment
indented deeper than an item's keys, just before the next item, goes with the item above
when that item is edited.

## kriishnaa-18's fourth review, of `4d2a3b7` (2026-12-03)

kriishnaa-18 found the lists without indentation resolved under both verdicts, and the
labels and the schema guard intact with current main, and one problem left:

1. **A decision log that could not take its place left the rest changed.** The third
   review's fix wrote all three files beside their targets first, so a file that could
   not be written changed nothing. But they then took their targets' places one at a
   time: the model, the proposals, then the decision log. When the log could not (a
   folder in its place, say), the model stayed changed and the proposal gone, while the
   command reported a failure. Now each target that exists is also kept under a second
   name beside it before anything changes (a hard link, or a copy where the volume has
   none), and if one file cannot take its place, those already changed are put back as
   they were: a failure leaves the model, the proposals and the log as they were. If
   even putting one back fails, the command names it and the copy that holds its earlier
   text, and keeps that copy.

A review agent checked this fix three times before it went up. What it found is fixed here:

- **A copy kept after a failed put-back was lost to the next decision.** It had a fixed
  name, which the next decision on that model wrote over and then removed. Now no
  decision and no proposal starts while a working file that a decision left is beside
  the model, its proposals file or its decision log, whichever files it writes (on the
  first try, rejecting the same proposal still went through, since a rejection leaves
  the model alone). `tmodel accept` names the file and says what to do: delete a file
  that never took its place, an unfinished copy, or a copy with the same text as the file
  beside it; a copy whose text differs holds that file's text from before the decision,
  so delete it if the decision log records the decision, and else rename it back. Done
  as they say, these leave the three files as they were before the decision, or all as
  decided. `tmodel propose` only says that a decision did not finish and that the sponsor
  deals with it first, since whoever proposes, often an agent, leaves a model's files
  alone.
- **The working files had fixed names and were opened through links.** A link left at
  `.<model>.accept-tmp` (a branch can carry one) had the new text written through it, to
  wherever it pointed, and was then moved into the model's place. Now each working file
  gets a random name and is made only where nothing has that name, so nothing left there
  is written through; a link at the old names is refused.
- **Modes and links were not kept.** The new files took the umask's mode, so a private
  model became readable to all, and a linked proposals file or decision log became a
  plain file. Now a new file is made private and given the mode of the file it replaces
  while it is still empty, so its text is never more open than that file's (a file that
  is new takes the umask's mode), and a link or a folder where one of the three files goes
  is refused before anything changes. Where the volume has hard links, a file put back is
  the very file that was there, its mode, time and identity kept; where it has none, the
  copy is written whole to the disk, with its file's mode, before any file changes, under
  another name, and only then named as the copy. On the second try it was written under
  that name from the start, so a decision killed just after making it left it empty, and
  the advice to rename it back emptied the model.
- **Only an error put the files back.** Ctrl-C while the new files were written left
  them beside their targets, and Ctrl-C while they took their places left the three out
  of step. Now an interruption cleans up or puts back as an error does. What changed is
  read from the folder, not noted as it happens, so a file that took its place just
  before the interruption is put back too.
- **`tmodel propose` emptied the proposals file and then wrote it in place,** as it does
  on main: a write that stopped part way, as on a full disk, left every pending proposal
  unreadable, with a traceback. Now it writes a new file beside it, which takes its place
  with its mode; a failure is an error saying the pending proposals are as they were. It
  refuses a linked proposals file, and removes its new file if that cannot take its place.
- **Messages** say what could not be done (write, remove, copy aside), and the docstrings
  no longer say nothing was written when a file could not be put back.

Thirty-three new test cases cover these. The 29 on `tmodel accept` all fail with
`4d2a3b7`'s `accept.py`: the decision log refused its place under either verdict, with
one proposal pending (the proposals file is removed), two (it is rewritten) or a decision
already logged (the log is rewritten, and a rejection does not write the model), each
leaving all three files byte for byte as they were, with no working files, and the same
decision then going through; the proposals file refused, removed or rewritten; a folder
where the log goes, refused before any file moves (on `4d2a3b7` the model changed and the
proposal was dropped); a linked proposals file or log, left alone; a link at
`.<model>.accept-tmp`, not written through; a file that cannot be put back after an error
or an interruption, named with its copy, which stops the next decision, a rejection of the
same proposal and a new proposal, until it is renamed back as the refusal says; each kind
of file a decision leaves, named with what to do, and one that cannot be read, a plain
refusal rather than a traceback; a decision killed just after its first
working file is made, with hard links and without, then dealt with as each refusal says
(without hard links this also fails with the second try's copy); Ctrl-C while the files
are written, before the log moves and just after a move; the modes, also at the moment
the text is written; and, without hard links, the copy putting a file back with its mode,
and a copy that fails part way removed. Of the four on `tmodel propose`, three fail with main's
`write_proposals` (a write that stops part way, at a file size limit in a separate
process; a linked proposals file; a new file that cannot take its place), and the fourth
pins the mode that main's write kept. Taking out any one part of the fix fails its tests
(20 parts, each tried alone). By hand on this Mac, with real failures (a decision log or
proposals file made immutable, a file size limit while writing), all three files stayed
byte for byte as they were, and no working file was left. And a decision killed at each of
764 points, just before and just after each call that changes a file (with and without a
decision log, under either verdict, with one or two proposals pending, with hard links and
without, and while files were being put back), then dealt with as each refusal says,
always ended with the three files all as before it (622) or all as decided (142).

Left as a limit: the files still take their places one after another, so a crash, a
power cut, or a second Ctrl-C while files are put back leaves them out of step. The
copies stay beside them, and the next decision or proposal refuses to start until each
is dealt with as its refusal says.

## kriishnaa-18's fifth review, of `d883408` (2026-12-03)

kriishnaa-18 found the YAML and rollback fixes resolved, the branch merging cleanly with
main, and imported models opening in the macOS app and starting projects, and four
problems left. All four are fixed:

1. **P1, decisions at once.** Two `tmodel accept` runs at once could both report success
   while one's accepted change and its decision log entry were lost: each wrote what it
   had read before the other wrote. Now `tmodel propose` and `tmodel accept` take an
   exclusive lock on the model's folder (`flock`, `model_lock`) from their first read of
   the model, its proposals or its decision log to their last write, so they run one at
   a time. One that waits more than 10 seconds for another refuses and changes nothing.
2. **P1, schema validation.** `tmodel accept` could write a model the app then refused
   to open (a field no container has, say). Now `tmodel propose`, and `tmodel accept`
   under either verdict whenever it changes the model's text, also make the app's checks
   before anything is written (`check_schema`, through the workspace's own
   `validate_example`): the schema of the container CI checks the model's family against
   (ExampleModelProposed for `pv-` and `im-`, ExampleModelCore for `mvp-`, ExampleModel for
   `tv-`), the graph and the risk calculation.
3. **P2, review integrity.** An edit could change what a reviewed assertion claims, and
   its acceptance then stood for a relationship nobody reviewed. Now a proposal may not
   set or unset an assertion's subject, predicate or object: a changed relationship is a
   new assertion, which the sponsor reviews afresh.
4. **P2, workspace coverage.** With an `im-` model in `spec/vectors`, two tests failed:
   their lists of model families had no `im-`. And the app gave an `im-` model the first
   container that fit it, so one with a collection ExampleModelProposed lacks opened as
   ExampleModel, which CI would refuse. Now `im-` models are ExampleModelProposed's family
   in the app (`FAMILY_CONTAINERS`) and in both tests, and the test that starts a project
   from every example changes a description where a model has no attack paths to rate.

One review agent then read the whole module for siblings of these four, with the real
CLI, two processes at once and hand-edited proposals files. What it found is fixed here:

- **`tmodel accept` never checked the rules again.** They were checked only when a
  proposal was made, so a proposal an older engine wrote, or one changed by hand since,
  was accepted as it was: an edit to a reviewed assertion's object, or one that set an
  assertion `accepted` and added a Review in another person's name. Now `tmodel accept`
  checks a proposal against every rule `tmodel propose` checks, on the model as it is
  then, before it accepts it (`check_record`), and refuses one that breaks any, saying to
  reject it instead. A rejection still goes through, so such a proposal can be cleared.
- **A reviewed assertion's other fields could change.** Its name, description, confidence
  or `asserted_by` could be edited (its name to "The CVE does NOT propagate to the
  service", say) while its Review still said accepted. Now an assertion a Review judges
  cannot change at all: as PROC-0002 says, a changed claim is a new assertion, which the
  sponsor reviews afresh, and the old one stays as the record. An assertion no Review
  judges can still be edited, except for its subject, predicate and object.
- **A forced import did not wait for them.** `tmodel import-sbom --force` over a model the
  sponsor was deciding on reported success, and then the decision's write replaced the
  imported model. Now a forced import takes the same lock.
- **A decision could write a core model CI refuses.** CI checks `mvp-` models with
  DL-0021's `check-edges.py`, which refuses `conformance_status` there (a DEC-001b slot);
  neither the graph nor the schema refused it. Now `tmodel propose` and `tmodel accept`
  refuse it too, and a test keeps their list of such slots the same as the script's.
- **A pending proposal that broke the checks was blamed on the next one.** One left
  pending when the proposal it built on was rejected (its assertion asserted by a Party
  only that one added), or one an older engine let through, made every new proposal fail
  with an error that blamed the new one. Now the error says that the proposals already
  pending break the model's checks and that the sponsor decides those first.
- **Wording.** The refusal of an edit to an assertion's relationship said to remove the
  assertion and propose a new one, but a reviewed assertion cannot be removed (its Review
  names it): it now says to propose a new assertion, once for all the fields named. A
  rejection on a model that already fails the app's checks no longer says "as it would
  then be". `tmodel accept`'s docstring names the error an accepted proposal that fails
  the checks raises, and MODEL_WORKSPACE.md names the `im-` family.
- **Windows.** Without `fcntl` the lock does nothing, so the two tests of runs at once
  are skipped there, and the lock's docstring says to run one at a time. No Windows
  installer is provided (README.md).

The agent also found three problems older than this pull request. Two are left as they
were: `tmodel propose` ends in a traceback for an unquoted date in a patch, and
`--declare-sponsor` adds a second sponsor to a model that has one. The third, a traceback
for a mapping in `unset`, is gone with the shape checks below.

The first draft of this section left two more of the agent's findings open, as limits. On
@Clovier's word they are closed too, by three rules (a second review agent, below, showed
the third was needed):

- **What a reviewed claim names could change under it.** An edit to the `catalog_ref` of
  the vulnerability a reviewed assertion names made it another CVE, and the Review stayed.
  Now an object a judged assertion names, as its subject or object, keeps what says which
  thing it is (`IDENTITY_SLOTS`, from the schema's own descriptions of them): its id in an
  outside catalog (`catalog_ref`: a CVE, CWE or CAPEC), a vulnerability's other ids
  (`alias_ids`), a product's or component's instance identity (`identifiers`, ADR-0002)
  and `version`, and the library record a requirement comes from (`source_ref`,
  ADR-0012). The same value set again, or a list in another order, is still allowed.
  Taking such an object away leaves the assertion naming nothing, which the model checks
  already refuse.
- **A reviewed attack path could change under its Review.** An edit to its `steps` kept
  the Review for a path nobody reviewed. Now a path a judged assertion names keeps the
  steps it lists (the list's order may change: as the schema says, a path's order is its
  steps' `precedes`) and the threat it realizes (its `realizes_threat`, which says what
  the judged assertion claims; a third review agent, below, showed it was needed).
- **A Review could come to stand for another route.** The app finds a threat's routes
  backwards from its paths' last steps, through every step that precedes, listed or not,
  and shows each with the review of the listed path it shares most steps with, the first
  in the file on a tie (`engine/paths.py`). So a step put before a reviewed path's steps,
  or before a step its routes pass through, a `precedes` or a `gate` changed, or another
  path for the threat taken away or set on another threat, could each make a route nobody
  reviewed show the review. Now no route the app lists comes to show a Review's verdict
  it did not show before, nor another verdict: the routes of the model as it is and of
  the model the proposal would make are found as the app finds them and compared, each
  as its path, its steps, the `precedes` among them and the verdict it shows. A route can
  still lose the review it shows: a new attack path that lists more of its steps than the
  reviewed path takes it, with that path's review (none yet), so a reviewed route is
  extended with a new path and a new assertion, which the sponsor reviews afresh. When
  the model as it is has routes the app cannot list (a cycle in `precedes` on a threat's
  routes, which the app's checks refuse, so only a hand edit leaves one), a proposal that
  would list them with a verdict is refused until the sponsor fixes the model, as there is
  nothing to compare it with.

The rules compare the model as it is with the model the proposal would make, folded in as
`tmodel accept` folds it, so no way of writing a change gets around them. `tmodel propose`
checks them on the model with and without the proposals already pending, and `tmodel
accept` again on the model as it is then.

A second review agent read the first draft of these rules, with patches and proposals
changed by hand, and found ways around them and refusals with no reason. All are fixed,
above or here:

- The first draft read each edit, not the model it made. A slot both set and unset passed
  with the value set, while `tmodel accept` takes the slot away last, so a CVE could lose
  its `catalog_ref` under its Reviews; and a proposal changed by hand could take a CVE
  away and add it again as another (`tmodel accept` adds first). Now a slot cannot be both
  set and unset, and `tmodel accept` checks ids as `tmodel propose` does: an id already
  there or given twice, an object that is not there, one changed twice.
- It checked only what precedes a reviewed path's listed steps, and their gates, but
  routes pass through steps a path does not list: in `mvp-03`,
  `attack-path:cross-subsystem-chain` lists the fleet API call and the chain into the
  vehicle, while the routes for its threat start at the forged JWTs before them and show
  its review, so a step put before a forged JWT went through. Nor did it see a path that
  had taken a route from a reviewed one taken away. The route rule replaces that check.
- It refused changes that change no route and no identity: a `gate` on a step with one
  step before it, `identifiers` listed in another order, and a new path that lists a step
  before a reviewed path's steps, which its own refusal advised.
- `proposed_by` could be any id in the model, a component's say. It must now be a Party,
  in the model or added by the proposal, in `tmodel accept` too.
- A party or a view that is not a mapping, an id that is a list, or an `unset` that lists
  a list or a mapping, ended in a traceback, and an `unset` that lists a number was
  written. Each is now refused, as is an added object's id, or an assertion's id,
  subject, predicate or object, that is not a string.
- A proposal that builds on a pending one met the route rule only at `tmodel accept`:
  without the steps the pending one adds, the model it would make has no attack graph. It
  is now checked on the model with those pending too.

A third review agent read the rules as they stood then, ran each case through `tmodel
propose` and `tmodel accept` (the first through the CLI too), and found:

- **A reviewer could change kind.** The app counts a review as a person's by its
  reviewer's `party_kind` (an assertion's and a route's verdict in `engine/review.py`, the
  release gate's in `engine/tara_gate.py`), and a proposal could edit any Party: with a
  second person's rejection on the XXE path, that person made an organization turned the
  route from rejected to reviewed and accepted. Now a Party a Review names as its reviewer
  stays, as the kind of Party it is: it cannot be taken away (the model checks refused
  that already, in other words), made another kind, or added under the id when no Party
  had it. The routes are compared with the verdict each shows too, so a verdict changed
  some other way is refused as well.
- **An id a Review names could take something new.** A Review, or a judged assertion,
  that names an id nothing has fails the model checks, but after such a hand edit a
  proposal that added something under the id passed them, and the review came to judge
  what it never saw. Now nothing can be added under such an id.
- **A reviewed path could be set on another threat.** Set on the XXE threat, the IMDS
  path a reviewer asked changes on was listed for its own threat no longer, so its
  `changes_requested` showed on no route. Now a reviewed path keeps its `realizes_threat`
  (above).
- **A traceback the rules brought.** `identifiers` that hold a mapping with keys of two
  types, or a date as a key, ended the comparison in a traceback, in `tmodel accept` and
  in each later `tmodel propose` while such a proposal was pending. Such values are now
  compared without one.
- **A refusal that blamed the proposal.** A proposal to a model that already failed the
  app's checks was refused as if the model it would make were at fault. It now says the
  model as it is fails them and the sponsor fixes it first, and so does `tmodel accept`
  (found with it).
- **Words that said more than the code did.** That a route keeps the review it shows
  (a new path that lists more of its steps takes it, as above), that the app's checks
  refuse any change that makes a cycle (they refuse one on a threat's routes; a cycle no
  threat's routes reach is accepted by them, older than this pull request), and that a
  route a new path lists takes its review (only when the new path lists more of it than
  the reviewed one; on a tie, the path first in the file keeps it). The words above now
  say what the code does.

Left as limits:

- A Review still stands when the words of what it names change, or its other links: a
  step's description, say, a threat's target or violated property, or the name of a
  Party (the second agent renamed `mvp-18`'s chip vendor under an accepted
  `manufactured_by` Review). The schema gives none of those as what says which thing it
  is, and refining them is how a model is built; the sponsor sees each such edit in the
  proposal they decide.
- A route can lose the review it shows, as above. Taking the new path away again would
  give the route back to the reviewed path's review, which is refused: the rule cannot
  tell that route from one the review never stood for. The sponsor does it.
- Without `fcntl` (Windows) proposals and decisions are not serialized (above); on a
  volume that cannot lock a folder, both refuse.
- Older than this pull request (the same on `d883408`), found by the third agent and not
  changed here: a proposals file changed by hand into other shapes (`objects` as a list,
  an edit with no id, and others) still ends `tmodel propose` in a traceback, and a record
  that is not a mapping ends `tmodel accept` in one; a mapping with keys of two types in a
  patch ends `tmodel propose` in one, as an unquoted date does; and of two pending
  proposals with the same id, `tmodel accept` applies the first, takes both out of the
  proposals file and logs one decision.

How it was checked: each of the 13 test cases added for kriishnaa-18's four findings
fails on `d883408`, run in a copy of it: a proposal and a decision lost when two ran at
once; no refusal for a proposal or a decision the app would refuse, nor for an edit to a
reviewed assertion's subject, predicate or object (the edit that unsets its object was
refused there, for another reason); an `im-` model given `environments`, and one opened
as ExampleModel; and a rejection that added the sponsor's Party to a model the app would
refuse. The two that wait too long fail because `d883408` has no lock, and, run without
that check, because nothing waited. Of the 13 added for the agent's findings, 12 fail on
`d883408`: each of four proposals broken by hand accepted as it was, each of four edits
to a reviewed assertion's other fields made, the new proposal blamed, `conformance_status`
taken, the forced import not waiting (run without the check that `d883408` has no lock),
and the check of CI's list, since `d883408` has none; the thirteenth, an assertion no
Review judges edited, passes there, as it should. Each part of the second round's fixes
was also broken on purpose in a copy, one at a time (nine parts, the wording included),
and each break failed the tests written for it. Of the 36 test cases added for the
rules that closed the two limits, 34 fail on `d883408` and on the first draft of this
section, run in a copy of each. The two that pass there should: a CWE a judged assertion
names taken away, which the model checks refuse, and the edits that stay allowed (a step's
words, a step after the path's last one, the steps listed in another order, a `gate` on a
step with one step before it, a restated `catalog_ref`, a named component's
`identifiers` in another order, and those of a component no judged assertion names). On
the first draft of the rules, 25 fail: 12 on the ways around them and the tracebacks
(each change taken, written or ending in a traceback), three on its refusals with no
reason, eight it refused too but in other words (the refusals now name the route), and
two that call the new comparison directly. Of the 16 test cases added for the third
agent's findings, 15 fail on the draft it read, run in a copy: the change taken, a
traceback, or the old words (a reviewer taken away was refused there already, by the
model checks, in other words); the sixteenth, a route that loses its verdict and a threat
that loses its routes, passes there, as it should. All 16 fail on `d883408`, which has
none of these rules. Each of 35 parts of the rules (the first draft's 22, four of them
rewritten for the code as it is now, and 13 new) was broken on purpose in a copy, one at
a time, and each break failed a test. The third agent's own cases, run again on the
rules as they are now: each of its findings is refused, without a traceback, and what it
found allowed (a realistic proposal of each kind, the advice a refusal gives, an SDL
model's, an imported model's) still is. Main's AI path flow
(`to_patch`, with answers built from each model's own components and weaknesses) still
passes `tmodel propose` on all ten example threat models, six of them with Reviews. The
engine suite also passes with an `im-` model `tmodel import-sbom` made in `spec/vectors`,
and merged with main and with #309; and `ruff check`, `ruff format --check` (0.17.6),
`bin/validate-archdoc` and `git diff --check` pass.

## kriishnaa-18's re-review of `8cf6495` (2026-12-04)

kriishnaa-18 found the schema validation, review integrity, imported workspace coverage
and concurrent decision fixes passed, with the integrated application workflow and the
packaged macOS checks, and one P1 left:

1. **P1, a forced import over an acceptance.** `tmodel import-sbom --force` that waited
   for `tmodel accept` on the model's folder then wrote over the change just accepted,
   while the decision log still recorded the acceptance, and both commands reported
   success. The import built its model before it took the lock and, once it held it,
   replaced whatever was there. Now the import notes the files it is to replace, the
   model and the report, as they are when it starts (nothing, a link as written, or a
   file's SHA-256) and, holding the lock, compares: a file that changed meanwhile (by a
   decision the import waited for, another import or an edit; taken away, put where
   there was none, or a link pointed elsewhere) is not replaced, and the import refuses,
   writing nothing. A file the import cannot read is compared by its size and time
   instead, so `--force` still replaces it when nothing changes, as before. `tmodel
   import-sbom --help` and the module's docstring say so.

The lock's timeout was the only case tested. The handoff now is too: with a real `tmodel
accept` (an acceptance makes the waiting import refuse; a rejection, which leaves the
model alone, lets it write), with a bare holder of the lock (no change, an edit of the
same size, the model taken away, a file put there, a link pointed at a copy with the same
text, a link whose file a decision edited), and with an edit saved while the import
builds the new model.

## The review of the re-review fix (2026-12-04)

One review agent read the fix and swept `import_sbom.py`, `propose.py` and `accept.py`
for its siblings, with two real CLI processes: a slowed `tmodel accept`, and a forced
import started meanwhile. On `8cf6495` both report success and the model loses the
accepted edit; with the fix the import refuses, and the model keeps it (run again for
this section, as was a slowed `tmodel propose`, which the import waits for and then
writes after, as a proposal leaves the model alone). It found no P1 or P2, and these:

1. **A decision that did not finish.** `tmodel propose` and `tmodel accept` stop while a
   decision that did not finish has left its working files beside the model, its
   proposals or its decision log (a copy there may hold a file's only earlier text), but
   a forced import went ahead (on `8cf6495` too); the sponsor, doing as `tmodel accept`
   then advises, would put the old text back over the import. Now a forced import stops
   too, under the lock, with the same advice.
2. **The report.** `--help` said the model or the report is replaced only as it was when
   the import started, but only the model was compared: a report edited meanwhile was
   replaced. Now the report is compared too.
3. **Words that said more than the code.** The module's docstring gave the comparison
   with no exception, and `model_lock`'s said each command holds the lock from its first
   read of a model, which a forced import no longer does, by design: it notes the files
   before it builds. Both now say what the code does, and the limit below names an
   import without `--force` as well as an editor.
4. **Parts without a test.** Five ways of breaking `_as_found` failed no test. Two
   matter and have tests now: a link is compared as written (pointed at a copy with the
   same text, it is refused; with its file edited by a decision, the link is replaced and
   the file kept), and a file the import cannot read is compared by its size and time
   (touched while the import runs, it is refused). Three guards stay untested: something
   other than a file or a link at the path, a path whose details cannot be read, and the
   open that does not wait on a FIFO. The test of a file the import cannot read is now
   skipped on Windows and as root, as its sibling is.
5. **Wording.** The refusal blamed "a decision it waited for, or an edit" when another
   forced import had changed the file; it names another import now.

Left as it was: `tmodel accept` checks the git branch before it takes the lock, as on
main, so a checkout of `main` in the up to 10 seconds it may now wait for the lock would
have the decision written there (found by reading only).

Left as a limit: an editor, or an import without `--force`, takes no lock, so a change
saved in the instant between the import's comparison and its write is still replaced.
`tmodel propose`, `tmodel accept` and another forced import cannot land there: they wait
for the lock the import holds.

How it was checked: of the 15 test cases added, 10 fail on `8cf6495`, run in a copy of
it, each because the import wrote over the change or went ahead past a decision's working
files. The other five pass there, as they should: a handoff where nothing changed (after
a rejection, and from a bare holder), a link whose file was edited, and a file the import
cannot read or a report, left alone, each replaced as before. On the fix's first draft,
three fail: an edited report, and a decision's working files beside the model or its log.
Each of 14 parts of the fix was broken on purpose in a copy, one at a time, and each break
failed a test. The engine suite, `ruff check`, `ruff format --check` (0.17.6),
`bin/validate-archdoc` and `git diff --check` pass.

## What a human accepted

- @Clovier, 2026-11-27: chose the `im-` prefix ("im- prefix (Recommended)", over `sbom-` and over
  a marker in the file) and asked for the label to be built; the wording and code are Claude
  Code's draft until the pull request review accepts them.
- @Clovier, 2026-11-29: "[kriishnaa-18] also reviewed 292, and 293, could you check those fixes". The
  review changes above are Claude Code's draft until the pull request review accepts them.
- @Clovier, 2026-11-29: "do 303 first, them 307, then 293", after kriishnaa-18's second review.
  Claude Code's draft until the pull request review accepts it.
- @Clovier, 2026-12-01: "check where i stand, review what needs to be reviewed, then apply the
  fixes, commit, push and open pr", after kriishnaa-18's third review. Claude Code's draft
  until the pull request review accepts it.
- @Clovier, 2026-12-03: "fix 293", after kriishnaa-18's fourth review. Claude Code's draft
  until the pull request review accepts it.
- @Clovier, 2026-12-03: "fix 309, After fix 293", after kriishnaa-18's fifth review.
  Claude Code's draft until the pull request review accepts it.
- @Clovier, 2026-12-03: "fix 293", choosing to close the two limits the first draft of the
  fifth review's section left open. Claude Code's draft until the pull request review
  accepts it.
- @Clovier, 2026-12-04: "yes fix both", after kriishnaa-18's re-review of `8cf6495`.
  Claude Code's draft until the pull request review accepts it.
