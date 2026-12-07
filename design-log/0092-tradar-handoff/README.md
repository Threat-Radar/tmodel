# DL-0092: tradar to tmodel import test

## Request

@Clovier asked an agent (Claude Code), on 2026-12-06: "can you run a test using
tradar (last year's team product) against our actual app engine". The same day:
"save the test files to the project folder", then "can you push the tradar files
i tested to the repo".

tradar, the Threat-Radar tool from the previous project year, makes an SBOM of a
Docker image with Syft and scans it with Grype. The question was whether those
files go straight into the importer behind the app's Import New Product screen
(`POST /import/sbom`).

## Produced

| file | what it is |
|---|---|
| `prototype/tradar-handoff/README.md` | What was tested, the versions, the results, what was edited before committing, and how to run it again. |
| `prototype/tradar-handoff/run-1-by-tag/` | tradar's SBOM of `python:3.13-alpine` named by tag, which the engine refuses, with tradar's scan and Grype's scan of it. |
| `prototype/tradar-handoff/run-2-by-digest/` | The same image named by digest: tradar's SBOM, tradar's scan and Grype's scan, plus the engine's answer to the import that worked (`import-response.json`, its model `original.yaml` and its report `import-report.md`). |
| `prototype/tradar-handoff/scripts/` | `tradar.py` runs tradar's command line from a checkout; `docker-stand-in/` takes the place of the Docker SDK, which tradar loads at startup but these two commands never call; `post.py` sends files to the engine the way the Import screen does. |
| `prototype/tradar-handoff/logs/` | The engine's output for the two test runs. |

## Findings

The handoff works with three conditions, and tradar meets none of them on its
own:

1. **The image is named by digest.** tradar's README names images by tag, and
   Syft then records the tag as the build's version, so the importer refuses the
   SBOM (R-ID-1).
2. **The scan is Grype's own JSON.** The file tradar's `cve scan-sbom` saves is
   its own summary, with no CWE field and no match details, so the importer
   refuses it.
3. **The platform is given.** A scan of an SBOM doesn't record one, and an
   image's digest can name every platform of a release.

With all three, the import gave 33 Components, 33 CVEs, 47 matches on 8
Components, 24 CWEs and 83 claims, all proposed, with no warnings.

## Choices made here, and what was left out

These are the agent's choices. No person has reviewed them yet; the pull request
is where they get accepted or rejected.

- **`prototype/`, not `engine/tests/fixtures/`.** The files are evidence of a
  one-off test: no test or app code reads them, and the importer's own fixtures
  (`engine/tests/fixtures/sbom-import/`) are unchanged.
- **A stand-in instead of installing the Docker SDK.** tradar imports the SDK
  when it starts; the two commands used never call it. Nothing was installed or
  downloaded for the test.
- **The Grype database as it was.** It was built 2026-11-25, older than Grype's
  5-day limit, so Grype ran with its age check off instead of downloading a new
  one. A newer database can change the counts.
- **Local paths shortened in the four scan files** (Grype's database folder and
  output file, tradar's `sbom_file`), so no user folder or temporary folder name
  is in the repo. The model records each input's sha256, so the import was run
  again with the edited files and its answer replaced the first one. Only the
  scan file's sha256 and size differ.
- **No change to tradar, the importer or the app.** The three conditions are
  recorded here, not worked around.

## Human review status

@Clovier asked for the test and for these files to be committed. Nothing in it
has been accepted yet: the findings are the agent's, and every claim in
`original.yaml` is proposed, with no Review recorded (R-018).

## Validation

- The four cases ran first against the engine on main at 7a6d05d, then again
  with the committed files against main at 2d3f6a8 (`engine/` and the library
  pin are the same at both). Both times: R-ID-1 for the tag-named SBOM, "not
  Grype's JSON output" for tradar's scan, a refusal without a platform, then
  HTTP 200 with the counts above and no warnings. The engine ran on port 47911
  and was stopped after each run.
- Every file here was compared byte for byte with the saved test files:
  identical apart from the shortened paths and the re-run's three output files.
- A search of the folder finds no local path, user name or email address.
- `bin/validate-archdoc`, `docs/publishing/check_identities.py` and
  `docs/publishing/check_links.py` pass.
