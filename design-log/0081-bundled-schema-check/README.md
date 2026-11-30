---
schema: "archdoc/v1"
id: DL-0081
title: "The schema check on every project save, without LinkML (#288)"
type: process
status: draft
version: "0.2.0"
date: "2026-11-27"
updated: "2026-11-29"
record: DL-0081
human_owner: Maimcghee
bears_on: [ADR-0004, R-018]
defers_to: ARCH-0001
---

# Question and scope

#288 asks the workspace to "validate the resulting model against the existing schema
before committing". DL-0075 (#298) runs that check with LinkML, which the packaged app
does not have. There, a save gets the engine's own checks only. This change makes the
schema check run in the packaged app too, and changes nothing else in DL-0075's design.

No `DEC-*` is decided here.

# What a save let through without LinkML

The 51 broken models below went through `save_version` on #298 (`9feec0a`) with
`schema_check=False`, as the packaged app runs it, and through `linkml-validate` 1.12.1
(`spec/schema/requirements.txt`).

- They are copies of `pv-01`, `mvp-02` and `tv-software-auth-service`, each unchanged and
  with up to 16 kinds of breakage.
- The breakages include unknown collections and fields, bad enums, missing or null ids,
  lists and scalars swapped, objects for references, nested `ImpactVector` errors, and
  Reviews added.
- **8 were saved as `v002` although `linkml-validate` rejects them:**
  - an unknown field in a record (`attack_paths[0].colour`), in all three models;
  - a number for an enum (`parties[0].party_kind: 3`), in all three;
  - a Review with no `reviews` or `reviewer` and the status `maybe`, in `pv-01` and `mvp-02`.
- The engine's own checks caught the rest. Three Reviews that LinkML accepts were refused
  because their reviewer does not exist; LinkML does not check that references resolve.

# What was built

