---
schema: "archdoc/v1"
id: DL-0079
title: "Imported models: their own kind and label, by the im- prefix (#281)"
type: process
status: draft
version: "0.3.0"
date: "2026-11-27"
updated: "2026-11-29"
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

## What a human accepted

- @Clovier, 2026-11-27: chose the `im-` prefix ("im- prefix (Recommended)", over `sbom-` and over
  a marker in the file) and asked for the label to be built; the wording and code are Claude
  Code's draft until the pull request review accepts them.
- @Clovier, 2026-11-29: "[kriishnaa-18] also reviewed 292, and 293, could you check those fixes". The
  review changes above are Claude Code's draft until the pull request review accepts them.
- @Clovier, 2026-11-29: "do 303 first, them 307, then 293", after kriishnaa-18's second review.
  Claude Code's draft until the pull request review accepts it.
