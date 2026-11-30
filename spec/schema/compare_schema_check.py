#!/usr/bin/env python3
"""The app's schema check gives linkml-validate's verdict (#288, DL-0081).

Without LinkML, project saves check models with engine/engine/schema_check.py, a
reading of the LinkML subset our containers use. This compares the two, as the
workspace runs LinkML (JsonschemaValidationPlugin, closed):

1. engine/tests/fixtures/schema-check-cases.yaml: small schemas for the features
   today's containers do not use. LinkML and the engine must both give each
   document's recorded verdict.
2. Edited copies of every example vector: each field of one object per collection
   set to each probe value (wrong types, dates and times written many ways, enum
   values), removed, or joined by an unknown or a subclass's field. The fields come
   from LinkML's SchemaView, not from the code under test.

    python3 -B spec/schema/compare_schema_check.py      (CI: schema.yml)

Exit 0 when every verdict agrees; 1, listing up to 30 disagreements.
"""

from __future__ import annotations

import copy
import datetime as dt
import sys
import tempfile
from pathlib import Path

import yaml
from linkml.validator import Validator
from linkml.validator.plugins import JsonschemaValidationPlugin
from linkml_runtime.utils.schemaview import SchemaView

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "engine"))
from engine import schema_check as sc  # noqa: E402

VECTORS = REPO / "spec" / "vectors"
CASES = REPO / "engine" / "tests" / "fixtures" / "schema-check-cases.yaml"
PREFIXES = {
    "mvp-": "ExampleModelCore",
    "pv-": "ExampleModelProposed",
    "tv-": "ExampleModel",
    "sdl-": "ExampleModelSdl",
}
UTC = dt.UTC
# Only what a save can hold (model_workspace._plain): text, finite numbers, true or
# false, null, dates, lists and mappings.
PROBES = [
    *(None, "", "text", 0, 1, -3, 1.0, -0.0, 1.5, 1e20, 2**64, True, False),
    *([], ["x"], [1], [None], [{}], {}, {"id": "x"}, {"x": 1}),
    dt.date(2026, 11, 27),
    dt.datetime(2026, 11, 27, 10, 0),
    dt.datetime(2026, 11, 27, 10, 0, tzinfo=UTC),
    *("2026-11-27", "2024-02-29", "2023-02-29", "2026-02-30", "2026-13-01", "0000-01-01"),
    *("2026-11-27\n", " 2026-11-27", "20261127", "2026-W48-1", "2026-1-27", "２０２６-11-27"),
    *("2026-11-27T10:00:00", "2026-11-27T10:00:00Z", "2026-11-27t10:00:00z"),
    *("2026-11-27 10:00:00Z", "2026-11-27T10:00:00+01:00", "2026-11-27T10:00:00.123-05:30"),
    *("2024-02-29T00:00:00Z", "2026-02-30T10:00:00Z", "0000-01-01T00:00:00Z"),
    *("2026-11-27T24:00:00Z", "2026-11-27T10:00:60Z", "2026-11-27T10:00:00Z\n"),
    *("2026-11-27T10:00Z", "2026-11-27T10:00:00+0100", "2026-11-27T10:00:00,5Z"),
    *("2026-11-27T10:00:00+24:00", "2026-11-27T10:00:00-23:59", "2026-11-27T10:00:00ſ"),
]


def linkml_valid(validator: Validator, document: dict, root: str) -> bool:
    results = validator.validate(document, root).results
    return not any(getattr(r.severity, "value", r.severity) in ("ERROR", "FATAL") for r in results)


def fixture_disagreements() -> list[str]:
    found = []
    for case in yaml.safe_load(CASES.read_text(encoding="utf-8")):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "schema.linkml.yaml"
            schema = {"id": "https://example.org/case", "name": "case", "default_range": "string"}
            path.write_text(
                yaml.safe_dump({**schema, "imports": ["linkml:types"], **case["schema"]})
            )
            validator = Validator(
                str(path), validation_plugins=[JsonschemaValidationPlugin(closed=True)]
            )
            container = sc.load_schema(path, "Root")
            for each in case["documents"]:
                verdicts = {
                    "LinkML": linkml_valid(validator, each["doc"], "Root"),
                    "the engine": not sc.check(each["doc"], container),
                }
                for who, valid in verdicts.items():
                    if valid != each["valid"]:
                        found.append(f"{case['name']}: {who} says {valid} for {each['doc']}")
    return found