- **`engine/schema_check.py`** checks a document against a container's LinkML YAML with
  no LinkML. It reads the same container files and the object model they import, and
  applies the part of LinkML those files use, as `linkml-validate` 1.12.1 does. That
  tool validates against the JSON Schema LinkML generates for the container, so the rules
  are that schema's:
  - every class is closed: an unknown field is an error;
  - a slot is the closest class's attribute, or else the schema slot, with every
    ancestor's `slot_usage` applied from the root class down (LinkML's induced slot);
  - a class range is inlined if the slot says so (`inlined` or `inlined_as_list`) or the
    class has no identifier. An inlined value may be any concrete subclass, so a
    GovernedView fits where a View is expected. Otherwise the value is the identifier,
    of the identifier's type, and whether it resolves is the engine's check;
  - `any_of` takes one of its ranges, and a range other than the default must hold too;
  - `integer` takes a whole-number float (`1.0`), as JSON Schema does;
  - `date` is text `YYYY-MM-DD` naming a real day (jsonschema's `date` format), and
    `datetime` is RFC 3339 text with an offset (rfc3339-validator, which jsonschema runs
    on the upper-cased text, so `t` and `z` pass). An unquoted YAML date or date-time is
    not text, so neither passes; the message says to quote it.
- A schema that uses any other LinkML feature raises `SchemaError` when it loads, so a
  schema change cannot quietly weaken the check. So does a schema that is empty, not a
  mapping or unreadable, a flag that is not true or false, `any_of` with keys other than
  `range`, a multivalued inlined class with an identifier and no `inlined_as_list`
  (LinkML then expects a dictionary keyed by id), and a container without
  `default_range: string`.
- **`ProjectWorkspace`** loads the four containers when it starts. Where it does not use
  LinkML (`schema_check=False`, or None without LinkML), it runs this check at DL-0075's
  step 3. If the schema cannot be loaded, the engine does not start with project
  folders on. `schema_validation` in `GET /workspace/models` is now always true.
- **`bin/build-engine`** bundles `spec/schema/tmodel-object-model.linkml.yaml` beside
  the containers, which import it from `../schema/`. Its new smoke step starts the built
  engine with `--projects` and fails the build if project folders do not start.
- **`spec/schema/compare_schema_check.py`**, a new step in the schema workflow, compares
  the two checks on every run, with LinkML configured as the workspace runs it:
  - `engine/tests/fixtures/schema-check-cases.yaml`: 12 small schemas, with 31
    documents, for the features above that today's containers do not use. LinkML and the
    engine must both give each document's recorded verdict;
  - edited copies of every example: each field of one object per collection, and of a
    bare object, set to each of 54 probe values (wrong types, dates and times written
    many ways) and to the field's enum values, removed, or joined by an unknown field or
    a subclass's field. The fields come from LinkML's SchemaView, not from the code under
    test.
- With LinkML, nothing changes: LinkML runs, as in DL-0075.

# @Clovier's review of `8cb60a4`

@Clovier compared `8cb60a4` with LinkML 1.12.1 on about 92,000 edited copies of the
examples and requested changes. Each point and what changed:

1. **Dates and times** were checked with `fromisoformat`, which is too lenient:
   `asserted_at: "2026-11-27"`, `"2026-11-27T10:00:00"` and an unquoted
   `2025-02-12 16:12:07` passed, and lower-case `t`/`z` was refused. They now follow the
   two format checks above. `test_dates_and_datetimes` expected an unquoted date to pass;
   its replacements expect a refusal.
2. **Subclasses:** a view with `owner` was refused. An inlined value may now be any
   concrete subclass of the range.
3. **Whole-number floats:** `gates[0].order: 1.0` was refused. It now passes.
4. **Features not used today**, which were read wrongly or ignored: keys inside `any_of`,
   `inlined_as_list` (it now implies `inlined`), the dictionary form of inlined lists,
   and a parent's `slot_usage` when a subclass lists the slot again. The rewrite of
   induced slots also fixes two cases the review did not name: the identifier is any slot
   marked `identifier`, not one named `id`, and a class with no identifier is inlined even
   with `inlined: false`. An empty or non-mapping object model now raises `SchemaError`
   instead of crashing.
5. **This record and `engine/MODEL_WORKSPACE.md`** said the checks agree on 51 cases;
   they now give the comparison above. LinkML does generate a JSON Schema per container,
   so the rejected option below is corrected.
6. **CI** installed no LinkML beside the engine's tests, so nothing compared the two
   checks. The schema workflow, which installs LinkML, now runs the comparison.

# Rejected

- **Bundling LinkML.** It is too large for the packaged app.
- **Bundling `jsonschema` with the JSON Schema LinkML generates per container** (what
  `linkml-validate` runs). That gives LinkML's verdict by construction. Its cost is
  `jsonschema` and what it needs (`referencing`, `jsonschema-specifications`, `attrs`,
  the compiled `rpds-py`, and `rfc3339-validator` for date-times) in an engine whose
  runtime dependencies are `pyyaml` and `pyoxigraph`, and four generated schemas to keep
  current. With the comparison in CI, a difference between this checker and LinkML fails
  the build instead.
- **Running both checks when LinkML is present.** They agree on every case the
  comparison runs, so the second adds time and a second set of messages for no gain.
- **Leaving the gap as a known limit.** The packaged app is where people edit models, so
  that is where #288's check has to hold.

# Validation

- **The comparison** (`compare_schema_check.py`, LinkML 1.12.1): 0 disagreements on the
  31 fixture documents and on 138,889 edited copies of the examples. On `8cb60a4`'s
  checker, the same script finds 16 and 2,085, covering the three findings above.
- **The 51 cases** from #298: 0 are saved while `linkml-validate` rejects them.
- **Every bundled example** fits its container.
- **The packaged engine**, built with `bin/build-engine` on macOS arm64:
  - the build and its smoke steps pass;
  - `POST /workspace/host/open-file` on the built binary opens `pv-01`, and refuses it
    with 422 and `Schema check (ExampleModelProposed): ...` with `colour` on an attack
    path, `party_kind: 3`, or an `asserted_at` with no offset or unquoted;
  - it opens `pv-01` with a lower-case `t`/`z` in `asserted_at`, and
    `tv-software-auth-service` with `order: 1.0` or a view with `owner`.
- **#268's importer:** its output for the alpine fixture opens under the check and saves.
- **Tests:**
  - `test_schema_check.py` covers the checker, the fixture cases, and the schemas it
    refuses to load;
  - `test_model_workspace.py` adds the three kinds of breakage from #298, a bundle
    without the object model failing at start, and `bin/build-engine` bundling it;
  - two of DL-0075's invalid-document cases (a bad gate and a bad feasibility) are now
    caught by the schema check, so their `field` names the field, not `model`;
  - `contract.json` changes only in `schema_validation`.
- **Results**, merged with `main` at `87dfb44`:
  - the whole engine suite on Python 3.13 without LinkML: 1,601 passed, 16 skipped;
  - with LinkML 1.12.1: 1,604 passed, 13 skipped;
  - on Python 3.11: 1,601 passed, 16 skipped;
  - `ruff check` and `ruff format --check` are clean.

# Human accepted / rejected

- @Maimcghee had this built for #288 while @Clovier's #298 was not yet pushed, then moved
  it onto #298 as a follow-up. @Clovier's DL-0075 design is unchanged.
- @Clovier reviewed `8cb60a4` on 2026-11-28 and requested the changes above. No human
  has reviewed this version yet.
