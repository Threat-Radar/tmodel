"""Shared fixtures for the engine's tests.

`cwe_full` finds MITRE's whole CWE releases for the opt-in whole-release tests (#280).
Set TMODEL_CWE_FULL to one or more of MITRE's `cwec_vX.Y.xml.zip` files, separated by
the path separator (`:` on macOS and Linux). A test asks for its release by version and
is skipped when no named file is that release. A named file that is not a release the
tests know fails every test that asks, so a wrong or damaged download is never a silent
skip.
"""

import hashlib
import os
from pathlib import Path

import pytest

FULL_ENV = "TMODEL_CWE_FULL"
# The CWE releases the library pins, by the SHA-256 of MITRE's zip: the records `cwe`
# (4.20, Threat-Radar/library#21) and `cwe-4-21` (library#52).
CWE_RELEASES = {
    "4.20": "3976f599e5e5200219a3108bb896d06e2a88fbb293369e1883cb423a5e9d7d50",
    "4.21": "5225e2b4976696b5b90b62cdad0ddab4e8898103d61350971e366a377e718862",
}
_digests: dict[Path, str] = {}


def _digest(path: Path) -> str:
    if path not in _digests:
        _digests[path] = hashlib.sha256(path.read_bytes()).hexdigest()
    return _digests[path]


@pytest.fixture
def cwe_full():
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
                return path, CWE_RELEASES[version]
        pytest.skip(f"{FULL_ENV} names no file of CWE {version}")

    return find
