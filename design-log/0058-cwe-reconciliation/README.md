---
schema: "archdoc/v1"
id: DL-0058
title: "CWE import reconciliation: the file read twice, every loss named, and a CI check on MITRE's release (#146, #61)"
type: process
status: draft
version: "0.3.1"
date: "2026-11-15"
updated: "2026-12-02"
record: DL-0058
bears_on: [DEC-008]
defers_to: ARCH-0001
---

# DL-0058: the CWE import's reconciliation

AI-assisted design record (per `CLAUDE.md`). Student: @Clovier, the Data lane owner, working with Claude Code.

## Question asked

- **#146** (part of #61) is PLAN-0002 §5's acceptance test for the CWE import. A reconciliation report must show that the imported entries equal the union of the entries across the views, that the imported relationships equal the distinct (entry, type, target, view) tuples, and, with a field-level diff, any CWE field left unmapped. A CI job must fail on any loss. The test plan: drop one relationship from a test import, and the report shows the loss and the check fails; in CI, the job passes on the real import. The last box links the report on #61.
- It builds on #145 (DL-0057), which keeps every relationship with its view.

## What was produced

| File | Change |
|---|---|
| `engine/engine/load/cwe_reconcile.py` | new: `reconcile()`, `to_markdown()`, and the command `python -m engine.load.cwe_reconcile` |
| `engine/tests/test_cwe_reconcile.py` | 47 tests (59 with their cases), two of which run only when MITRE's file is at hand; since #280, 59 tests (74 with their cases), and since its review 66 (82), four of which need MITRE's files |
| `design-log/0058-cwe-reconciliation/report-cwe-4.20.md` | the report for MITRE's CWE 4.20, the library's first CWE release (`cwe`); since #262 the app serves 4.21, whose report #280 adds (below) |
| `.github/workflows/cwe.yml` | new: the CI job |
| `CONTRIBUTING.md` §10 | how to run it, and how to refresh the report |

### One file, read twice

The importer reads the file into entries (DL-0050, DL-0057). The reconciliation reads the same bytes a second time with ElementTree alone, with none of the importer's code, and compares the two readings:

