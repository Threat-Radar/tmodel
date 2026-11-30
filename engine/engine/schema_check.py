"""Check a model document against an example container's LinkML schema (#288).

CI validates the example models with `linkml-validate` (spec/vectors/README.md), but
LinkML is too large to bundle into the app (engine/pyproject.toml). The workspace
still has to check every saved version against the schema, so this reads the same
container and object-model YAML and applies the part of LinkML they use, as
`linkml-validate` 1.12.1 does: it validates against the JSON Schema that LinkML
generates, with every class closed (an unknown key is an error).

- Classes: `is_a`, `abstract`, `slots`, `attributes` and `slot_usage`. A slot is the
  closest class's attribute, or else the schema slot, with every ancestor's
  `slot_usage` applied from the root class down (LinkML's induced slot).
- Slots: `range`, `any_of` (of ranges only), `multivalued`, `inlined`,
  `inlined_as_list`, `required` and `identifier`.
- A class range is inlined if the slot says so or the class has no identifier; an
  inlined value may be any concrete subclass. Otherwise the value is the identifier,
  and whether it resolves is the model graph's check
  (`engine.model_graph.project_model_graph`).
- Types: `string`, `uriorcurie`, `boolean`, `integer` (a whole-number float passes,
  as in JSON Schema), `date` (text, YYYY-MM-DD) and `datetime` (text, RFC 3339 with
  an offset). An unquoted YAML date is not text, so neither passes it.

A schema feature outside that set raises SchemaError when the container is loaded,
so a schema change cannot silently weaken the check. DL-0081 records the comparison
with linkml-validate, and spec/schema/check_bundled_schema_check.py repeats it in CI.
"""

from __future__ import annotations

import calendar
import datetime as dt
import re
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import yaml

# The example containers the workspace can store, by tree-root class (spec/vectors/README.md).
CONTAINER_FILES = {
    "ExampleModelCore": "example-container-core.linkml.yaml",
    "ExampleModelProposed": "example-container-proposed.linkml.yaml",
    "ExampleModel": "example-container.linkml.yaml",
    "ExampleModelSdl": "example-container-sdl.linkml.yaml",
}
BUILTIN_IMPORTS = frozenset({"linkml:types"})
TYPES = frozenset({"string", "integer", "boolean", "date", "datetime", "uriorcurie"})
CLASS_KEYS = frozenset(
    {"description", "slots", "is_a", "slot_usage", "abstract", "attributes", "tree_root"}
)
SLOT_KEYS = frozenset(
    {
        "description",
        "range",
        "multivalued",
        "inlined",
        "inlined_as_list",
        "required",
        "any_of",
        "identifier",
        "examples",
    }
)
ANY_OF_KEYS = frozenset({"range"})
FLAGS = ("multivalued", "inlined", "inlined_as_list", "required", "identifier")
ENUM_KEYS = frozenset({"description", "permissible_values"})
# Schema-level keys that do not change what a document may contain.
SCHEMA_KEYS = frozenset(
    {
        "id",
        "name",
        "title",
        "description",
        "version",
        "status",
        "annotations",
        "prefixes",
        "default_prefix",
        "default_range",
        "imports",
        "classes",
        "slots",
        "enums",
    }
)
DEFAULT_RANGE = "string"

# jsonschema's "date" format, and the rfc3339-validator pattern behind its "date-time"
# format, which it applies to the upper-cased text. `$` also matches before a final
# newline, as there.
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$", re.ASCII)
_DATETIME = re.compile(
    r"""^(\d{4})-(0[1-9]|1[0-2])-(\d{2})T(?:[01]\d|2[0123]):(?:[0-5]\d):(?:[0-5]\d)(?:\.\d+)?
    (?:Z|[+-](?:[01]\d|2[0123]):[0-5]\d)$""",
    re.VERBOSE | re.ASCII,
)


class SchemaError(RuntimeError):
    """The schema uses a LinkML feature this checker does not implement."""


@dataclass(frozen=True)
class Problem:
    field: str
    message: str


@dataclass(frozen=True)
class Slot:
    name: str
    range: str
    multivalued: bool
    inlined: bool  # `inlined` or `inlined_as_list`; a class with no identifier is inlined anyway
    required: bool
    identifier: bool = False
    any_of: tuple[str, ...] = ()  # the value fits one; each is inlined only if it has no identifier
    as_list: bool = False  # inlined_as_list


