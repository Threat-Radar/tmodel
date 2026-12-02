"""Shared fixtures for the engine's tests.

`cwe_full` finds MITRE's whole CWE releases for the opt-in whole-release tests (#280).
Set TMODEL_CWE_FULL to one or more of MITRE's `cwec_vX.Y.xml.zip` files, separated by
the path separator (`:` on macOS and Linux). A test asks for its release by version and
is skipped when no named file is that release. A named file that is not a release the
tests know fails every test that asks, so a wrong or damaged download is never a silent
skip.

CI's job for a release also sets TMODEL_CWE_REQUIRE to its version. The run then fails
unless each file in WHOLE_RELEASE_TESTS passed at least as many tests on that release as
it names, so a job whose whole-release tests were skipped, deselected or never written
is never green (kriishnaa-18's review of #308, and the review of its fixes).
"""

import hashlib
import os
from collections import Counter
from pathlib import Path

import pytest

FULL_ENV = "TMODEL_CWE_FULL"
REQUIRE_ENV = "TMODEL_CWE_REQUIRE"
# The CWE releases the library pins, by the SHA-256 of MITRE's zip: the records `cwe`
# (4.20, Threat-Radar/library#21) and `cwe-4-21` (library#52).
CWE_RELEASES = {
    "4.20": "3976f599e5e5200219a3108bb896d06e2a88fbb293369e1883cb423a5e9d7d50",
    "4.21": "5225e2b4976696b5b90b62cdad0ddab4e8898103d61350971e366a377e718862",
}
# The test files CI's job for a release runs, and how many of each file's tests must pass
# on that release: test_cwe_reconcile's two are the lossless check and the wrong-name check.
WHOLE_RELEASE_TESTS = {"test_load_cwe": 1, "test_cwe_relationships": 1, "test_cwe_reconcile": 2}
_digests: dict[Path, str] = {}
_passed: Counter[tuple[str, str]] = Counter()  # (release, test file): tests that passed on it


def _digest(path: Path) -> str:
    if path not in _digests:
        _digests[path] = hashlib.sha256(path.read_bytes()).hexdigest()
    return _digests[path]


@pytest.fixture
def cwe_full(request):
    """`cwe_full("4.21")`: the file TMODEL_CWE_FULL names for that release and its digest."""

    def find(version: str) -> tuple[Path, str]:
        raw = os.environ.get(FULL_ENV, "").split(os.pathsep)
        named = [Path(item.strip()).expanduser() for item in raw if item.strip()]
        for path in named:
            if not path.is_file():
                pytest.fail(f"{FULL_ENV} names {path}, which is not a file")
            if _digest(path) not in CWE_RELEASES.values():
                pytest.fail(
                    f"{FULL_ENV} names {path}, whose SHA-256 {_digest(path)} is none of the "
                    f"CWE releases these tests know ({', '.join(CWE_RELEASES)})"
                )
        for path in named:
            if _digest(path) == CWE_RELEASES[version]:
                request.node.cwe_release = version  # counted once the test has passed
                return path, CWE_RELEASES[version]
        pytest.skip(f"{FULL_ENV} names no file of CWE {version}")

    return find


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """Count a whole-release test once it has passed on its release; one that skips,
    fails or expects to fail after it was given the file does not count."""
    outcome = yield
    report = outcome.get_result()
    release = getattr(item, "cwe_release", None)
    if release and report.when == "call" and report.passed and not hasattr(report, "wasxfail"):
        _passed[(release, item.path.stem)] += 1


def untested_files(required: str) -> list[str]:
    """WHOLE_RELEASE_TESTS' files that passed fewer tests on CWE `required` than they must,
    each with the count, as `test_cwe_reconcile (1 of 2)`."""
    return [
        f"{name} ({_passed[(required, name)]} of {least})"
        for name, least in WHOLE_RELEASE_TESTS.items()
        if _passed[(required, name)] < least
    ]


def pytest_sessionfinish(session, exitstatus):
    """With TMODEL_CWE_REQUIRE set, fail a run in which a whole-release test file passed
    too few tests on that release: skipped, deselected or never written all count as
    missing. A run that failed already keeps its own exit status."""
    required = os.environ.get(REQUIRE_ENV, "").strip()
    if not required:
        return
    missing = untested_files(required)
    if missing:
        reporter = session.config.pluginmanager.get_plugin("terminalreporter")
        if reporter is not None:
            reporter.write_line("")  # past the progress line, which -q leaves open
            reporter.write_line(
                f"error: {REQUIRE_ENV}={required}, but too few tests of CWE {required} "
                f"passed in {', '.join(missing)}",
                red=True,
            )
        if session.exitstatus == pytest.ExitCode.OK:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED
