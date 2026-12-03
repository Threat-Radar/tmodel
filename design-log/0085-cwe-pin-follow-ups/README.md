---
schema: "archdoc/v1"
id: DL-0085
title: "CWE pin follow-ups: a newer release linked from either record, and the decision list and ADR-0014 brought up to date (#279)"
type: process
status: draft
version: "0.3.1"
date: "2026-11-29"
updated: "2026-12-01"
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
- `CONTRIBUTING.md`: the build downloads the CAPEC release too, and the two catalog variables
  replace those two downloads only: the build still needs the network for its Python packages.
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

- A record that names more than the release before it in `supersedes` is refused. Until
  this round that held only when the extra release was also ahead on the line, as a fork;
  one behind `cwe` was accepted. Other library records may supersede several
  (`omb-m-26-05` supersedes two memos); a CWE release may not.
- A record of the CWE line is known by its pinned file's name, MITRE's `cwec_vX.Y` (or
  `cwec_vX.Y.Z` for a patch release), not by its URL's host, so the test library's `cwec_v4.20-sample.xml` is one and CAPEC's
  `capec_v3.9.xml` is not. A CWE release pinned under another file name would not be.
- The two limits this entry first listed (a removed middle release, and a newer record
  that fails to load in a non-strict library) are now refused (kriishnaa-18's review, below).

## How it was checked

- `tests/test_load_cwe.py`: 83 passed, 1 skipped (the whole-release test, which needs
  `TMODEL_CWE_FULL`). Of the first round's eight new tests, seven fail on main's
  `served_record`, and the eighth (a link on both records) passes on both and guards against
  reading it as a fork; of the twelve cases added after kriishnaa-18's review, ten fail on
  `667675b`.
  The pinned library still serves `cwe-4-21`, which names `cwe` in `supersedes`; `cwe`
  names nothing in `superseded_by`.
- The engine suite: 1490 passed, 16 skipped. The two store test files need pyoxigraph,
  which this Python lacks, so they did not run. This change and #308 merged together (with
  `git merge-file`) pass the CWE and local weakness tests: 249, with both of MITRE's files.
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

## kriishnaa-18's review of `667675b` (2026-11-29)

kriishnaa-18 found the first round's fixes resolved (links read from either record, the
CAPEC wording, the two DEC-008 lines agreeing; 13 hosted checks and 1,527 engine tests
passing, and both merge orders with #308 giving the same tree) and asked for two more:

