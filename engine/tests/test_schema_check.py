"""engine.schema_check: the LinkML container check the workspace runs on every save (#288).

spec/schema/compare_schema_check.py compares it with LinkML itself in the schema
workflow; DL-0081 records the results. These tests need no LinkML.
"""

import copy
import datetime as dt
from pathlib import Path

import pytest
import yaml

from engine import core
from engine import schema_check as sc
from engine.load.vector import load_vector_document

VECTORS = core.APPROVED_VECTOR_DIRECTORY
CONTAINERS = {"mvp-": "ExampleModelCore", "pv-": "ExampleModelProposed", "tv-": "ExampleModel"}
CONTAINERS["sdl-"] = "ExampleModelSdl"
CONTAINERS["im-"] = "ExampleModelProposed"  # made by tmodel import-sbom (#281)
CASES = yaml.safe_load(
    (Path(__file__).parent / "fixtures" / "schema-check-cases.yaml").read_text(encoding="utf-8")
)
HEADER = {"id": "https://example.org/case", "name": "case", "default_range": "string"}


def container(root):
    return sc.load_container(VECTORS, root)


def models():
    for path in sorted(VECTORS.glob("*.yaml")):
        if not path.name.endswith(".linkml.yaml"):
            yield path


@pytest.mark.parametrize("path", list(models()), ids=lambda p: p.name)
def test_every_example_fits_its_container(path):
    root = next(r for prefix, r in CONTAINERS.items() if path.name.startswith(prefix))
    assert sc.check(load_vector_document(path), container(root)) == []


@pytest.fixture
def pv01():
    return copy.deepcopy(load_vector_document(VECTORS / "pv-01-can-injection-theft.yaml"))


def problems(doc, root="ExampleModelProposed"):
    return sc.check(doc, container(root))


def test_unknown_collection(pv01):
    pv01["widgets"] = []
    assert problems(pv01)[0].field == "widgets"


def test_unknown_field_on_an_object(pv01):
    pv01["attack_paths"][0]["colour"] = "red"
    found = problems(pv01)
    assert found[0].field == "attack_paths[0].colour"
    assert "no field 'colour'" in found[0].message


def test_enum_value(pv01):
    pv01["attack_paths"][0]["attack_feasibility"] = "extreme"
    found = problems(pv01)
    assert found[0].field == "attack_paths[0].attack_feasibility"
    assert "FeasibilityLevel" in found[0].message


def test_missing_id_is_required(pv01):
    del pv01["attack_paths"][0]["id"]
    assert problems(pv01)[0].message.endswith("requires id")


def test_null_is_absent_for_optional_fields_but_not_required_ones(pv01):
    pv01["attack_paths"][0]["name"] = None
    assert problems(pv01) == []
    pv01["attack_paths"][0]["id"] = None
    assert problems(pv01)[0].field == "attack_paths[0].id"


def test_list_and_scalar_shapes(pv01):
    path = pv01["attack_paths"][0]
    path["steps"] = path["steps"][0]
    path["name"] = ["a", "b"]
    fields = {p.field: p.message for p in problems(pv01)}
    assert fields["attack_paths[0].steps"] == "expected a list"
    assert fields["attack_paths[0].name"] == "expected text"


def test_references_are_ids_not_objects(pv01):
    pv01["attack_paths"][0]["realizes_threat"] = {"id": "threat-instance:x"}
    assert "expected the id of a ThreatInstance" in problems(pv01)[0].message


def test_inlined_impact_vector_is_checked():
    doc = copy.deepcopy(load_vector_document(VECTORS / "mvp-02-automotive-ecu.yaml"))
    doc["risk_scores"][0]["impact"]["safety"] = "catastrophic"
    found = problems(doc, "ExampleModelCore")
    assert found[0].field == "risk_scores[0].impact.safety"


def test_any_of_reference_accepts_any_listed_class():
    slot = sc.Slot("targets", "string", False, False, False, any_of=("Component", "Asset"))
    out = []
    sc._check_value(7, slot, "x", container("ExampleModelProposed"), out, 20)
    assert out[0].message == "expected the id of a Component or Asset"


@pytest.fixture
def tv():
    return copy.deepcopy(load_vector_document(VECTORS / "tv-software-auth-service.yaml"))


@pytest.mark.parametrize(
    ("value", "valid"),
    [
        ("2026-10-20", True),
        ("2024-02-29", True),
        (dt.date(2026, 10, 20), False),  # an unquoted YAML date is a date, not text
        ("2023-02-29", False),
        ("20261020", False),
        ("2026-W43-2", False),
        ("2026-10-20T10:00:00Z", False),
        ("20 October", False),
    ],
)
def test_dates_are_text_in_the_form_yyyy_mm_dd(tv, value, valid):
    tv["gates"][0]["planned_date"] = value
    assert (problems(tv, "ExampleModel") == []) is valid


@pytest.mark.parametrize(
    ("value", "valid"),
    [
        ("2026-11-27T10:00:00Z", True),
        ("2026-11-27t10:00:00z", True),  # RFC 3339 allows lower case
        ("2026-11-27T10:00:00.25+05:30", True),
        ("2026-11-27T10:00:00", False),  # no offset
        ("2026-11-27", False),
        ("2026-11-27 10:00:00Z", False),
        ("2026-11-27T10:00Z", False),
        ("2026-11-27T10:00:60Z", False),
        ("2026-02-30T10:00:00Z", False),
        (dt.datetime(2025, 2, 12, 16, 12, 7), False),  # unquoted 2025-02-12 16:12:07
        ("yesterday", False),
    ],
)
def test_datetimes_are_rfc_3339_text_with_an_offset(tv, value, valid):
    tv["threat_models"][0]["created"] = value
    found = problems(tv, "ExampleModel")
    assert (found == []) is valid
    if not valid:
        assert found[0].field == "threat_models[0].created"