class Container:
    """One container's classes, slots and enums, merged across its imports."""

    def __init__(self, root: str, classes: dict, slots: dict, enums: dict) -> None:
        self.root = root
        self._classes = classes
        self._slots = slots
        self._enums = enums
        self._induced: dict[str, dict[str, Slot]] = {}
        self._children: dict[str, list[str]] = {name: [] for name in classes}
        for name, defn in classes.items():
            _known_keys(_mapping(defn, f"class {name}"), CLASS_KEYS, f"class {name}")
            parent = (defn or {}).get("is_a")
            if parent is not None:
                if parent not in classes:
                    raise SchemaError(f"class {name}: unknown parent {parent}")
                self._children[parent].append(name)
        for name in classes:
            self.slots_of(name)  # resolve every class now, so a bad schema fails at load
        for name in classes:
            for slot in self.slots_of(name).values():
                self._check_slot(name, slot)

    def slots_of(self, class_name: str) -> dict[str, Slot]:
        if class_name not in self._induced:
            self._induced[class_name] = {
                name: self._slot(class_name, name, raw)
                for name, raw in self._raw_slots(class_name).items()
            }
        return self._induced[class_name]

    def _lineage(self, class_name: str) -> list[str]:
        """The class, then its parent, up to the root class."""
        lineage: list[str] = []
        name: str | None = class_name
        while name is not None:
            if name in lineage:
                raise SchemaError(f"{class_name}: is_a cycle")
            if name not in self._classes:
                raise SchemaError(f"unknown class {name}")
            lineage.append(name)
            name = (self._classes[name] or {}).get("is_a")
        return lineage

    def _raw_slots(self, class_name: str) -> dict[str, dict]:
        """Each slot of a class as LinkML induces it (SchemaView.induced_slot)."""
        lineage = self._lineage(class_name)
        defns = [self._classes[name] or {} for name in lineage]
        names: list[str] = []
        for defn, owner in zip(defns, lineage, strict=True):
            listed = defn.get("slots") or []
            if not isinstance(listed, list):
                raise SchemaError(f"class {owner}: slots must be a list")
            for name in [*listed, *_mapping(defn.get("attributes"), f"{owner} attributes")]:
                if name not in names:
                    names.append(name)
        merged: dict[str, dict] = {}
        for name in names:
            # The closest class's attribute, or else the schema slot ...
            owners = [d for d in defns if name in _mapping(d.get("attributes"), name)]
            if owners:
                base = owners[0]["attributes"][name]
            elif name in self._slots:
                base = self._slots[name]
            else:
                raise SchemaError(f"class {class_name}: unknown slot {name}")
            raw = dict(_mapping(base, f"slot {name}"))
            # ... then each ancestor's slot_usage, from the root class down; an empty value
            # (null, [] or {}) changes nothing, as in LinkML.
            for defn in reversed(defns):
                usage = _mapping(_mapping(defn.get("slot_usage"), "slot_usage").get(name), name)
                raw.update(
                    {k: v for k, v in usage.items() if v is not None and v != [] and v != {}}
                )
            merged[name] = raw
        for defn, owner in zip(defns, lineage, strict=True):
            for name in _mapping(defn.get("slot_usage"), "slot_usage"):
                if name not in merged:
                    raise SchemaError(f"class {owner}: slot_usage for unknown slot {name}")
        return merged

    def _slot(self, class_name: str, name: str, raw: Mapping[str, Any]) -> Slot:
        what = f"slot {class_name}.{name}"
        _known_keys(raw, SLOT_KEYS, what)
        for flag in FLAGS:
            if raw.get(flag) is not None and not isinstance(raw[flag], bool):
                raise SchemaError(f"{what}: {flag} must be true or false")
        alternatives = raw.get("any_of") or []
        if not isinstance(alternatives, list):
            raise SchemaError(f"{what}: any_of must be a list")
        any_of = []
        for alt in alternatives:
            _known_keys(_mapping(alt, what), ANY_OF_KEYS, f"{what} any_of")
            if not isinstance(alt.get("range"), str):
                raise SchemaError(f"{what}: each any_of needs a range")
            any_of.append(alt["range"])
        kind = raw.get("range") or DEFAULT_RANGE
        for each in (kind, *any_of):
            if not isinstance(each, str) or not (
                each in TYPES or each in self._classes or each in self._enums
            ):
                raise SchemaError(f"{what}: unknown range {each}")
        identifier = bool(raw.get("identifier"))
        return Slot(
            name=name,
            range=kind,
            multivalued=bool(raw.get("multivalued")),
            inlined=bool(raw.get("inlined") or raw.get("inlined_as_list")),
            required=bool(raw.get("required")) or identifier,
            identifier=identifier,
            any_of=tuple(any_of),
            as_list=bool(raw.get("inlined_as_list")),
        )

    def _check_slot(self, class_name: str, slot: Slot) -> None:
        what = f"slot {class_name}.{slot.name}"
        for kind in (slot.range, *slot.any_of):
            if self.is_class(kind) and (key := self.identifier_of(kind)) is not None:
                if key.range not in TYPES or key.multivalued:
                    raise SchemaError(f"class {kind}: its identifier must be one value of a type")
        if (
            slot.multivalued
            and slot.inlined
            and not slot.as_list
            and self.is_class(slot.range)
            and self.identifier_of(slot.range) is not None
        ):
            # LinkML then expects a mapping keyed by identifier, not a list.
            raise SchemaError(f"{what}: inlined as a dictionary; use inlined_as_list")

    def is_class(self, name: str) -> bool:
        return name in self._classes

    def identifier_of(self, class_name: str) -> Slot | None:
        return next((s for s in self.slots_of(class_name).values() if s.identifier), None)

    def is_inlined(self, kind: str, inlined: bool) -> bool:
        """LinkML's rule: inlined if the slot says so, or if the class has no identifier."""
        return inlined or self.identifier_of(kind) is None

    def concrete_forms(self, class_name: str) -> list[str]:
        """What an inlined value of this class may be: it and its subclasses, not abstract."""
        found, queue = [], [class_name]
        while queue:
            name = queue.pop(0)
            if name not in found:
                found.append(name)
                queue += self._children[name]
        concrete = [n for n in found if not (self._classes[n] or {}).get("abstract")]
        return concrete or [class_name]

    def enum_values(self, name: str) -> frozenset[str] | None:
        if name not in self._enums:
            return None
        return frozenset(str(v) for v in (self._enums[name].get("permissible_values") or {}))


