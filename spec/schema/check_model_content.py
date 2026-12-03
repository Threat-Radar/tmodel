#!/usr/bin/env python3
"""Refuse a model file that holds no model: empty, comments only, or no records.

linkml-validate answers "No issues found" for a file with no content, so an empty or a
comments-only vector would pass the schema workflow (kriishnaa-18's review of #292).
This runs before it, on every example vector and extraction file:

    python3 spec/schema/check_model_content.py FILE...      (CI: schema.yml)

A file holds a model when it reads as a mapping of collections, at least one of which
holds a record (an object). Exit 0 when every file does; 1, naming each one that does
not and why; 2 when no file is named.
"""

from __future__ import annotations

import sys
from pathlib import Path

import yaml


def problem(path: Path) -> str | None:
    """Why the file at `path` holds no model, or None when it holds one."""
    try:
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        return f"cannot be read ({exc})"
    except yaml.YAMLError as exc:
        return f"is not YAML ({type(exc).__name__})"
    if doc is None:
        return "holds no model: it is empty, or only comments"
    if not isinstance(doc, dict):
        return "holds no model: it is not a mapping of collections"
    if not any(
        isinstance(items, list) and any(isinstance(item, dict) for item in items)
        for items in doc.values()
    ):
        return "holds no model: none of its collections holds a record"
    return None


def main(argv: list[str]) -> int:
    if not argv:
        print("usage: check_model_content.py FILE...", file=sys.stderr)
        return 2
    found = [(name, why) for name in argv if (why := problem(Path(name)))]
    for name, why in found:
        print(f"{name}: {why}", file=sys.stderr)
    if not found:
        print(f"{len(argv)} file(s) hold a model")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
