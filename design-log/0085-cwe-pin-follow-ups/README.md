---
schema: "archdoc/v1"
id: DL-0085
title: "CWE pin follow-ups: a newer release linked from either record, and the decision list and ADR-0014 brought up to date (#279)"
type: process
status: draft
version: "0.1.0"
date: "2026-11-29"
updated: "2026-11-29"
record: DL-0085
human_owner: Clovier
bears_on: [DEC-008]
defers_to: ARCH-0001
---

# DL-0085: CWE pin follow-ups (#279)

DL-0084 is #305's, so this entry is DL-0085.

## Question asked

#279 holds two fixes that the reviews of #261 and #262 asked for. They were kept out of
those pull requests so their approvals stood, and both merged on 2026-11-28.

- From #261's review: `project/DECISIONS-0001.md` listed DEC-008 under "Still open" as
  "leaning cached mirror per A-043", while its table row says "proposed → ADR-0014".
- From #262's review: the engine's `served_record` found a newer CWE release only through
  `supersedes`, written on the newer record. A library record can also say
  `superseded_by`, written on the older record, and a release linked only that way was
  never served: the app would have kept the older release without a word.

Three statements about CAPEC that #304 made out of date come along: ADR-0014's "CAPEC is
not bundled yet" (DL-0083's follow-up); the CAPEC section of the app's third-party
notices, which said the engine does not carry the release (the "CAPEC notice update"
kriishnaa-18's approving review of #304 left as a documentation follow-up); and
`CONTRIBUTING.md`, which said the build downloads only the CWE release.

## What was produced

- `engine/engine/load/cwe.py`: `served_record` takes the next release from both sides of
  the link: the records whose `supersedes` names the current one, and the records the
  current one's `superseded_by` names. A link written on both records names one release.
  The fork and loop checks apply across both kinds of link at every step of the line, and
  a `superseded_by` that names a record the library does not hold, or could not read, is
  refused. `bin/build-engine` chooses the CWE release it bundles with this function, so the
  build and the engine follow the same line.
- `engine/tests/test_load_cwe.py`: eight tests. A release linked only from the older
  record is served (the issue's test); a link written on both records is one release, not a
  fork; a line linked each way by turns is followed to its end; two releases named from
  either side are a fork; a loop back to `cwe` through either link is refused, and so is a
  loop further along that leaves `cwe` behind; a newer release the library does not hold is
  refused at `cwe`, named once although it is listed twice, and further along the line.
- `project/DECISIONS-0001.md` (0.1.11): the "Still open" line of the 2026-10-08 sweep says
  DEC-008 is proposed → ADR-0014 and points to the Catalogs note, so the register's two
  DEC-008 lines agree.
- `spec/ADR-0014-cached-pinned-catalogs.md` (0.3.1): Status, Consequences, Implementation
  status (now dated 2026-11-29) and Validation say what has merged since 2026-11-25: CWE
  4.21 (#262), CAPEC bundled in the app (#304) and the CWE 4.20 lossless check (#249).
  Context no longer quotes the register's old line as current. Validation records the
  CAPEC checks: #304's build and smoke steps, kriishnaa-18's check of the native app in her
  review of #304, and Clovier's of the latest-main build.
- `apps/desktop/THIRD_PARTY_NOTICES.md`: the CAPEC section says what the CWE section says,
  that the app's engine carries the release. MITRE's copyright designation and license
  were already there; only the description changes.
- `CONTRIBUTING.md`: the build downloads the CWE and CAPEC releases the library pins, so
  building offline needs both `TMODEL_CWE_CATALOG` and `TMODEL_CAPEC_CATALOG`.
- `design-log/0083-packaged-capec/README.md` (0.1.1): its ADR-0014 follow-up points here.

## Choices

- **A newer record the library does not hold is refused, not skipped.** The library's CI
  refuses a relation to a record it does not hold (`bin/reindex`, its "no dangling
  relations" step), but the engine can be given a library that never passed that check: a
  pin to a commit off the library's main, or `$TMODEL_LIBRARY` naming a working checkout.
  The engine's own loader checks neither a relation's name nor its target. Skipping the
  link would serve the older release while the library says a newer one replaces it, which
  is what #279 asks to stop. Refusing it shows up where people look: the engine answers
  that the CWE catalog is unavailable, giving this reason (`core._served_catalog`), and
  `bin/build-engine` stops with it, so the desktop CI job fails on a pull request that
  brings such a library. The engine CI job checks out without the submodule, so the
  pinned-library test runs only where the library is checked out.
- **One set from both links.** A link written on both records names the same release once,
  so it is not a fork. Two different releases, one named from each side, still are.
- **The old line was corrected where it is.** The "Still open" line sits in the 2026-10-08
  sweep paragraph, and #261's review asked for it to agree with the table row. It now says
  DEC-008 is proposed and points to the Catalogs note, which says when and how, instead of
  reading as current.

## Limits

- A newer record whose `supersedes` names a record the library no longer holds (a removed
  middle release) cannot be reached from `cwe`. The library's CI refuses such a library (a
  dangling relation), and ADR-0014 keeps every earlier release's record (Decision 3); the
  engine does not check it.
- The engine reads the library without strict checks (`core._served_library`), which
  matters for a `$TMODEL_LIBRARY` checkout. There, a newer CWE record that fails to load is
  left out and listed among the library's problems. If only its own `supersedes` links it,
  the older release is served; if the older record's `superseded_by` names it, the engine
  refuses, saying the library "does not hold or could not read" it. The build loads the
  library strictly and stops on such a record, so a shipped app cannot reach this.
- A record that names every older release in `supersedes` reads as a fork and is refused,
  as it was before: the line expects each release to name the one before it.

## How it was checked

- `tests/test_load_cwe.py`: 71 passed, 1 skipped (the whole-release test, which needs
  `TMODEL_CWE_FULL`). Seven of the eight new tests fail on main's `served_record`; the
  eighth (a link on both records) passes on both and guards against reading it as a fork.
  The pinned library still serves `cwe-4-21`, which names `cwe` in `supersedes`; `cwe`
  names nothing in `superseded_by`.
- The engine suite: 1478 passed, 16 skipped. The two store test files need pyoxigraph,
  which this Python lacks, so they did not run.
- `ruff check` and `ruff format --check` with ruff 0.17.6, the version CI runs, on both
  Python files.
- Each statement ADR-0014 now makes was checked against main at `c668325` and on GitHub:
  the merge dates of #262, #304 and #249; `bin/build-engine`'s CAPEC step, which stops on a
  file whose SHA-256 differs from the pin, and its smoke step, `attack-patterns --limit 1`
  under `env -i`; kriishnaa-18's approving review of #304 (2026-11-28); and the docstring
  #304 changed in `engine/engine/load/capec.py`.
- Clovier opened the latest-main build (`ec3a9ca`) on 2026-11-29: the Library tab's CAPEC
  Attack Patterns view lists 615 attack patterns, with MITRE's notice.

## Review changes (2026-11-29)

One reviewer agent read the change before it went up. It tried 25 library shapes against
`served_record`, which always ended and raised only `CweError`, and found these, all
fixed here: kriishnaa-18's review of #304 had already checked the Attack Patterns tab by
hand and asked for the notices fix; the library's CI does catch dangling relations; the
engine CI job does not run the pinned-library test; two shapes the tests missed (a loop
that leaves `cwe` behind, and a missing record further along); `CONTRIBUTING.md`; a date
the register's line should not have had; a repeated id in the refusal; and this entry's
missing sections.

## What a human accepted

- Clovier, 2026-11-29: "yes start on those" (#279, with ADR-0014's CAPEC line). The code
  and the wording are Claude Code's draft until the pull request review accepts them.

## What was rejected, and why

- **Skipping a `superseded_by` link to a missing record.** It was the first draft. It kept
  the app working but served the older release in silence; see Choices.
- **Following only `superseded_by`.** The library's one newer CWE record so far,
  `cwe-4-21` (library#52), is linked by `supersedes` on itself, so that link has to keep
  working.

## Follow-ups

- CAPEC follows no release line: the engine and `bin/build-engine` read the library's
  `capec` record itself (`core.py`, the build's CAPEC step), so a newer CAPEC release added
  as a record that supersedes `capec` would not be served. When one arrives, CAPEC needs
  the line `served_record` follows for CWE.

## Gate

`bin/validate-archdoc` clean. The engine tests, `ruff check` and `ruff format --check`
pass on the files this change touches.