def check(document: Any, container: Container, limit: int = 20) -> list[Problem]:
    """Every way `document` breaks the container's schema, up to `limit`, in document order."""
    problems: list[Problem] = []
    _check_object(document, container.root, "", container, problems, limit)
    return problems[:limit]


def _check_object(
    value: Any, class_name: str, where: str, c: Container, out: list[Problem], limit: int
) -> None:
    if not isinstance(value, Mapping):
        out.append(Problem(where or "model", f"expected an object ({class_name})"))
        return
    slots = c.slots_of(class_name)
    for key in value:
        if len(out) >= limit:
            return
        if not isinstance(key, str) or key not in slots:
            out.append(Problem(_join(where, str(key)), f"{class_name} has no field {key!r}"))
    for name, slot in slots.items():
        if len(out) >= limit:
            return
        field = _join(where, name)
        if name not in value or value[name] is None:
            if slot.required:
                out.append(Problem(field, f"{class_name} requires {name}"))
            continue
        item = value[name]
        if slot.multivalued:
            if not isinstance(item, list):
                out.append(Problem(field, "expected a list"))
                continue
            for index, element in enumerate(item):
                _check_value(element, slot, f"{field}[{index}]", c, out, limit)
        else:
            _check_value(item, slot, field, c, out, limit)


def _check_value(
    value: Any, slot: Slot, where: str, c: Container, out: list[Problem], limit: int
) -> None:
    if len(out) >= limit:
        return
    if value is None:
        out.append(Problem(where, "expected a value, not null"))
        return
    if not slot.any_of:
        out.extend(_fit(value, slot.range, slot.inlined, where, c, limit))
        return
    # With any_of, a range other than the default constrains the value as well.
    if slot.range != DEFAULT_RANGE:
        own = _fit(value, slot.range, slot.inlined, where, c, limit)
        if own:
            out.extend(own)
            return
    failures = []
    for kind in slot.any_of:
        attempt = _fit(value, kind, False, where, c, limit)
        if not attempt:
            return
        failures.append(attempt)
    if all(c.is_class(k) and not c.is_inlined(k, False) for k in slot.any_of):
        names = " or ".join(slot.any_of)
        out.append(Problem(where, f"expected the id of a {names}"))
    else:
        out.extend(min(failures, key=len))


def _fit(
    value: Any, kind: str, inlined: bool, where: str, c: Container, limit: int
) -> list[Problem]:
    """How `value` fails to be one `kind`; empty if it is one."""
    if c.is_class(kind) and c.is_inlined(kind, inlined):
        failures = []
        for form in c.concrete_forms(kind):  # LinkML takes any concrete subclass here
            attempt: list[Problem] = []
            _check_object(value, form, where, c, attempt, limit)
            if not attempt:
                return []
            failures.append(attempt)
        return min(failures, key=len)
    if c.is_class(kind):
        key = c.identifier_of(kind)
        if key is None or not _is_type(value, key.range):
            return [Problem(where, f"expected the id of a {kind}")]
        return []
    if (values := c.enum_values(kind)) is not None:
        if not isinstance(value, str) or value not in values:
            allowed = ", ".join(sorted(values))
            return [Problem(where, f"{value!r} is not a {kind} value ({allowed})")]
        return []
    if not _is_type(value, kind):
        message = f"expected {_TYPE_NAMES[kind]}"
        if kind in ("date", "datetime") and isinstance(value, dt.date):
            message += "; put it in quotes, since YAML reads an unquoted date as a date, not text"
        return [Problem(where, message)]
    return []


