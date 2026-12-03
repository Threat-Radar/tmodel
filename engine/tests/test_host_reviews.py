"""Desktop-owned identities, project grants and proof before bearer disclosure."""

import hashlib
import hmac
import json
import os
import urllib.error
import urllib.request
from dataclasses import replace
from http.client import HTTPResponse
from socket import create_connection
from urllib.parse import urlsplit

import pytest
from review_support import MemoryWorkspace
from test_review_api import running
from test_review_service import request, review

from engine.api.host_reviews import PROOF_DOMAIN, HostReviewAPI, local_reviewer
from engine.review_workspace import ReviewError

TOKEN = "test-only-host-key-not-a-production-credential"
MODEL = "project:" + "a" * 32
IDENTITY = f"party:local:{'1' * 32}:{os.getuid()}"


class Projects(MemoryWorkspace):
    """Storage test double: #288 supplies the real project implementation."""

    def __init__(self):
        super().__init__()
        self.opened = False

    def models(self):
        return {"models": [{"model_id": MODEL}] if self.opened else []}

    def read(self, model_id, revision):
        if model_id != MODEL:
            raise ReviewError("not_found", "Project not found.")
        return replace(super().read("local:one", revision), model_id=MODEL)

    def history(self, model_id, revision):
        return [
            self.read(model_id, key) for key in self.versions if int(key[1:]) <= int(revision[1:])
        ]

    def save_version(self, model_id, expected_revision, document, *, description, summary):
        revision = super().commit(model_id, expected_revision, document)
        self.metadata = {"revision": revision, "description": description, "summary": summary}
        return revision


def configured():
    projects = Projects()
    api = HostReviewAPI(projects, TOKEN, IDENTITY, list_models=projects.models)
    return projects, api


def test_host_identity_is_tied_to_the_real_os_user():
    assert local_reviewer(IDENTITY).party_id == IDENTITY
    assert local_reviewer(IDENTITY).allow_party_creation
    with pytest.raises(ReviewError):
        local_reviewer(f"party:local:{'1' * 32}:{os.getuid() + 1}")
    with pytest.raises(ReviewError):
        local_reviewer("party:sponsor")


def test_model_grants_follow_only_the_hosts_opened_registry():
    projects, api = configured()
    assert not api.authenticate(f"Bearer {TOKEN}").model_ids
    projects.opened = True
    principal = api.authenticate(f"Bearer {TOKEN}")
    assert principal.model_ids == frozenset({MODEL})
    with pytest.raises(ReviewError):
        api.authenticate("Bearer client-claimed-session")
    payload = {**request(projects, True), "model_id": MODEL, "reviews": [review()]}
    saved = api.dispatch("/reviews/changes", principal, json.dumps(payload).encode())
    assert saved["revision"] == "r2"
    assert projects.versions["r2"]["reviews"][0]["reviewer"] == IDENTITY
    assert projects.metadata["summary"]["incomplete"] == 0
    assert projects.metadata["revision"] == "r2"


def test_proof_is_domain_separated_and_replay_does_not_match_a_new_challenge():
    _, api = configured()
    challenge = "a" * 64
    expected = hmac.new(
        TOKEN.encode(), PROOF_DOMAIN + challenge.encode(), hashlib.sha256
    ).hexdigest()
    # The native verifier uses the same synthetic vector, never a real token.
    assert expected == "a5098e6f9bfc3cd5b4fe96e5c06c812417af83a49fa8284384be1cda95fa7acc"
    assert api.host_proof(challenge) == {"challenge": challenge, "proof": expected}
    assert api.host_proof("b" * 64)["proof"] != expected
    assert TOKEN not in json.dumps(api.host_proof(challenge))
    with pytest.raises(ReviewError):
        api.host_proof("unbounded signing input")


def test_http_proof_needs_no_bearer_and_is_not_available_to_webview_origins():
    _, api = configured()
    with running(api) as url:
        with urllib.request.urlopen(url + "/host/health?challenge=" + "a" * 64) as response:
            assert json.load(response) == api.host_proof("a" * 64)
            assert response.headers["Cache-Control"] == "no-store"
        request_ = urllib.request.Request(
            url + "/host/health?challenge=" + "a" * 64, headers={"Origin": "tauri://localhost"}
        )
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(request_)
        assert error.value.code == 403
    with running() as url:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(url + "/host/health?challenge=" + "a" * 64)
        assert error.value.code == 503


def test_project_proof_keeps_the_authenticated_operation_on_one_socket_without_import():
    projects, api = configured()
    projects.opened = True
    with running(api) as url:
        address = urlsplit(url)
        with create_connection((address.hostname, address.port), timeout=3) as socket:
            socket.sendall(
                f"GET /host/health?challenge={'a' * 64} HTTP/1.0\r\n"
                f"Host: 127.0.0.1:{address.port}\r\nX-Tmodel-Project: 1\r\n\r\n".encode()
            )
            response = HTTPResponse(socket)
            response.begin()
            assert response.status == 200
            assert response.getheader("Connection") == "keep-alive"
            assert json.loads(response.read()) == api.host_proof("a" * 64)
            payload = json.dumps({**request(projects), "model_id": MODEL}).encode()
            socket.sendall(
                (
                    f"POST /reviews/context HTTP/1.0\r\nHost: 127.0.0.1:{address.port}\r\n"
                    f"Authorization: Bearer {TOKEN}\r\nContent-Type: application/json\r\n"
                    f"Content-Length: {len(payload)}\r\nConnection: close\r\n\r\n"
                ).encode()
                + payload
            )
            response = HTTPResponse(socket)
            response.begin()
            assert response.status == 200
            assert json.loads(response.read())["reviewer_id"] == IDENTITY


@pytest.mark.parametrize("configured_host", [False, True])
def test_project_proof_opt_in_does_not_bypass_host_or_origin_checks(configured_host):
    api = configured()[1] if configured_host else None
    with running(api) as url:
        probe = urllib.request.Request(
            url + "/host/health?challenge=" + "a" * 64,
            headers={"X-Tmodel-Project": "1", **({"Origin": "tauri://localhost"} if api else {})},
        )
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(probe)
        assert error.value.code == (403 if api else 503)
        assert error.value.headers.get("Connection") != "keep-alive"


@pytest.mark.parametrize("import_enabled", [False, True])
def test_only_the_enabled_native_import_probe_keeps_the_verified_socket_open(import_enabled):
    _, api = configured()
    challenge = "a" * 64
    with running(api, import_enabled=import_enabled) as url:
        port = urlsplit(url).port
        host = f"Host: 127.0.0.1:{port}\r\n"
        for import_header in ("", "X-Tmodel-Import: 1\r\n"):
            with create_connection(("127.0.0.1", port), timeout=2) as sock:
                sock.sendall(
                    (
                        f"GET /host/health?challenge={challenge} HTTP/1.0\r\n"
                        f"{host}{import_header}\r\n"
                    ).encode()
                )
                with HTTPResponse(sock) as response:
                    response.begin()
                    assert response.status == 200
                    assert json.load(response) == api.host_proof(challenge)
                    keep_alive = import_enabled and bool(import_header)
                    assert response.getheader("Connection") == (
                        "keep-alive" if keep_alive else None
                    )
                if keep_alive:
                    sock.sendall(f"GET /health HTTP/1.0\r\n{host}\r\n".encode())
                    with HTTPResponse(sock) as response:
                        response.begin()
                        assert response.status == 200
                        assert json.load(response)["engine"] == "tmodel-engine"
                assert sock.recv(1) == b""
