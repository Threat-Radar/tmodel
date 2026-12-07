# tradar to tmodel import test (Dec 6, 2026)

Can tmodel's engine import the files that last year's tool, tradar ([Threat-Radar/tradar](https://github.com/Threat-Radar/tradar)), makes? This folder holds a test of that. It's a one-off check kept as evidence: no test or app code reads these files, and like everything in `prototype/`, it never ships. [DL-0092](../../design-log/0092-tradar-handoff/README.md) records how it was made.

tradar made an SBOM and a vulnerability scan of the Docker image `python:3.13-alpine` (linux/arm64/v8, Alpine 3.24.4). The files then went to the engine's `POST /import/sbom`, the route the app's Import New Product screen uses.

## Short answer

Yes, with three conditions that tradar doesn't meet on its own:

1. Name the image by its digest (`python@sha256:...`), not its tag. An SBOM made from a tag is refused (R-ID-1).
2. Import Grype's own JSON scan (`grype sbom:<file> -o json`), not the file tradar's `cve scan-sbom` saves.
3. Give the platform (here `linux/arm64/v8`), because neither file says which platform the digest names.

To try it in the app, open **Import New Product** and pick:

- SBOM file: `run-2-by-digest/python-3.13-alpine.cdx.json`
- Vulnerability scan: `run-2-by-digest/python-3.13-alpine.grype.json`
- Platform: `linux/arm64/v8`

`tradar-scan.json` goes in neither box.

## Versions

- tradar at commit 26d9c76, run with Anaconda's Python 3.13.9. tradar loads the Docker SDK for Python at startup, and it wasn't installed on the test machine, so `scripts/docker-stand-in` takes its place. The two commands used (`sbom docker` and `cve scan-sbom`) run the syft and grype programs and never call the SDK.
- Syft 1.52.0 and Grype 0.119.0. Grype's database was built 2026-11-25, past Grype's 5-day limit, so Grype ran with `GRYPE_DB_VALIDATE_AGE=false` instead of updating it. A newer database can find a different set of CVEs.
- tmodel engine: the test ran on main at 7a6d05d, and the re-run described below on main at 2d3f6a8. `engine/` and the library pin are the same at both. Both runs used port 47911, not the app's 47811, so no tmodel app could pick the engine up, and the engine was stopped after each.

## What happened

1. `run-1-by-tag`: `tradar sbom docker python:3.13-alpine`, the way tradar's README shows. The engine refused the SBOM: it records the tag (`3.13-alpine`) instead of the image's digest, so the scanned build has no key (R-ID-1).
2. `run-2-by-digest`: `tradar sbom docker python@sha256:9ef1a599...`, then:
   - With tradar's own scan file (`tradar-scan.json`): refused, "not Grype's JSON output". tradar's file has no CWE field (CWE numbers only appear inside some descriptions) and no match details.
   - With Grype's own scan file and no platform: refused, because neither file says which platform the digest names.
   - With Grype's scan file and platform `linux/arm64/v8` (the Import screen's Platform box): imported, HTTP 200, no warnings.

The import that worked: 903 SBOM entries (865 single files left out), 33 Components, 33 CVEs, 47 matches on 8 Components, 24 weakness types (CWEs), and 83 claims (47 matches and 36 CWE links), all proposed and none reviewed. tradar's own scan found the same 47 matches. Syft listed one small "Simple Launcher" program six times, and tmodel keeps it as one Component.

## Edited before committing

The four scan files (`python-3.13-alpine.grype.json` and `tradar-scan.json` in both runs) held local paths from the test machine: Grype's database folder and output file, and tradar's `sbom_file`. The user folder became `~` and the temporary output folder was dropped, leaving the file name. Nothing else in them changed, and the SBOMs needed no edits.

The engine writes each input file's sha256 into the model it makes, so the edited Grype file no longer matched the first answer. The import was run again with the files as they are here (all four cases above, same results), and `import-response.json`, `original.yaml` and `import-report.md` come from that re-run. Compared with the first answer, only the scan file's sha256 and size differ.

## Files

- `run-1-by-tag/` and `run-2-by-digest/`: tradar's SBOM (`python-3.13-alpine.cdx.json`), tradar's scan (`tradar-scan.json`) and Grype's scan (`python-3.13-alpine.grype.json`).
- `run-2-by-digest/import-response.json`: the engine's whole answer to the import that worked. `original.yaml` and `import-report.md` are its model and its import report as separate files.
- `scripts/tradar.py` runs tradar's command line from a checkout, with the stand-in. `scripts/post.py` sends files to the engine the way the Import screen does.
- `logs/`: the engine's output for the two test runs (one line each, the address it listened on).

## Run it again

From this folder, with a Python that has tradar's packages and the engine's (the test used Anaconda's). The image must be in the local Docker at the same digest. The test machine was an Apple silicon Mac, so Docker held the linux/arm64/v8 image; another kind of machine can get a different platform's image and different results. The engine finds the library in the `library` submodule (`git submodule update --init library`) or wherever `TMODEL_LIBRARY` points.

```sh
export SYFT_CHECK_FOR_APP_UPDATE=false GRYPE_CHECK_FOR_APP_UPDATE=false GRYPE_DB_AUTO_UPDATE=false GRYPE_DB_VALIDATE_AGE=false
PY=python3                 # a Python with tradar's and the engine's packages
TRADAR=/path/to/tradar     # a checkout of Threat-Radar/tradar at 26d9c76
OUT=$(mktemp -d)           # new files go here, not into the repo
IMAGE=python@sha256:9ef1a599f863231c3d91e941389bfdc4a2d6070557243d54df1a4e57015b960e
$PY -I scripts/tradar.py scripts/docker-stand-in "$TRADAR" sbom docker $IMAGE -f cyclonedx-json -o "$OUT/sbom.cdx.json"
$PY -I scripts/tradar.py scripts/docker-stand-in "$TRADAR" cve scan-sbom "$OUT/sbom.cdx.json" -o "$OUT/tradar-scan.json"
grype "sbom:$OUT/sbom.cdx.json" -o json --file "$OUT/grype.json"
$PY -I -c 'import sys; sys.path.insert(0, "../../engine"); from engine.cli import main; sys.exit(main(["serve", "--port", "47911", "--enable-import"]))' &
ENGINE=$!
sleep 3
$PY -I scripts/post.py 47911 "digest run" "$OUT/sbom.cdx.json" "$OUT/grype.json" linux/arm64/v8 "$OUT/response.json"
kill $ENGINE
```

`post.py` takes the port, a label, the SBOM, the scan (`-` for none), the platform (`-` for none) and, optionally, a file to save the answer in.
