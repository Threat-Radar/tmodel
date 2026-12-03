"""Opt-in checks of the real PyInstaller executable, including runtime cleanup.

TMODEL_PACKAGED_ENGINE=/absolute/path/to/tmodel-engine pytest tests/test_packaging.py
The normal engine suite skips these until a sidecar has been built.
"""

import base64
import hashlib
import hmac
import json
import os
import selectors
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from http.client import HTTPConnection
from pathlib import Path

import pytest

PACKAGED_ENGINE = os.environ.get("TMODEL_PACKAGED_ENGINE")
pytestmark = pytest.mark.skipif(not PACKAGED_ENGINE, reason="build the packaged engine first")
MODEL = Path(__file__).resolve().parents[2] / "spec/vectors/mvp-01-software-doc-service.yaml"
PINNED_LIBRARY = Path(__file__).resolve().parents[2] / "library"
# The CWE release the app ships: the bundled library's newest CWE record (DL-0065). A
# library bump that brings another CWE record fails these checks until its pull request
# updates them. test_load_cwe.py checks the same in a source checkout, but CI's engine
# jobs do not check out the library, so this job is where CI checks it (#262 review).
PINNED_CWE_RECORD = "cwe-4-21"
PINNED_CWE = {
    "version": "4.21",
    "file": "cwec_v4.21.xml.zip",
    "sha256": "5225e2b4976696b5b90b62cdad0ddab4e8898103d61350971e366a377e718862",
}