def edited_copies(document: dict, view: SchemaView, root: str):
    """(label, one-collection model) pairs."""
    yield "unchanged", document
    for collection in view.class_slots(root):
        for probe in (None, {}, "x", [None], [1], [{}], [[]]):
            yield f"{collection}={probe!r}", {collection: probe}
        kind = view.induced_slot(collection, root).range
        if kind not in view.all_classes():
            continue
        forms = view.class_descendants(kind, reflexive=True)
        own = view.class_slots(kind)
        fields = list(dict.fromkeys(f for form in forms for f in view.class_slots(form)))
        items = document.get(collection)
        seeds = [o for o in (items if isinstance(items, list) else [])[:1] if isinstance(o, dict)]
        seeds.append({"id": f"seed:{collection}"} if view.get_identifier_slot(kind) else {})
        for n, seed in enumerate(seeds):
            where = f"{collection}[{n}]"
            for field in dict.fromkeys([*seed, *fields]):
                owner = next((f for f in forms if field in view.class_slots(f)), kind)
                slot = view.induced_slot(field, owner) if field in view.class_slots(owner) else None
                for probe in _probes(view, slot):
                    yield f"{where}.{field}={probe!r}", {collection: [{**seed, field: probe}]}
                yield (
                    f"{where} without {field}",
                    {collection: [{k: v for k, v in seed.items() if k != field}]},
                )
                if slot and slot.range in view.all_classes() and view.is_inlined(slot):
                    inner = seed.get(field) if isinstance(seed.get(field), dict) else {}
                    for sub in [*view.class_slots(slot.range), "colour"]:
                        sub_slot = view.induced_slot(sub, slot.range) if sub != "colour" else None
                        for probe in _probes(view, sub_slot)[:40]:
                            edited = {**seed, field: {**inner, sub: probe}}
                            yield f"{where}.{field}.{sub}={probe!r}", {collection: [edited]}
            for extra in ["colour", *(f for f in fields if f not in own)]:
                yield f"{where} with {extra}", {collection: [{**seed, extra: "x"}]}


def _probes(view: SchemaView, slot) -> list:
    if slot is not None and slot.range in view.all_enums():
        return [*PROBES, *view.get_enum(slot.range).permissible_values]
    return PROBES


def example_disagreements() -> tuple[int, list[str]]:
    found, seen = [], set()
    for root, name in sc.CONTAINER_FILES.items():
        path = VECTORS / name
        validator = Validator(
            str(path), validation_plugins=[JsonschemaValidationPlugin(closed=True)]
        )
        view = SchemaView(str(path))
        container = sc.load_container(VECTORS, root)
        prefixes = [p for p, r in PREFIXES.items() if r == root]
        for vector in sorted(VECTORS.glob("*.yaml")):
            if vector.name.endswith(".linkml.yaml") or not vector.name.startswith(tuple(prefixes)):
                continue
            document = yaml.safe_load(vector.read_text(encoding="utf-8"))
            for label, model in edited_copies(document, view, root):
                key = (root, repr(model))
                if key in seen:
                    continue
                seen.add(key)
                model = copy.deepcopy(model)
                linkml, engine = (
                    linkml_valid(validator, model, root),
                    not sc.check(model, container),
                )
                if linkml != engine:
                    verdict = "accepts" if linkml else "refuses"
                    found.append(f"{vector.name} {label}: LinkML {verdict}, the engine does not")
    return len(seen), found


def main() -> int:
    fixtures = fixture_disagreements()
    count, examples = example_disagreements()
    print(f"schema-check-cases.yaml: {len(fixtures)} disagreements")
    print(f"edited copies of the examples: {count} models, {len(examples)} disagreements")
    for line in (fixtures + examples)[:30]:
        print(f"  {line}")
    return 1 if fixtures or examples else 0


if __name__ == "__main__":
    sys.exit(main())