1. **No silent fallback.** A newer CWE record that is malformed, or not joined to the line,
   left the runtime or the build serving 4.20 without a word; this entry had only listed
   those as limits. Now `served_record` refuses a library some of whose records failed to
   load (the engine reads the library without strict checks, so a newer release could be
   one of them), and a record of a CWE List file that no link joins to the `cwe` line,
   older and newer releases alike (`_line`). An older release linked behind `cwe`, and a
   record about one weakness (as the library's `cwe-1426-genai-output-validation` is), are
   not strays.
2. **Both ends of every link.** The line could pass through a record of another catalog
   (CAPEC's, say), or accept a newer record that names another record as the one it
   supersedes. Now each record the line moves to must pin a CWE List file (`pins_a_release`,
   by the file's name, `cwec_vX.Y`), and a newer record that writes `supersedes` must name
   the record the line comes from.

A review of these fixes found that the first draft still fell back in silence, and refused
too much. A newer release linked the wrong way (written as the one `cwe` supersedes), or
hanging off a release behind `cwe`, was joined to the line but never served, so 4.20 or
4.21 was served in its place: `served_record` now also refuses a record of a newer CWE List
file than the one the line leads to (`release_version`, from the file's name), whichever way
its links point. And refusing any library with records that failed to load would have taken
the Weaknesses tab down for the library's own main, which has six records whose title is
empty: now only a record that failed and could be a release (its file names a `cwec_vX.Y`
file, or cannot be read) is refused. `_line` is worked out once per call, not once per
record.

Twelve test cases cover these. Ten fail on `667675b`; two hold that records which are not
releases (a weakness record, an older release behind `cwe`, a broken record that names no
CWE List file) are not refused. Her non-blocking note is in `CONTRIBUTING.md`: the
catalog variables replace the two catalog downloads only, and the build still installs its
Python packages. ADR-0014's line on #279 now says what the engine refuses.

## kriishnaa-18's re-review of `905948d` (2026-11-30)

kriishnaa-18 found the silent fallbacks resolved and the documentation right (13 hosted
checks, 1,534 engine tests, eight packaging tests, and 388 tests with #308 merged in), and
one more:

1. **Only the expected predecessor was checked.** A newer record that names the record
   before it passed whatever else it named: `supersedes: [cwe, capec]` was accepted, and so
   was one naming a record the library does not hold. Now, once the line is walked, every
   record it moves to must supersede exactly the record before it, read from both sides of
   the link: nothing else in its own `supersedes`, held or not, and no other record's
   `superseded_by` naming it. The record the line starts from, `cwe`, may supersede only
   CWE List records the library holds (older releases), whichever side writes the link.
   The check runs after the walk and the two checks that follow it, so a loop and a newer
   release left behind keep their own messages.

A reviewer pass over the whole line found more, all fixed here:

- **Behind `cwe` only the first link was checked.** `cwe-4-19` superseded by `cwe` and by a
  record the library does not hold served `cwe` without a word, and so did a fork or a
  second successor further back. The line behind `cwe` is now walked backward as it is
  walked forward: each record supersedes at most one, a CWE List record the library holds,
  which nothing else supersedes, read from both sides of each link.
- **A patch release read as the release it patches.** `release_version` read only two
  numbers, so `cwec_v4.20.1.xml.zip` was 4.20, no newer than `cwe`'s 4.20: linked behind
  `cwe`, it was never served, and a line 4.20, 4.21.1, 4.21 served 4.21. It now keeps every
  number, (4, 20, 1), as #308's review asks of release discovery. This was in `905948d`
  already.
- **A URL that cannot be parsed** (an unclosed `[` in the host) raised `ValueError` from
  `urlparse` on any record, which the Weaknesses tab answered as a bad request; such a
  record pins no release now. Also in `905948d`.
- **Messages:** a link written on another record names that record ("capec says it is
  superseded by cwe"), and the links ahead of `cwe` are checked before those behind it,
  so a wrong link on a newer release is named where it is written.

Twenty-four test cases cover this round, and nineteen fail on `905948d`: a newer record
that also supersedes CAPEC's record, one the library does not hold, or the release behind
`cwe`; a record of CAPEC or an older release whose `superseded_by` names the next release;
`cwe` superseding CAPEC's record (written on either side) or one the library does not hold;
the same mistake two releases on; five mistakes behind `cwe` (a missing successor, a second
successor at the first and the second release back, a fork, CAPEC's record); a patch
release behind `cwe` and one ahead of the release served; a 4.19.1 file read as (4, 19, 1);
and a URL that cannot be parsed. The other five hold on both: a chain behind `cwe` linked
from both sides is served, and four file names `release_version` reads the same as before.
The library this branch pins is unchanged by the checks: its only CWE link is `cwe-4-21`
superseding `cwe`. `tests/test_load_cwe.py`: 107 passed, 1 skipped (the whole-release test,
which needs `TMODEL_CWE_FULL`). The engine suite with Python 3.13 and no pyoxigraph: 1514
passed, 16 skipped, with the two store test files failing for want of pyoxigraph as before.
`ruff check` and `ruff format --check` with ruff 0.17.6.

## kriishnaa-18's re-review of `b6c079a` (2026-12-02)

kriishnaa-18 found the predecessor, relationship and documentation findings resolved, and
one more: a release record whose URL `urlparse` cannot read but which names a CWE List file
(`https://[bad/data/xml/cwec_v4.22.xml.zip`) was passed over as no release, so 4.21 was
served without a word, whether the record was linked to the line or not. `release_version`
now refuses such a record, naming it, so the engine and the build stop with that reason. A
record whose URL cannot be read and names no CWE List file is still no release, as before.
Two test cases (the record linked to the line, and not) fail on `b6c079a`; the unreadable
URL that names no release still passes on both. `tests/test_load_cwe.py`: 109 passed, 1
skipped.

## What a human accepted

- Clovier, 2026-11-29: "yes start on those" (#279, with ADR-0014's CAPEC line). The code
  and the wording are Claude Code's draft until the pull request review accepts them.
- Clovier, 2026-11-29: "do 303 first, them 307, then 293", after kriishnaa-18's review of
  `667675b`. Also Claude Code's draft until the review accepts it.
- Clovier, 2026-12-01: "check where i stand, review what needs to be reviewed, then apply
  the fixes, commit, push and open pr", after kriishnaa-18's re-review of `905948d`. Also
  Claude Code's draft until the review accepts it.
- Clovier, 2026-12-01: "commit and push 307", after kriishnaa-18's re-review of `b6c079a`.
  Also Claude Code's draft until the review accepts it.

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