@pytest.mark.parametrize("mode", ["existing", "first", "impact_only"])
def test_packaged_reviews_save_and_reopen_without_python_or_linkml(tmp_path, mode):
    create_first = mode != "existing"
    impact_only = mode == "impact_only"
    # The packaging runner has only pytest. Keep this black-box client independent
    # of the engine, YAML, LinkML and source-suite helpers, just like its other tests.
    token = "test-only-packaged-review-token-" + "x" * 32
    identity = f"party:local:{'2' * 32}:{os.getuid()}"
    executable = tmp_path / "tmodel-engine"
    shutil.copyfile(PACKAGED_ENGINE, executable)
    executable.chmod(0o700)
    source = tmp_path / "source.yaml"
    source.write_bytes(
        (Path(__file__).parents[1] / "examples/model-workspace/workspace-example.yaml").read_bytes()
    )
    if create_first:
        text = source.read_text()
        assert text.count("\nrisk_scores:\n") == 1
        source.write_text(text.split("\nrisk_scores:\n", 1)[0] + "\n")
    if impact_only:
        # Keep the AI provenance Assertion, but leave no reviewable route to the
        # threat. This save must not invent an attack path or a feasibility input.
        text = source.read_text()
        marker = "    realizes_threat: threat-instance:example\n"
        assert text.count(marker) == 1
        source.write_text(text.replace(marker, ""))
    folder = tmp_path / "Packaged review project"

    def post(url, path, body):
        if path.startswith("/workspace/host/"):
            # Mirror native path grants: prove and send on this exact socket.
            address = urllib.parse.urlsplit(url)
            connection = HTTPConnection(address.hostname, address.port, timeout=20)
            try:
                challenge = os.urandom(32).hex()
                connection.request(
                    "GET",
                    f"/host/health?challenge={challenge}",
                    headers={"X-Tmodel-Project": "1"},
                )
                verified = connection.getresponse()
                assert verified.status == 200
                assert verified.getheader("Connection") == "keep-alive"
                expected = hmac.new(
                    token.encode(), b"tmodel-host-session-v1:" + challenge.encode(), hashlib.sha256
                ).hexdigest()
                assert json.load(verified) == {"challenge": challenge, "proof": expected}
                verified_socket = connection.sock
                connection.request(
                    "POST",
                    path,
                    json.dumps(body),
                    {"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                )
                assert connection.sock is verified_socket
                response = connection.getresponse()
                return response.status, json.load(response)
            finally:
                connection.close()
        request = urllib.request.Request(
            url + path,
            data=json.dumps(body).encode(),
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        )
        try:
            response = urllib.request.urlopen(request, timeout=20)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            return response.status, json.load(response)

    @contextmanager
    def launched():
        proc = subprocess.Popen(
            [
                str(executable),
                "serve",
                "--projects",
                "--enable-import",
                "--port",
                "0",
                "--exit-with-parent",
            ],
            cwd=tmp_path,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env={
                "HOME": str(tmp_path),
                "TMPDIR": str(tmp_path),
                "TMODEL_HOST_TOKEN": token,
                "TMODEL_REVIEWER_ID": identity,
            },
        )
        try:
            yield engine_url(proc)
        finally:
            proc.stdin.close()
            try:
                assert proc.wait(timeout=60) == 0, proc.stderr.read().decode()
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=10)

    with launched() as url:
        challenge = "c" * 64
        proof = get_json(url, "host/health", challenge=challenge)
        expected = hmac.new(
            token.encode(), b"tmodel-host-session-v1:" + challenge.encode(), hashlib.sha256
        ).hexdigest()
        assert proof == {"challenge": challenge, "proof": expected}
        address = urllib.parse.urlsplit(url)
        connection = HTTPConnection(address.hostname, address.port, timeout=20)
        try:
            connection.request(
                "GET", f"/host/health?challenge={challenge}", headers={"X-Tmodel-Import": "1"}
            )
            verified = connection.getresponse()
            assert verified.getheader("Connection") == "keep-alive"
            assert json.load(verified) == proof
            verified_socket = connection.sock
            fixtures = Path(__file__).parent / "fixtures/sbom-import"
            payload = {"platform": "linux/arm64/v8"}
            for key, filename in (
                ("sbom", "alpine-3.24.2.cdx.json"),
                ("scan", "alpine-3.24.2.grype.json"),
            ):
                payload[key] = {
                    "name": filename,
                    "base64": base64.b64encode((fixtures / filename).read_bytes()).decode(),
                }
            connection.request(
                "POST", "/import/sbom", json.dumps(payload), {"Content-Type": "application/json"}
            )
            assert connection.sock is verified_socket
            imported = connection.getresponse()
            assert imported.status == 200
            assert json.load(imported)["counts"]["components"] == 17
        finally:
            connection.close()
        # The packaged validator must enforce #301's corrected timestamp rules
        # before opening a model, then preserve valid AI provenance through review saves.
        original = source.read_text()
        marker = "    asserted_by: party:example-agent\n"
        assert original.count(marker) == 1
        invalid = tmp_path / "invalid-timestamp.yaml"
        invalid.write_text(
            original.replace(marker, marker + '    asserted_at: "2026-11-27T10:00:00"\n')
        )
        status, refused = post(url, "/workspace/host/open-file", {"path": str(invalid)})
        assert status == 422 and refused["error"]["code"] == "validation_error", refused
        assert "asserted_at" in json.dumps(refused)
        source.write_text(
            original.replace(marker, marker + '    asserted_at: "2026-11-27t10:00:00z"\n')
        )
        status, opened = post(url, "/workspace/host/open-file", {"path": str(source)})
        assert status == 200, opened
        status, created = post(
            url,
            "/workspace/host/create-project",
            {"path": str(folder), "model_id": opened["model_id"]},
        )
        assert status == 201, created
        model_id = created["model_id"]
        selected = {"model_id": model_id, "revision": "v001", "matrix": "annex-h-table-h8"}
        status, views = post(url, "/reviews/refresh", selected)
        assert status == 200, views
        assessment = views["risk"]["assessments"][0]
        payload = {
            "model_id": model_id,
            "expected_revision": "v001",
            "matrix": selected["matrix"],
            "threat_id": assessment["threat"],
            "route_id": None if impact_only else assessment["routes"][0]["id"],
            "description": "Synthetic packaged review test",
            "reviews": [
                {
                    "assertion_id": "assertion:example-path",
                    "verdict": "accepted",
                    "rationale": "Synthetic test input, not project human acceptance.",
                }
            ],
            "feasibility": [{"attack_path_id": "attack-path:example", "rating": "high"}],
            "impacts": [
                {
                    "risk_score_id": "risk-score:example",
                    "damage_scenario_id": "damage-scenario:example",
                    "stakeholder_id": "party:example-reviewer",
                    "values": {"safety": "severe"},
                }
            ],
        }
        if impact_only:
            assert views["review_targets"]["routes"] == []
            assert views["review_targets"]["threats"] == [
                {"threat_id": assessment["threat"], "route_id": None}
            ]
            del payload["reviews"], payload["feasibility"]
        if create_first:
            del payload["impacts"]
            payload["create_risk_score"] = {
                "damage_scenario_id": "damage-scenario:example",
                "stakeholder_id": "party:example-reviewer",
                "values": {"safety": "severe"},
            }
            status, context = post(
                url,
                "/reviews/context",
                {
                    **selected,
                    "threat_id": payload["threat_id"],
                    "route_id": payload["route_id"],
                },
            )
            assert status == 200 and context["permitted_actions"]["create_risk_score"], context
        status, saved = post(url, "/reviews/changes", payload)
        assert status == 200 and saved["revision"] == "v002", saved
        if create_first:
            assert saved["created_risk_score_id"].startswith("risk-score:")
            assert saved["risk"]["assessments"][0]["derived_risk"] == {
                "safety": None if impact_only else 5,
                "financial": None,
                "operational": None,
                "privacy": None,
            }
        assert post(url, "/reviews/changes", payload)[0] == 409

    with launched() as url:
        status, opened = post(url, "/workspace/host/open-project", {"path": str(folder)})
        assert status == 200 and opened["model_id"] == model_id
        status, refreshed = post(url, "/reviews/refresh", {**selected, "revision": "v002"})
        assert status == 200 and refreshed == {
            key: value for key, value in saved.items() if key != "created_risk_score_id"
        }
        assert (folder / "original.yaml").read_bytes() == source.read_bytes()


def engine_url(proc):
    with selectors.DefaultSelector() as selector:
        selector.register(proc.stdout, selectors.EVENT_READ)
        assert selector.select(timeout=60), "engine did not start"
    line = proc.stdout.readline().decode().strip()
    assert "listening on http://127.0.0.1:" in line, line
    return line.rsplit(" ", 1)[1]


def get_json(base, endpoint, **query):
    url = f"{base}/{endpoint}?{urllib.parse.urlencode(query)}"
    with urllib.request.urlopen(url, timeout=20) as response:
        return json.load(response)


@pytest.mark.parametrize(
    ("filename", "goal", "review_status"),
    [
        ("mvp-01-software-doc-service.yaml", "threat-instance:imds-pivot", "changes_requested"),
        ("mvp-02-automotive-ecu.yaml", "threat-instance:infotainment-pivot", "rejected"),
    ],
)
def test_relocated_engine_serves_bundled_graph_without_checkout(
    tmp_path, filename, goal, review_status
):
    # Only the executable is copied. No source models, Python, PATH or source
    # checkout is supplied to the process, matching a downloaded installation.
    executable = tmp_path / "tmodel-engine"
    shutil.copy2(PACKAGED_ENGINE, executable)
    proc = subprocess.Popen(
        [str(executable), "serve", "--port", "0", "--exit-with-parent"],
        cwd=tmp_path,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={"HOME": str(tmp_path), "TMPDIR": str(tmp_path)},
    )
    try:
        base = engine_url(proc)
        assert get_json(base, "health")["status"] == "ok"
        graph = get_json(base, "graph", file=filename)
        model = Path(graph["file"])
        assert model.name == filename
        assert model.is_relative_to(tmp_path.resolve())
        assert "_MEI" in str(model)
        assert graph["nodes"] and graph["edges"]
        if filename == MODEL.name:
            assert (len(graph["nodes"]), len(graph["edges"])) == (42, 69)
        if filename == "mvp-02-automotive-ecu.yaml":
            coverage = get_json(
                base, "coverage", file=filename, product="product:telematics-control-unit"
            )
            assert coverage["count"] == 5
            assert coverage["counts"]["satisfied"] == 2
            assert len(coverage["proposed_assertions"]) == 1
        # The GUI passes /graph's resolved filename back to /attack-paths.
        paths = get_json(base, "attack-paths", file=str(model), goal=goal)["paths"]
        assert len(paths) == 2
        assert all(p["review"]["review_status"] == review_status for p in paths)
        assert all(not p["review"]["reviewed"] for p in paths)
        if filename == "mvp-02-automotive-ecu.yaml":
            risk = get_json(
                base,
                "risk",
                file=str(model),
                goal="threat-instance:remote-diag-injection",
                matrix="annex-h-table-h8",
            )["assessments"][0]
            assert risk["complete"]
            assert risk["derived_risk"] == {
                "safety": 5,
                "financial": 4,
                "operational": 5,
                "privacy": 1,
            }
            assert risk["mitigation_status"] == "in_progress"
            tara = get_json(base, "tara", file=str(model), matrix="annex-h-table-h8")
            assert tara["source"] == {"file": filename, "example_data": True}
            assert len(tara["records"]["assets"]) == 2
            rejected = next(
                p
                for p in tara["records"]["attack_paths"]
                if p["id"] == "attack-path:infotainment-pivot"
            )
            assert rejected["review_state"]["status"] == "rejected"
            assert not rejected["review_state"]["reviewed"]
        for outside in (str(MODEL), "../outside.yaml"):
            with pytest.raises(urllib.error.HTTPError) as error:
                get_json(base, "graph", file=outside)
            assert error.value.code == 400
            assert json.load(error.value)["error"] == "file: outside approved model directory"
    finally:
        proc.stdin.close()
        try:
            assert proc.wait(timeout=60) == 0, proc.stderr.read().decode()
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=10)
            proc.stdout.close()
            proc.stderr.close()
    assert not list(tmp_path.glob("_MEI*"))


