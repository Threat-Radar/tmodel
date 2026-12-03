#!/usr/bin/env python3
"""Tests for check_model_content.py: a file with no model never reaches linkml-validate,
which would answer "No issues found" (kriishnaa-18's review of #292).

    python3 -B spec/schema/test_check_model_content.py      (CI: schema.yml)
"""

from __future__ import annotations

import contextlib
import io
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_model_content as c  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]

NO_MODEL = {
    "empty": "",
    "only whitespace": "\n  \n",
    "only comments": "# A proposal vector, to be written.\n# Nothing here yet.\n",
    "an empty mapping": "{}\n",
    "a list, not a mapping": "- id: component:a\n",
    "a scalar": "just text\n",
    "collections with no records": "components: []\nassertions: []\n",
    "collections of scalars": "components: [a, b]\n",
}


def write(folder: Path, name: str, text: str) -> Path:
    path = folder / f"{name.replace(' ', '-').replace(',', '')}.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_a_file_with_no_model_is_refused_and_named() -> None:
    with tempfile.TemporaryDirectory() as d:
        for name, text in NO_MODEL.items():
            path = write(Path(d), name, text)
            assert c.problem(path), name
            assert c.main([str(path)]) == 1, name


def test_a_file_that_is_not_yaml_is_refused() -> None:
    with tempfile.TemporaryDirectory() as d:
        path = write(Path(d), "broken", "components: [\n")
        assert "is not YAML" in c.problem(path)


def test_a_model_with_a_record_passes() -> None:
    with tempfile.TemporaryDirectory() as d:
        path = write(Path(d), "model", "# a comment first\ncomponents:\n  - id: component:a\n")
        assert c.problem(path) is None
        assert c.main([str(path)]) == 0


def test_every_committed_vector_and_extraction_file_holds_a_model() -> None:
    files = [
        f
        for f in [*ROOT.glob("spec/vectors/*.yaml"), *ROOT.glob("research/0017-requirements-extraction/*.yaml")]
        if not f.name.endswith(".linkml.yaml")
    ]
    assert files
    assert c.main([str(f) for f in files]) == 0


def test_one_bad_file_among_good_ones_fails_the_step() -> None:
    good = next(ROOT.glob("spec/vectors/pv-*.yaml"))
    with tempfile.TemporaryDirectory() as d:
        bad = write(Path(d), "only comments", NO_MODEL["only comments"])
        assert c.main([str(good), str(bad)]) == 1


def test_no_file_is_a_usage_error() -> None:
    assert c.main([]) == 2


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            test()  # the refusals each test expects are not CI's output
    print(f"{len(tests)} tests passed")