def test_an_unquoted_date_says_to_quote_it(tv):
    tv["gates"][0]["planned_date"] = dt.date(2026, 10, 20)
    assert "put it in quotes" in problems(tv, "ExampleModel")[0].message


@pytest.mark.parametrize(("value", "valid"), [(1, True), (1.0, True), (1.5, False), (True, False)])
def test_a_whole_number_float_is_an_integer(tv, value, valid):
    tv["gates"][0]["order"] = value  # as in JSON Schema
    assert (problems(tv, "ExampleModel") == []) is valid


def test_a_view_may_be_any_concrete_subclass_of_view(tv):
    tv["views"] = [{"id": "view:x", "owner": "party:x"}]  # owner is a GovernedView field
    assert problems(tv, "ExampleModel") == []
    tv["views"][0]["colour"] = "red"
    assert problems(tv, "ExampleModel")[0].field == "views[0].colour"


@pytest.mark.parametrize(
    ("case", "document"),
    [(case, each) for case in CASES for each in case["documents"]],
    ids=lambda v: v["name"] if "schema" in v else str(v["doc"]),
)
def test_linkml_features_the_containers_do_not_use_yet(tmp_path, case, document):
    path = tmp_path / "schema.linkml.yaml"
    path.write_text(yaml.safe_dump({**HEADER, "imports": ["linkml:types"], **case["schema"]}))
    assert (sc.check(document["doc"], sc.load_schema(path, "Root")) == []) is document["valid"]


def schema_error(tmp_path, text):
    path = tmp_path / "schema.linkml.yaml"
    path.write_text(text)
    with pytest.raises(sc.SchemaError) as raised:
        sc.load_schema(path, "Root")
    return str(raised.value)


ROOT = {"Root": {"tree_root": True, "attributes": {}}}


@pytest.mark.parametrize(
    ("schema", "message"),
    [
        (
            {
                "classes": {
                    "Root": {
                        "tree_root": True,
                        "attributes": {
                            "things": {"range": "Thing", "multivalued": True, "inlined": True}
                        },
                    },
                    "Thing": {"slots": ["id"]},
                },
                "slots": {"id": {"identifier": True}},
            },
            "inlined as a dictionary",
        ),
        (
            {
                "classes": {
                    "Root": {
                        "tree_root": True,
                        "attributes": {"at": {"any_of": [{"range": "integer", "required": True}]}},
                    }
                }
            },
            "any_of: unsupported LinkML keys ['required']",
        ),
        (
            {"classes": {**ROOT, "Thing": {"mixins": ["Other"]}}},
            "unsupported LinkML keys ['mixins']",
        ),
        ({"classes": {**ROOT, "Thing": {"is_a": "Missing"}}}, "unknown parent Missing"),
        (
            {
                "classes": {"Root": {"tree_root": True, "slots": ["id"]}},
                "slots": {"id": {"identifier": "yes"}},
            },
            "must be true or false",
        ),
        ({"classes": ["Root"]}, "classes: expected a mapping"),
    ],
    ids=["dict-form", "any_of-keys", "mixins", "is_a", "flag", "classes"],
)
def test_a_schema_outside_the_subset_fails_at_load(tmp_path, schema, message):
    text = yaml.safe_dump({**HEADER, "imports": ["linkml:types"], **schema})
    assert message in schema_error(tmp_path, text)


@pytest.mark.parametrize("text", ["", "# only a comment\n", "- a\n- list\n", "a: [unclosed\n"])
def test_an_empty_or_unreadable_schema_fails_at_load(tmp_path, text):
    assert schema_error(tmp_path, text)


def test_a_container_must_declare_its_default_range(tmp_path):
    header = {k: v for k, v in HEADER.items() if k != "default_range"}
    text = yaml.safe_dump({**header, "classes": ROOT})
    assert "declare default_range: string" in schema_error(tmp_path, text)


def test_core_container_refuses_proposed_collections(pv01):
    assert any(p.field == "data_flows" for p in problems(pv01, "ExampleModelCore"))


def test_problem_count_is_capped(pv01):
    for party in pv01["parties"]:
        party["colour"] = "red"
    assert len(sc.check(pv01, container("ExampleModelProposed"), limit=3)) == 3


def test_unsupported_linkml_feature_fails_loudly(tmp_path):
    (tmp_path / "schema").mkdir()
    vectors = tmp_path / "vectors"
    vectors.mkdir()
    (tmp_path / "schema" / "tmodel-object-model.linkml.yaml").write_text(
        yaml.safe_dump(
            {
                "id": "x",
                "name": "x",
                "classes": {"Thing": {"slots": ["id"]}},
                "slots": {"id": {"identifier": True, "pattern": "^x"}},
            }
        )
    )
    (vectors / sc.CONTAINER_FILES["ExampleModelCore"]).write_text(
        yaml.safe_dump(
            {
                "id": "c",
                "name": "c",
                "default_range": "string",
                "imports": ["linkml:types", "../schema/tmodel-object-model.linkml"],
                "classes": {
                    "ExampleModelCore": {
                        "tree_root": True,
                        "attributes": {"things": {"range": "Thing", "multivalued": True}},
                    }
                },
            }
        )
    )
    with pytest.raises(sc.SchemaError, match="pattern"):
        sc.load_container(vectors, "ExampleModelCore")