def test_relocated_engine_serves_bundled_library_without_checkout(tmp_path):
    # The Library tab works in a downloaded app: only the executable, with no
    # checkout around it and no TMODEL_LIBRARY (#259).
    executable = tmp_path / "tmodel-engine"
    shutil.copy2(PACKAGED_ENGINE, executable)
    result = subprocess.run(
        [str(executable), "library", "--in-process", "--json"],
        cwd=tmp_path,
        env={"HOME": str(tmp_path), "TMPDIR": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    answer = json.loads(result.stdout)
    library = answer["library"]
    assert library["problems"] == []
    assert library["count"] > 0
    records = list(PINNED_LIBRARY.glob("records/*/*/record.yaml"))
    if records:  # the submodule is checked out here, as in the desktop CI job
        assert library["count"] == len(records)
    # The bundled library's newest CWE record pins the release the app ships: it
    # supersedes `cwe`, and no record supersedes it.
    by_id = {r["id"]: r for r in answer["records"]}
    cwe_record = by_id[PINNED_CWE_RECORD]
    assert cwe_record["content"]["sha256"] == PINNED_CWE["sha256"]
    assert cwe_record["content"]["url"].endswith("/" + PINNED_CWE["file"])
    assert cwe_record["relations"].get("supersedes") == ["cwe"]
    newer = [
        i for i, r in by_id.items() if PINNED_CWE_RECORD in r["relations"].get("supersedes", [])
    ]
    assert newer == []
    assert not list(tmp_path.glob("_MEI*"))


def test_relocated_engine_reads_bundled_cwe_release_without_checkout(tmp_path):
    # The Weaknesses tab works in a downloaded app: no TMODEL_CWE_CATALOG (ADR-0014).
    executable = tmp_path / "tmodel-engine"
    shutil.copy2(PACKAGED_ENGINE, executable)
    result = subprocess.run(
        [str(executable), "weaknesses", "--limit", "1", "--in-process", "--json"],
        cwd=tmp_path,
        env={"HOME": str(tmp_path), "TMPDIR": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    answer = json.loads(result.stdout)
    assert answer["total"] > 0
    # Exactly the pinned release: its version, file and SHA-256, not just a non-empty one.
    assert {key: answer["catalog"][key] for key in PINNED_CWE} == PINNED_CWE
    assert not list(tmp_path.glob("_MEI*"))


def test_relocated_engine_reads_bundled_capec_release_without_checkout(tmp_path):
    # The Attack Patterns tab and the AI proposals (#302) work in a downloaded app: no
    # TMODEL_CAPEC_CATALOG (ADR-0014's interim rule; DEC-008 is open).
    executable = tmp_path / "tmodel-engine"
    shutil.copy2(PACKAGED_ENGINE, executable)
    result = subprocess.run(
        [str(executable), "attack-patterns", "--limit", "1", "--in-process", "--json"],
        cwd=tmp_path,
        env={"HOME": str(tmp_path), "TMPDIR": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    assert json.loads(result.stdout)["total"] > 0
    assert not list(tmp_path.glob("_MEI*"))


def test_bundled_engine_reads_model_without_system_python(tmp_path):
    result = subprocess.run(
        [
            PACKAGED_ENGINE,
            "paths",
            str(MODEL),
            "--goal",
            "threat-instance:imds-pivot",
            "--in-process",
            "--json",
        ],
        env={"HOME": str(tmp_path), "TMPDIR": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    paths = json.loads(result.stdout)["paths"]
    assert len(paths) == 2
    assert all(p["goal_step"] == "attack-step:fetch-instance-credentials" for p in paths)
    assert not list(tmp_path.glob("_MEI*"))


@pytest.mark.parametrize("close_before_ready", [False, True])
def test_bundled_engine_cleans_runtime_on_stdin_close(tmp_path, close_before_ready):
    # Three restarts catch a launcher that exits but leaks one runtime each time.
    for _ in range(3):
        proc = subprocess.Popen(
            [PACKAGED_ENGINE, "serve", "--port", "0", "--exit-with-parent"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env={"HOME": str(tmp_path), "TMPDIR": str(tmp_path)},
        )
        try:
            if not close_before_ready:
                # A bounded request also prevents hanging the test if startup fails.
                engine_url(proc)
                assert list(tmp_path.glob("_MEI*")), "one-file runtime was not exercised"
            proc.stdin.close()
            assert proc.wait(timeout=60) == 0, proc.stderr.read().decode()
            assert not list(tmp_path.glob("_MEI*"))
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=10)
            proc.stdout.close()
            proc.stderr.close()
