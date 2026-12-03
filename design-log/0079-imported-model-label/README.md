---
schema: "archdoc/v1"
id: DL-0079
title: "Imported models: their own kind and label, by the im- prefix (#281)"
type: process
status: draft
version: "0.5.0"
date: "2026-11-27"
updated: "2026-12-03"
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