_TYPE_NAMES = {
    "string": "text",
    "uriorcurie": "a URI or CURIE",
    "integer": "a whole number",
    "boolean": "true or false",
    "date": "a date as text (YYYY-MM-DD)",
    "datetime": "a date and time as text, with a time zone (RFC 3339, like 2026-11-27T10:00:00Z)",
}


def _is_type(value: Any, kind: str) -> bool:
    if kind in ("string", "uriorcurie"):
        return isinstance(value, str)
    if kind == "integer":
        if isinstance(value, bool):
            return False
        return isinstance(value, int) or (isinstance(value, float) and value.is_integer())
    if kind == "boolean":
        return isinstance(value, bool)
    if kind == "date":
        return isinstance(value, str) and bool(_DATE.fullmatch(value)) and _is_date(value)
    if kind == "datetime":
        return isinstance(value, str) and _is_datetime(value.upper())
    raise SchemaError(f"unknown type {kind}")


def _is_date(text: str) -> bool:
    try:
        dt.date.fromisoformat(text)
    except ValueError:
        return False
    return True


def _is_datetime(text: str) -> bool:
    match = _DATETIME.match(text)
    if match is None:
        return False
    year, month, day = map(int, match.groups())
    return year != 0 and 1 <= day <= calendar.monthrange(year, month)[1]


def _join(where: str, name: str) -> str:
    return f"{where}.{name}" if where else name


def _mapping(value: Any, what: str) -> Mapping[str, Any]:
    """A schema mapping, where YAML's empty value means an empty one."""
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise SchemaError(f"{what}: expected a mapping")
    return value


def _known_keys(defn: Mapping[str, Any], allowed: frozenset[str], what: str) -> None:
    unknown = set(defn) - allowed
    if unknown:
        raise SchemaError(f"{what}: unsupported LinkML keys {sorted(unknown, key=str)}")


@cache
def load_container(vector_directory: Path, root: str) -> Container:
    """The container whose tree root is `root`, read from `vector_directory`."""
    if root not in CONTAINER_FILES:
        raise SchemaError(f"unknown container {root}")
    return load_schema(vector_directory / CONTAINER_FILES[root], root)


def load_schema(path: Path, root: str) -> Container:
    """The schema at `path`, with its imports, checked from its tree-root class `root`."""
    classes: dict = {}
    slots: dict = {}
    enums: dict = {}
    schemas = _schemas(path, ())
    if schemas[-1].get("default_range") != DEFAULT_RANGE:
        raise SchemaError(f"{path.name}: declare default_range: {DEFAULT_RANGE}")
    for schema in schemas:
        _known_keys(schema, SCHEMA_KEYS, "schema")
        if (schema.get("default_range") or DEFAULT_RANGE) != DEFAULT_RANGE:
            raise SchemaError(f"only default_range: {DEFAULT_RANGE} is supported")
        for name, defn in _mapping(schema.get("enums"), "enums").items():
            defn = _mapping(defn, f"enum {name}")
            _known_keys(defn, ENUM_KEYS, f"enum {name}")
            _mapping(defn.get("permissible_values"), f"enum {name} permissible_values")
            enums[name] = defn
        classes.update(_mapping(schema.get("classes"), "classes"))
        slots.update(_mapping(schema.get("slots"), "slots"))
    if not isinstance(classes.get(root), Mapping) or not classes[root].get("tree_root"):
        raise SchemaError(f"{root}: not a tree root")
    return Container(root, classes, slots, enums)


def _schemas(path: Path, seen: tuple[Path, ...]) -> list[dict]:
    """The schema at `path` after everything it imports, imports first."""
    path = path.resolve()
    if path in seen:
        return []
    try:
        schema = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise SchemaError(f"cannot read schema {path.name}") from exc
    if not isinstance(schema, dict):
        raise SchemaError(f"{path.name}: not a LinkML schema")
    imports = schema.get("imports") or []
    if not isinstance(imports, list):
        raise SchemaError(f"{path.name}: imports must be a list")
    found: list[dict] = []
    for name in imports:
        if name in BUILTIN_IMPORTS:
            continue
        if not isinstance(name, str):
            raise SchemaError(f"{path.name}: unsupported import {name!r}")
        found += _schemas(path.parent / f"{name}.yaml", (*seen, path))
    return [*found, schema]