- **Entries.** The kind and id of every Weakness, Category and View, and the id of every External_Reference, each counted as often as the file gives it.
- **Relationships.** The (entry, nature, target, view, ordinal, chain) tuples, counted as often as they are written, all together, by nature and by view.
- **Fields.** For every copy of every entry and reference, field by field: an attribute by its exact value, and any other field element by element, in order, its structured text (XHTML) included: each element's name and path, the names and values of its attributes, and its own text. A field the reader does not know is kept (DL-0050), so it is flagged but not counted as lost.
- **Links.** The CAPEC links and the observed examples, counted, and each compared with the one the import serves (`attack_patterns`, `observed_examples`).
- **Values.** Since 2026-11-28, each entry's answer as the app serves it (`CweEntry.to_dict`), copy by copy, against the same worked out from the file: its id, kind, name, status, description (a weakness's Description, a category's Summary, a view's Objective), abstraction, structure, view type, mapping usage, likelihood, alternate terms, number of mitigations, the relationships it writes and its page on cwe.mitre.org. The answer's CAPEC links, observed examples and fields are what the Links and Fields checks compare. An answer key that no check compares is a loss, so a value added to the answers cannot go unchecked.
- **Objects.** Since 2026-11-28, every object `to_objects` exports, each Weakness, AttackPattern, Vulnerability and Assertion, against one built from the file, by id: each as often as the file gives it, and equal in everything the file says. Who states an Assertion (`proposed`, by MITRE's CWE program) is not from the file; `test_load_cwe.py` holds it.

- **Answers.** Since 2026-11-28, the catalog's other answers: its name, version and date; its link summary (`links()`); its field counts (`report()`), with the fields, containers and elements the reader does not know; the export's collections; and the Weaknesses tab's two lookups for one entry, the entry by its id (`get`) and `to_objects` for that weakness alone. A top-level container the importer does not read is a loss, since the import drops what it holds.

`lossless` is true only when all seven agree. The second read must give the bytes the importer read (the same SHA-256), so a file that changes between the two reads is refused.

### "The union of entries across the views"

PLAN-0002 §5 wrote the entry check as "imported entry count == union of entries across the three views". The import reads the whole catalog instead (#61, question 1), so the report gives that criterion on its own and then says how the two differ. In 4.20, the relationships of the three views it names (CWE-1000, CWE-699 and CWE-1194) reach 1,000 entries, and the import has all of them. Across all the views, 1,371 of the 1,450 entries are reached by some view's relationships. The other 79 are the 64 deprecated entries, two of which are implicit views, and the 15 other implicit views, which pick their members with a filter instead of listing them. An import that took its entries from the views' relationships would drop all 79.

### The report

The report is Markdown, and the same file always gives the same text: it names no time, no path and no file name, only the file's SHA-256. Each CWE release the library pins has its committed report: `report-cwe-4.20.md` for MITRE's 4.20 zip (`cwe`), and since #280 `report-cwe-4.21.md` for 4.21 (`cwe-4-21`), the release the app serves. `--write` refreshes it, and `--check` fails when it is not the report the file gives, so it cannot go stale without CI saying so.

### The CI job

`.github/workflows/cwe.yml` runs when the importer, the reconciliation, the engine's dependencies, this folder or the workflow itself change. Since #280 a first job lists the releases from the library itself (`--releases`): `cwe` and the records linked to it whose `content.url` names a CWE List file, by the file's name as the engine knows one (`cwec_v4.21`, or a patch release such as `cwec_v4.19.1`, its whole version kept), each with its digest; each must be MITRE's zip, which CI downloads, and the release the engine serves (`served_record`) must be one of them. Then one job per release installs the engine, checks that the release has a committed report, and downloads MITRE's zip from the record's URL. It refuses any other bytes, checking them with `sha256sum` against the record's digest. Then it runs the reconciliation with `--check`. It fails on any loss, on a stale report and on a release with no report, and it adds the report to the run's summary page. Last, it runs the release's whole-release tests on the downloaded file, and fails unless each of the three whole-release test files passed its tests of that release (`TMODEL_CWE_REQUIRE` and `WHOLE_RELEASE_TESTS`, since #308's review).

## How it was checked

- **The sample** (12 entries and 3 references) is lossless: 20 relationships, and 15 entries and references compared field by field.
- **Losses made on purpose, each named.** One relationship dropped, as #146's test plan asks: the report shows CWE-79 ChildOf CWE-74 in CWE-1000 missing, and the command exits 1. Also named: a weakness dropped (once, as an entry), a field dropped, an attribute kept with another value, an attribute inside a field changed, words lost from a field, and a word swapped for another, which leaves the counts equal.
- **Kept, not lost.** An unknown field is flagged and the import stays lossless. A relationship written twice is counted twice in both readings.
- **The command.** `--write` then `--check` passes. A stale report fails, with how to regenerate it. A missing report is a read error. Other bytes than the pinned ones are refused, and so is a file that changes between the reads. The report does not depend on the file's name.
- **MITRE's whole 4.20 zip** is lossless: 969 weaknesses, 422 categories, 59 views and 1,026 references; 6,626 relationships, all distinct with their ordinals and chains; 2,476 entries and references compared element by element, XHTML included, none lost and none unknown; 1,212 CAPEC links and 3,134 observed examples, each with the file's values; the three views PLAN-0002 §5 names reach 1,000 entries, all imported. Since 2026-11-28, the answers of all 1,450 entries agree, and so do the 969 Weaknesses, 450 AttackPatterns, 2,154 Vulnerabilities and 4,329 Assertions `to_objects` exports, the link summary, the field counts, and the lookups for each of the 1,450 entries and 969 weaknesses. It takes about 3 s.
- **CWE 4.21**, read without a digest, is lossless too, with the 2026-11-25 checks: its three named views reach 1,015 entries, all imported. Its five new External_Reference fields are flagged as unknown, as DL-0050 found. On 2026-11-28, with main's importer (#262 knows those fields) and its pinned digest, it is lossless with no unknown field, and the answers of its 1,477 entries, its 984 Weaknesses, 450 AttackPatterns, 2,202 Vulnerabilities and 4,384 Assertions, its link summary, field counts and lookups agree too.
- **The CI job's steps, run locally.** MITRE's zip, downloaded fresh, matches the digest, and the reconciliation passes with `--check`. A first run found that the report named the file, so a download saved under another name could never match. The report now leaves the name out, and a test holds that.
- **The engine.** 527 passed and 5 skipped on Python 3.11, 3.12 and 3.13, with MITRE's file at hand. `ruff check` and `ruff format --check` are clean.

## Choices the agent made, open to review

1. **A second, independent reading,** rather than counting what the importer read: a count of the importer's own output cannot show what it missed.
2. **Fields compared by their content in order,** not by rebuilding the XML and comparing bytes. The import's field form (DL-0050) is not XML. Whitespace and the order of attributes are not kept, by design, so the attributes inside a field are compared by name and value, and each element's text with each run of whitespace one space. Since 2026-11-25 the comparison is element by element: the importer's `#xhtml` markup is read back as elements, so the elements inside structured text are compared too.
3. **Membership of implicit views is not evaluated.** Their filters are expressions, not lists, so the report says which entries no relationship reaches instead of working out every view's members.
4. **Relationships compared as counts per tuple,** so a relationship written twice must be kept twice. Since 2026-11-25 the tuple carries the Ordinal and the Chain_ID the import keeps on each relationship (DL-0057).
5. **A committed report checked by CI,** rather than a CI artifact. An artifact expires, so a link on #61 would break, while the committed report can be read in review and linked, and `--check` keeps it true.
6. **CI downloads MITRE's file.** It is never committed (`CLAUDE.md`), and CI has no other copy. The URL and digest are the library record's, written into the workflow because tmodel's library pin (`a28a013`) predates the record's digest. Since #280 the workflow reads them from the library's records instead. How the app gets the catalog stays DEC-008's question.
7. **A workflow of its own,** `cwe.yml`, rather than a job in `app.yml`: it needs the network, and it runs only when the import changes. `.github/` is @nymble's in `CODEOWNERS`.
8. **`python -m engine.load.cwe_reconcile`, not a `tmodel` command.** It is a check that reads a local file, not an answer of the engine's API (APP-0001 A-060).

## Review changes (2026-11-23)

@kriishnaa-18 reviewed the pull request and found that equal totals could still hide a loss. Both blocking findings and the smaller one are fixed, each with a regression test that fails on the old code:

1. **A relationship that loses a copy while another gains one.** The report listed such tuples under `repeated_differently`, but `lossless` checked only the totals, which stay equal. It now requires every (entry, nature, target, view) tuple to be kept as many times as the file writes it. Test: the file writes PeerOf CWE-352 twice, and an import that keeps it once and keeps CWE-79's ChildOf CWE-74 twice is no longer lossless.
2. **Two entries that trade kinds.** The report listed them under `kind_changed`, but `lossless` compared only the counts by kind, which stay equal. It now requires every entry to keep its own kind. Test: CWE-373 read as a category and CWE-411 as a weakness; neither carries CAPEC links or observed examples, so nothing else in the report moves.
3. **Reference counts.** References were compared as sets of ids, so a reference the file defines twice and the import keeps once went unseen. `lossless` now requires equal totals, and the report gains `references.repeated_differently`, naming each id kept a different number of times. Test: the file defines REF-7 twice and an import that keeps one copy is named and fails.

Before the fix, all three test cases came out lossless; now each one fails and names what was lost. The report's text names references kept a different number of times beside the entries read as another kind, so a lossless report reads as before: the committed report for CWE 4.20 is unchanged, and `--check` still passes on MITRE's file.

@paria03 then found that an element kept under another name still passed. Each side's signature counted the elements and kept their attributes and words, but not their names, so CWE-79's `Modes_Of_Introduction/Introduction/Phase` read as `Wrong_Phase` (same place, attributes and text) came out lossless. Both signatures now also carry every element's path from the field down, in document order. A field whose paths differ is not kept: the report lists it with `differs: names` and the first path that differs. Test: that rename, which came out lossless on the old code. A field dropped whole now lists `names` among its differences too. The whole CWE 4.20 release still reconciles as lossless, and the committed report is unchanged.

## Review changes (2026-11-25)

@kriishnaa-18 re-reviewed `f9912fe`: the earlier findings were fixed, and three more could still let a loss pass. Each now has a regression test, and before the fix all seven tests came out lossless (`assert True is False` on the first check of each):

1. **Field comparison could miss data loss (high).** Each side flattened a field into one list of elements, one of attributes and one of words, so which element held which text and attributes was lost. Moving CWE-79's Phase text into the Note beside it kept every list equal. Structured text gave only its words, as the importer's `#xhtml` rule does, so an XHTML image that lost its `src` passed too. Now each field is a list of its elements in document order, each with its path, its attributes and its own text, and the importer's `#xhtml` markup is read back as elements, so the elements inside XHTML are compared as well. A field whose tallies all agree but whose elements differ is listed with `differs: placement`, and every field not kept now gives `first_difference`, the first element each side gives differently. Tests: the Phase text moved to the Note (`placement`), and an image added to CWE-79's Extended_Description in the sample, kept whole, then served without its `src` (`attributes`).
2. **Typed relationships and links were not fully compared (medium).** The relationship tuples left out the Ordinal and the Chain_ID that the import keeps on each relationship, and the links were compared as totals, while the fields check reads the kept fields, not the values the app reads. Now the tuples carry both, and each entry's CAPEC ids and each observed example's reference, description and link must equal what the import serves (`attack_patterns`, `observed_examples`), listed under `values_differ`. Tests: CWE-79's ChildOf CWE-74 without its ordinal and CWE-692's StartsWith CWE-184 without its chain; CWE-79's first observed example served with another CVE and URL; CWE-689's first CAPEC link served as another attack pattern.
3. **Copies keyed by id could hide (medium).** Entries, fields and references were held in mappings by id, so an entry imported twice folded into one, and only the last copy of a reference the file defines twice was compared. Now nothing is keyed by id: every entry is counted as often as each side gives it (`entries.repeated_differently`), and each copy is compared with the same copy on the other side, first with first, a loss naming its `copy`. Tests: CWE-769, which writes no relationship and has no link, imported twice; REF-7 defined twice with different titles and the second copy kept twice.

The smaller points are done too. The report now gives #146's criterion on its own, the union across the three named views, apart from the coverage across all views. It says "the 15 other implicit views", since two of the 17 implicit views are among the 64 deprecated entries. The workflow also runs when the `library` gitlink moves, since the pin carries the `cwe` record.

The committed report for 4.20 changes in four sentences: the three-view criterion, the distinct tuples' label (now with ordinal and chain), how fields are compared, and a new line on the links' values. `--check` passes on MITRE's file, and the release is still lossless, with no element, value or copy that differs. The engine suite: 745 passed and 6 skipped on Python 3.13 with MITRE's file at hand (CI runs 3.11 to 3.13), and `ruff check` and `ruff format --check` are clean on the changed files.

## Review changes (2026-11-28)

@paria03 re-reviewed `a385dfa`: the earlier findings were fixed, and one gap remained (P2). The check compared the fields the import keeps, not the values the app shows, which code works out from those fields. Served with the name "Wrong weakness name" and no description, its fields intact, CWE-79 came out lossless, the report still matched the committed one, CI's command exited 0, and `to_objects` exported the wrong name and the empty description for `weakness:cwe-79`.

1. **Values.** The reader now works out, from the file alone, every value the app shows for an entry (the list under "One file, read twice"), and compares each copy with the entry's `to_dict()`, the answer the app's routes serve. A value that differs is listed under `values.values_differ`. Tests: @paria03's case, which names CWE-79's `name` and `description`; one case each for status, abstraction, structure, view type, mapping usage, likelihood, alternate terms, the number of mitigations, a category's Summary and a view's Objective; and an answer whose name is wrong while the entry's attribute is right.
2. **Objects.** Every object `to_objects` exports is compared by id with one built from the file, so an export that gets a value, an id or a count wrong is a loss too, not only a wrong entry. Tests: an `exploited_by` Assertion pointing at another pattern, an `instance_of` one without its evidence, a Vulnerability and a Weakness with another catalog reference, and an Assertion dropped, a pattern added and a Weakness exported twice.

Before the fix, all 19 of the new and widened tests failed. On the pinned 4.20 release, with the code and the report @paria03 reviewed, CI's command exits 0 on @paria03's case; it now exits 1, and a clean import still exits 0. A new test runs that command when MITRE's file is at hand, and checks that the loss itself fails it, not only the changed report text.

Before this went up, a review agent was asked what the new check still missed, and found six gaps, each with a repro, all fixed here:

3. **Half of the answer.** Only ten of `to_dict()`'s keys were compared with the answer; its id, kind, page URL and relationships were not compared at all, and its CAPEC links, observed examples and fields were read from the entry, not from the answer. All of them now come from the answer, and a key no check compares is a loss (`values.not_compared`).
4. **The link summary** (`links()`): its lists of observed examples that name no CVE and of links given twice were not compared. Now the whole summary is.
5. **The field counts** (`report()`), which the app serves, were not compared, nor the fields the reader does not know. Now each row is, and the file's unknown fields, containers and elements are worked out the way the importer names them.
6. **The export's collections:** a collection added, or `parties` dropped, passed. Now the collections must be the five `to_objects` gives.
7. **An exported object with no id** crashed the report instead of being named. It is listed now.
8. **The CI-command test** passed on the changed report text alone. It now also checks the verdict.

Two more were found in the same sweep: a top-level container the importer does not read was dropped without a loss, and the catalog's name, version and date were not compared. And the agent's plausible one, the lookups for one entry (`get`, and `to_objects` for one weakness, which the Weaknesses tab makes), is compared now too. Each has a test; against the first draft of this round, all 11 of them fail, and the agent's own repros, which came out lossless or exited 0 on it, now fail. The schema's inverse relationships are worked out by the import, not read from the file (DL-0057), so they are not compared here; `test_cwe_relationships.py` holds them.

The branch is merged with main (`ec3a9ca`), as @paria03 asked. Main's importer (#262) knows five more External_Reference fields, so the committed report gained their rows (0 in 4.20) and would have failed `--check` after the merge alone. The report also gains a section on the values, objects and answers, and its verdict line says so. The engine suite: 1,471 passed and 12 skipped on Python 3.13 with MITRE's file at hand, and `ruff check` and `ruff format --check` are clean on the changed files.

## CWE 4.21 (#280, 2026-11-29)

#262 moved the app to CWE 4.21, and all three of its reviewers noted that nothing showed 4.21 imports without loss. #280 runs this check on it and locks its numbers in. @paria03's approving review of #249 also asked this entry to tell the fixed 4.20 report apart from the release the app serves; the wording above now does.

- **The report.** `report-cwe-4.21.md`, from MITRE's `cwec_v4.21.xml.zip` (SHA-256 `5225e2b4…`, the pin of the library's `cwe-4-21`), is lossless: 984 weaknesses, 431 categories, 62 views and 1,081 references; 6,785 relationships; 2,558 entries and references compared field by field; the values of all 1,477 entries, and the four kinds of object, compared with the file. Against 4.20's report, the new rows are the five External_Reference fields that schema 8.0 declares and #262 taught the importer, which 4.20 never uses and 4.21 does (`Alt_URL` 6, `Alt_URL_Date` 6, `Media_Type` 2, `Access_Restrictions` 3, `Rationale` 10); three views with relationships that 4.20 does not have (CWE-1449, CWE-1460, CWE-1468); and a new relationship nature, `Overlaps`. Every other change is a count that moved with MITRE's content, such as the weaknesses carrying `Extended_Description` (230, from 582) and `Background_Details` (177, from 58), and in each the import equals the file. One sentence needed a fix: 4.21 deprecates three weaknesses its views still reach, so 64 of its 67 deprecated entries are reached by none, where all 64 of 4.20's are. The report said "the 64 deprecated entries"; it now says "64 of the 67" when they differ (the count is `deprecated_in_file`), and 4.20's report is byte for byte the same.
- **Overlaps.** CWE 4.21 writes it three times (CWE-1476 to CWE-1264, and CWE-788 to CWE-126 and to CWE-787), although its 7.4 schema does not declare it; the library's `cwe-4-21` summary lists it among the file's departures, all content that schema 8.0 adds. The import kept the three, but the engine's natures were schema 7.3's, so its relationship report called them undeclared. Schema 8.0 (`cwe_schema_v8.0.xsd` from cwe.mitre.org, 131,424 bytes, SHA-256 `e68782e818d5b1ba048ebfcf5ca0b663948373fa747c825f455af83fd7fbc2e0`, read on 2026-11-29 and not committed) declares 7.3's nine natures and then Overlaps (L1846), "a related weakness that has some overlap with the current weakness", with no inverse. The engine now declares it after PeerOf, in schema order, and derives no inverse, as for PeerOf. 4.20 writes none, so its report is unchanged.
- **Whole-release tests.** `TMODEL_CWE_FULL` may name several of MITRE's files, separated by `:`. `engine/tests/conftest.py`'s `cwe_full` gives each test the file of its release, found by digest, and skips the test when there is none; a named file that is no release the tests know fails them, rather than skipping. 4.21 has its own tests beside 4.20's in `test_load_cwe.py`, `test_cwe_relationships.py` and `test_cwe_reconcile.py`, and the wrong-name check runs on both. Every 4.21 number in them was also counted from the XML with ElementTree alone, which gives the same numbers, as it does for 4.20's.
- **CI.** The workflow reads the releases from the library (The CI job, above), so it checks 4.20 and 4.21 now, and a newly pinned release fails CI until its report is committed. That does the follow-up below to read the URL and the digest from the library's records. The list is `pinned_releases` in `cwe_reconcile.py` (`--releases LIBRARY`), with tests: `cwe` and the records linked to it by `supersedes` or `superseded_by`, either way and through any number of steps, whose `content.url` is a CWE List zip. A CWE List record that no link joins to the line is refused, as the engine also does once #307 is in (kriishnaa-18's review of #307): it could be a newer release whose link was lost, and serving the older one would fall behind without a word. So a CWE 5.0 record, which this importer of schema 7 files could not read, has to be linked into the line, and the importer able to read it, before tmodel moves its library pin past it. The library is loaded strictly, as `bin/build-engine` loads it, so a library the build would refuse fails here too. Each release's job also runs its whole-release tests with `TMODEL_CWE_FULL` set to the downloaded file, so CI holds the numbers, and a newly pinned release fails until its digest is in `CWE_RELEASES` and its tests are written.
- **Local weaknesses.** A local weakness file writes CWE's natures, so it may now write `Overlaps` too (a test in `test_local_weaknesses.py`); HasMember is still refused there.
- **How it was checked.** With both files in `TMODEL_CWE_FULL`, the four CWE and local weakness test files pass whole (230 tests); with 4.21's alone, 4.20's tests skip; with another file, the whole-release tests fail with its digest. Each CI job's whole-release step, run locally with its one file, runs that release's four tests and skips the other's. `--releases`, run on this checkout's library, lists 4.20 (`cwe`) and 4.21 (`cwe-4-21`, the one the engine serves) with their digests. `--check` passes for both committed reports.
- **Review changes.** One reviewer agent read the change before it went up and found these, all fixed: the deprecated-entries sentence; this section's "every difference is accounted for", which listed only the new rows; a release list chosen by URL alone, which would have taken in a CWE 5.0 record outside the line, now `pinned_releases`, which follows the line, tested (a record outside it is refused since #307's review); the whole-release tests, which no CI job ran; `engine/engine/load/library.py` and the tests missing from the workflow's paths; #262's three reviewers, not two; and stale counts in this entry.

## kriishnaa-18's review of `95d8c17` (#308, 2026-11-30)

@kriishnaa-18 reproduced both reports exactly, found CWE 4.21's import lossless and Overlaps kept as the file writes it (1,537 engine tests, eight packaging tests, and 297 tests with #307 merged in either order; 14 hosted jobs), and asked for two fixes:

1. **A release's job could pass with no test run.** Each job's whole-release step skips every test of another release, so a release whose digest was in `CWE_RELEASES` but that had no tests of its own passed with all of them skipped. The step now sets `TMODEL_CWE_REQUIRE` to the job's release, and `engine/tests/conftest.py` fails the run unless each of the three whole-release files (`test_load_cwe`, `test_cwe_relationships`, `test_cwe_reconcile`) ran at least one test on that release: skipped, deselected and missing tests all count as none. Without the variable, as in the engine job and on a laptop, the tests still skip.
2. **`--releases` left patch releases out.** `RELEASE_URL` took a version of exactly two numbers, so a record pinning MITRE's `cwec_v4.19.1.xml.zip` was neither in the line nor refused as a stray: CI never checked it, and said nothing. The engine knows a release by its file's name (`cwe.release_version`, once #307 is in), so the line now does too (`CWE_FILE`), and keeps the whole version, `4.19.1`, for the job's name, its report's name and the order, oldest first. A record the engine takes as a release but whose URL is not MITRE's zip is now refused rather than left out, since CI downloads only MITRE's zip.

A reviewer pass found more, all fixed here: a record anywhere in the library whose URL cannot be parsed (an unclosed `[` in the host) ended `--releases` in a traceback, since the file-name rule parses every record's URL, so the releases job would have gone red without a reason; such a record pins no release now, as in the engine with #307. A file was counted once a test was handed its release's zip, so a test that skipped after that, or one deselected beside another that ran, still counted: each file must now pass as many tests of the release as `WHOLE_RELEASE_TESTS` in `conftest.py` names (one each, two in `test_cwe_reconcile`, the lossless check and the wrong-name check). The step reads `TMODEL_CWE_REQUIRE="${VERSION:?}"`, so an empty version stops it rather than turning the check off, and the tests read the step's files and selection from `cwe.yml` rather than a copy of them. The error starts on its own line, and a run that had already failed keeps its own exit status. The workflow's header now says how releases are found. Also tried, and dropped: refusing a release behind `cwe` newer than the one served. On main, whose engine follows only `supersedes`, it failed this branch's own test of a link written on the older record, and once #307 is in, the engine refuses that library itself, in the same words. Follow-up once both are in: `pinned_releases` can use the engine's `cwe.release_version` rather than its own copy of the file-name rule.

Thirteen test cases cover this round. The step's command, run with the variable and no file, fails and names the three files with their counts, and passes without the variable; the step sets the variable from `VERSION` with `:?`; in a stand-in suite, a file whose second test skips after it was given the zip fails the run, and passes once that test passes; a patch release keeps its whole version and its place in the line; one that no link joins is refused; `--releases` prints it whole; a release at another host is refused, whether it is the newest or one behind `cwe`; and a record whose URL cannot be parsed is not a release. Nine fail on `95d8c17`; the other four (the variable unset, a stand-in suite whose tests all pass, a served record that pins no CWE List file, and the unparseable URL, which `95d8c17` never parsed) pass on both, as they should. Run locally with MITRE's 4.21 zip, the step passes with `TMODEL_CWE_REQUIRE=4.21` (its four tests pass, 4.20's four skip) and fails with `4.20`, naming each file's count. The four CWE test files: 234 passed, 8 skipped (the whole-release tests, without MITRE's files).

## kriishnaa-18's re-review of `1688071` (#308, 2026-12-02)

@kriishnaa-18 found the CI coverage and patch-version fixes resolved, verified both reports again, and asked for one more: CI's list of releases and the release the engine serves must agree. With #308 alone they did not, in two ways. A record whose URL names a CWE List file but cannot be read, the malformed release her re-review of #307 found, was left out of CI's list without a word when no link joined it to the line, while #307's engine refuses it, since it could be a newer release. And a link written only on the older record put 4.21 in CI's list while main's engine, which followed only `supersedes`, still served 4.20. She recommended merging #307 first. It merged on 2026-12-02, and this branch now merges main.

Merging #307 closes both gaps by itself, since `pinned_releases` already asked the engine (`served_record`) before listing anything, and #307's engine refuses that record and follows a link written on either record. This change makes the agreement hold by rule, not by that order alone:

- **One rule for what a release is.** `pinned_releases` reads every record with the engine's `cwe.release_version`, and its own copy of the file-name rule is gone, so the two cannot drift apart; today it changes no answer. A version is still spelled as its file spells it, `4.19.1` as well as `4.21`.
- **The engine first.** `pinned_releases` now asks the engine before it reads any record, so CI gives the engine's reason for whatever the engine refuses. Before, it read the `cwe` record first, and a `cwe` record whose own URL names a CWE List file but cannot be read got only "pins no CWE release".
- **CI checks the release the engine serves.** `pinned_releases` refuses a library whose served release is older than the newest one CI reconciles. #307's engine refuses a newer release it does not reach, so this cannot happen today; the check is there so the two cannot drift apart again without CI failing. It is a broader form of the check the last round tried and dropped: main's engine still lagged then, so it failed this branch's own test of a link written on the older record, which now passes with it.

Ten test cases cover this round: a CWE List URL that cannot be read, linked to the line or not, and the `cwe` record's own; the newest release CI reconciles is the one the engine serves, with the link on the newer record, only on the older one, and through a patch release; a stand-in for the engine before #307, serving 4.20 for a link written only on the older record, is refused; a library with a fork and an unreadable URL gets the engine's reason, the fork; a version spelled `4.021` keeps its spelling; and the test of a served record that pins no CWE List file now expects only #307's reason. Seven fail on `1688071`, most because its engine is from before #307. On the merge with main alone, eight pass, and the two that are this change's own fail: the `cwe` record's URL and the stand-in. A reviewer pass on the first draft found two more problems, both fixed, and their tests fail on that draft: it read records before asking the engine, so with a fork and an unreadable URL CI named the URL rather than the fork, and it respelled `4.021` as `4.21` and then refused the record against its own URL. The real library's `--releases` lists 4.20 and 4.21, as on `1688071`. Run locally with MITRE's 4.21 zip, the reconcile step's `--check` passes, and the whole-release step passes with `TMODEL_CWE_REQUIRE=4.21` (four passed, 4.20's four skipped). The engine suite: 1934 passed, 21 skipped; the three store test files need pyoxigraph, which this Python lacks.

## What a human accepted

- @Clovier, 2026-11-15: take #146 once #145 was up for review (#248), as local work, nothing committed until reviewed.
- @Clovier, 2026-11-25: "also fix 249", after @kriishnaa-18's re-review of `f9912fe`. The fixes above are Claude Code's draft; the pull request review is where they are accepted or rejected.
- @Clovier, 2026-11-28: "start the fix", after @paria03's re-review of `a385dfa`. Also Claude Code's draft until the review accepts it.
- @Clovier, 2026-11-29, for #280: "yes download the 4.21 file"; offered to leave Overlaps undeclared or to teach the engine, "teach the engine now, go ahead with the download" (schema 8.0); then "go ahead and start 280". Claude Code's draft until the pull request review accepts it.
- @Clovier, 2026-12-01: "check where i stand, review what needs to be reviewed, then apply the fixes, commit, push and open pr", after @kriishnaa-18's review of `95d8c17`. Also Claude Code's draft until the review accepts it.
- @Clovier, 2026-12-02: "update 308", after @kriishnaa-18's re-review of `1688071` and #307's merge. Also Claude Code's draft until the review accepts it.

The code, the report and the choices above are the agent's draft until a human reviews them on the pull request.

## What was rejected, and why

- **Counting only what the importer read.** It cannot show what the importer missed.
- **Comparing word counts only.** A word swapped for another would pass, so the words themselves are compared.
- **Comparing flattened lists of a field's elements, attributes and words** (until 2026-11-25). Text moved to the next element keeps every list equal, so each element is compared with its own attributes and text.
- **Reading structured text by its words alone** (until 2026-11-25). An attribute inside XHTML, such as an image's `src`, would not count, so the `#xhtml` markup is read back as elements.
- **Comparing only the fields the import keeps** (until 2026-11-28). The values the app shows, and the objects it imports, are worked out from those fields by code that can still get them wrong, so intact fields do not prove what the app shows.
- **Comparing the entry's attributes rather than its answer.** The app's routes serve `to_dict()`, so a wrong answer from a right entry would pass.
- **Comparing who states an Assertion** (`proposed`, by MITRE's CWE program, with the release in `generated_by`). It is not from the file; `test_load_cwe.py` holds it.
- **A reconciliation over three views.** It would call 79 entries the import keeps "extra", and it would miss what PLAN-0002 §5 wants, which is that nothing is dropped.
- **Committing MITRE's catalog for CI.** `CLAUDE.md` forbids committing third-party files; the library holds the locator and the digest.
- **A CI artifact as the report.** It expires, and the link on #61 with it.
- **Leaving Overlaps undeclared** (#280, offered on 2026-11-29). The import keeps the links either way, but the engine would call a nature of the release it serves undeclared; @Clovier chose to declare it.
- **Deriving an inverse for Overlaps**, as if it were symmetric. Schema 8.0 names none, as for PeerOf (DL-0057).
- **Naming the releases in the workflow**, as before #280. The next release would go unchecked until someone edited the workflow.
- **A second variable for 4.21's file.** One variable that takes several files serves the next release too.

## Follow-ups

- Link the report on #61 (#146's last box) once this merges.
- ~~When tmodel's library pin moves past library#21, have the workflow read the URL and the digest from the submodule's `cwe` record.~~: done by #280, for every CWE release the library pins.
- When the library pins another CWE release, add its report with `--write` in the same pull request (CI fails until it is there, #280), its digest to `CWE_RELEASES` in `engine/tests/conftest.py`, and its whole-release tests.
- The same check for the CAPEC import (#244), once it merges.

## Gate

`bin/validate-archdoc` clean. The engine tests, `ruff check` and `ruff format --check` pass.
