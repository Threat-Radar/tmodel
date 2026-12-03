"""The CWE import's reconciliation (#146): the file read twice, and every loss named.

Runs on the CWE sample (`fixtures/cwe/`, 12 entries and 3 references copied verbatim
from CWE 4.20), which the import keeps whole, and on imports that are made to lose one
thing, which the report must name. Set TMODEL_CWE_FULL to MITRE's cwec_v4.20.xml.zip,
cwec_v4.21.xml.zip or both, separated by `:`, to check each whole release, and that its
committed report is the one the release gives (`conftest.py`).
"""

import dataclasses
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import MappingProxyType

import pytest
import yaml

from engine.load import cwe, cwe_reconcile
from engine.load.cwe_reconcile import main, reconcile, to_markdown
from engine.load.library import load_library

TESTS = Path(__file__).resolve().parent
SAMPLE = TESTS / "fixtures" / "cwe" / "cwec_v4.20-sample.xml"
SAMPLE_SHA256 = "e26b565b22747a93e88a999f24d1578299e53d6669011bb9c015e690fef26b43"
REPORTS = TESTS.parents[1] / "design-log" / "0058-cwe-reconciliation"  # report-cwe-<version>.md


@pytest.fixture(scope="module")
def report():
    return reconcile(SAMPLE, SAMPLE_SHA256)


def _losing(monkeypatch, change):
    """Make the import lose something: `change` takes the catalog and returns the one served."""
    load = cwe.load_catalog

    def changed(path, sha256=None):
        return change(load(path, sha256))

    monkeypatch.setattr(cwe, "load_catalog", changed)


def _without(catalog, entry_id):
    """The catalog with one weakness gone."""
    kept = tuple(w for w in catalog.weaknesses if w.id != entry_id)
    return dataclasses.replace(catalog, weaknesses=kept)


def _with_fields(catalog, entry_id, change):
    """The catalog with one weakness's kept fields changed."""
    weaknesses = tuple(
        dataclasses.replace(w, fields=MappingProxyType(change(dict(w.fields))))
        if w.id == entry_id
        else w
        for w in catalog.weaknesses
    )
    return dataclasses.replace(catalog, weaknesses=weaknesses)


def _with_entry(catalog, entry_id, **values):
    """The catalog with one entry serving other values, its kept fields left intact."""

    def changed(entries):
        return tuple(dataclasses.replace(e, **values) if e.id == entry_id else e for e in entries)

    return dataclasses.replace(
        catalog,
        weaknesses=changed(catalog.weaknesses),
        categories=changed(catalog.categories),
        views=changed(catalog.views),
    )


def _exporting(monkeypatch, change):
    """Make `to_objects` export other objects for the whole catalog: `change` edits the
    container it returns. The export of one weakness alone is left as it was."""
    export = cwe.to_objects

    def changed(catalog, numbers=None):
        objects = export(catalog, numbers)
        if numbers is None:
            change(objects)
        return objects

    monkeypatch.setattr(cwe, "to_objects", changed)


def _object(objects, collection, object_id):
    (found,) = [o for o in objects[collection] if o["id"] == object_id]
    return found


def _edited(tmp_path, old, new, first=False):
    """The sample with `old` changed to `new`: its one occurrence, or with `first` the first."""
    text = SAMPLE.read_text(encoding="utf-8")
    assert first or text.count(old) == 1, old
    changed = tmp_path / "cwe.xml"
    changed.write_text(text.replace(old, new, 1), encoding="utf-8")
    return changed


# --- the sample is kept whole ----------------------------------------------------------------


def test_the_sample_is_lossless(report):
    assert report["lossless"] is True
    assert report["catalog"]["sha256"] == SAMPLE_SHA256
    entries = report["entries"]
    assert entries["by_kind_in_file"] == entries["by_kind_imported"]
    assert entries["by_kind_in_file"] == {"Weakness": 9, "Category": 2, "View": 1}
    assert entries["missing"] == entries["extra"] == entries["kind_changed"] == []
    assert (report["references"]["in_file"], report["references"]["imported"]) == (3, 3)
    assert report["references"]["repeated_differently"] == []
    rel = report["relationships"]
    assert (rel["in_file"], rel["imported"], rel["distinct_in_file"]) == (20, 20, 20)
    assert rel["missing"] == rel["extra"] == rel["repeated_differently"] == []
    assert report["fields"]["checked"] == 15 and report["fields"]["not_kept"] == []
    assert report["fields"]["unknown"] == []
    links = report["links"]
    assert all(link["in_file"] == link["imported"] for link in links.values())
    assert links["observed_examples"]["in_file"] > 0 < links["attack_pattern_links"]["in_file"]
    assert report["values"] == {"compared": 12, "values_differ": [], "not_compared": []}
    answers = report["answers"]
    assert answers["lookups"] == {
        "entries": 12,
        "entries_differ": [],
        "weaknesses": 9,
        "exports_differ": [],
    }
    assert answers["catalog_differs"] == answers["not_read"] == answers["links_differ"] == []
    assert answers["field_counts_differ"] == []
    assert answers["collections"] == {"missing": [], "extra": []}
    objects = report["objects"]
    assert {k: (o["in_file"], o["exported"]) for k, o in objects.items()} == {
        "weaknesses": (9, 9),
        "attack_patterns": (12, 12),
        "vulnerabilities": (26, 26),
        "assertions": (41, 41),
    }
    for o in objects.values():
        assert o["missing"] == o["extra"] == o["repeated_differently"] == o["values_differ"] == []


def test_the_three_views_plan_0002_names_are_reported_on_their_own(report):
    # #146's criterion is the union of the entries across CWE-1000, CWE-699 and CWE-1194;
    # the report gives it apart from the coverage across every view (#249, second review).
    named = report["views"]["named"]
    assert named == {
        "views": ["CWE-1000", "CWE-699", "CWE-1194"],
        "entries_reached": 7,
        "imported": 7,
        "missing": [],
    }
    text = to_markdown(report)
    assert (
        "across the three views it names, CWE-1000, CWE-699, and CWE-1194: their relationships "
        "reach 7 entries, and the import has all of them. Across all the views, 8 entries are "
        "reached"
    ) in " ".join(text.split())


def test_the_views_reach_some_entries_and_the_import_keeps_the_rest(report):
    views = report["views"]
    assert views["entries_reached"] == 8
    assert [(x["id"], x["status"], x["view_type"]) for x in views["entries_without_view"]] == [
        ("CWE-373", "Deprecated", None),
        ("CWE-709", "Incomplete", "Implicit"),
        ("CWE-769", "Deprecated", None),
        ("CWE-1187", "Deprecated", None),
    ]


def test_relationships_are_compared_by_nature_and_by_view(report):
    by_nature = report["relationships"]["by_nature"]
    assert list(by_nature) == [
        "ChildOf",
        "StartsWith",
        "CanPrecede",
        "Requires",
        "PeerOf",
        "HasMember",
    ]
    assert by_nature["HasMember"] == {"in_file": 9, "imported": 9}
    by_view = report["relationships"]["by_view"]
    assert list(by_view)[:2] == ["CWE-1000", "CWE-699"]  # PLAN-0002 §5's views first
    assert by_view["CWE-1003"] == {"in_file": 1, "imported": 1}


def test_every_field_has_a_row_saying_where_it_goes(report):
    rows = report["fields"]["rows"]
    assert len(rows) == sum(len(names) for names in cwe.ENTRY_FIELDS.values())
    description = next(r for r in rows if (r["kind"], r["field"]) == ("Weakness", "Description"))
    assert description == {
        "kind": "Weakness",
        "field": "Description",
        "in_file": 9,
        "imported": 9,
        "maps_to": "Weakness.description",
        "known": True,
    }


# --- a loss is named, and the check fails -------------------------------------------------------


def test_dropping_one_relationship_shows_the_loss_and_fails(monkeypatch, capsys):
    # #146's test plan: drop one relationship from a test import
    read = cwe._relationships

    def one_fewer(name, label, kind, fields):
        found = read(name, label, kind, fields)
        return found[1:] if label == "CWE-79" else found

    monkeypatch.setattr(cwe, "_relationships", one_fewer)
    lossy = reconcile(SAMPLE, SAMPLE_SHA256)
    assert lossy["lossless"] is False
    rel = lossy["relationships"]
    assert rel["missing"] == [
        {
            "source": "CWE-79",
            "nature": "ChildOf",
            "target": "CWE-74",
            "view": "CWE-1000",
            "ordinal": "Primary",
            "chain": None,
        }
    ]
    assert (rel["in_file"], rel["imported"]) == (20, 19)
    assert rel["by_view"]["CWE-1000"] == {"in_file": 9, "imported": 8}
    assert main([str(SAMPLE), "--sha256", SAMPLE_SHA256]) == 1
    out, err = capsys.readouterr()
    assert "**Lossless: no.**" in out
    assert "Missing: CWE-79 ChildOf CWE-74 in CWE-1000 (ordinal Primary)." in out
    assert "the import lost something from the file" in err


def test_a_dropped_entry_is_named_once(monkeypatch):
    _losing(monkeypatch, lambda catalog: _without(catalog, "CWE-692"))
    lossy = reconcile(SAMPLE, SAMPLE_SHA256)
    assert lossy["lossless"] is False
    assert lossy["entries"]["missing"] == ["CWE-692"]
    assert lossy["entries"]["by_kind_imported"]["Weakness"] == 8
    assert lossy["fields"]["not_kept"] == []  # the entry is missing, which says it all
    assert {t["source"] for t in lossy["relationships"]["missing"]} == {"CWE-692"}


def test_a_field_not_kept_is_named_with_both_tallies(monkeypatch):
    def drop_notes(fields):
        fields.pop("Notes")
        return fields

    _losing(monkeypatch, lambda catalog: _with_fields(catalog, "CWE-79", drop_notes))
    lossy = reconcile(SAMPLE, SAMPLE_SHA256)
    assert lossy["lossless"] is False
    [loss] = lossy["fields"]["not_kept"]
    assert (loss["entry"], loss["field"]) == ("CWE-79", "Notes")
    assert loss["in_file"]["values"] == 1 and loss["kept"] == {"values": 0, "tally": [0, 0, 0]}
    assert loss["differs"] == ["values", "elements", "names", "attributes", "words"]
    notes = next(
        r for r in lossy["fields"]["rows"] if (r["kind"], r["field"]) == ("Weakness", "Notes")
    )
    assert notes["in_file"] == notes["imported"] + 1


def test_an_attribute_kept_with_another_value_is_named(monkeypatch):
    def rename(fields):
        fields["@Name"] = "Something else"
        return fields

    _losing(monkeypatch, lambda catalog: _with_fields(catalog, "CWE-79", rename))
    [loss] = reconcile(SAMPLE, SAMPLE_SHA256)["fields"]["not_kept"]
    assert (loss["entry"], loss["field"], loss["kept"]) == ("CWE-79", "@Name", "Something else")
    assert loss["in_file"].startswith("Improper Neutralization of Input")


def test_a_word_lost_inside_a_field_is_named(monkeypatch):
    def shorter(fields):
        fields["Description"] = ("The product does not neutralize input.",)
        return fields

    _losing(monkeypatch, lambda catalog: _with_fields(catalog, "CWE-79", shorter))
    [loss] = reconcile(SAMPLE, SAMPLE_SHA256)["fields"]["not_kept"]
    assert (loss["entry"], loss["field"], loss["differs"]) == ("CWE-79", "Description", ["words"])
    assert loss["in_file"]["tally"][2] > loss["kept"]["tally"][2]  # fewer words kept


def test_a_word_changed_for_another_is_named(monkeypatch):
    # the same number of words is not enough: the words themselves must be kept
    def one_word_changed(fields):
        words = fields["Description"][0].split()
        fields["Description"] = (" ".join(["output", *words[1:]]),)
        return fields

    _losing(monkeypatch, lambda catalog: _with_fields(catalog, "CWE-79", one_word_changed))
    [loss] = reconcile(SAMPLE, SAMPLE_SHA256)["fields"]["not_kept"]
    assert (loss["field"], loss["differs"]) == ("Description", ["words"])
    assert loss["in_file"]["tally"] == loss["kept"]["tally"]  # equal counts, other words


def test_an_attribute_inside_a_field_kept_with_another_value_is_named(monkeypatch):
    def other_view(fields):
        held = cwe._thawed(fields["Related_Weaknesses"])
        held[0]["Related_Weakness"][0]["@View_ID"] = "1001"
        fields["Related_Weaknesses"] = held
        return fields

    _losing(monkeypatch, lambda catalog: _with_fields(catalog, "CWE-79", other_view))
    [loss] = reconcile(SAMPLE, SAMPLE_SHA256)["fields"]["not_kept"]
    assert (loss["entry"], loss["field"], loss["differs"]) == (
        "CWE-79",
        "Related_Weaknesses",
        ["attributes"],
    )


# --- what is kept is not a loss -------------------------------------------------------------


def test_an_unknown_field_is_flagged_and_still_lossless(tmp_path):
    future = "<Future_Field>soon</Future_Field><Mapping_Notes>"
    changed = _edited(tmp_path, "<Mapping_Notes>", future, first=True)
    flagged = reconcile(changed)
    assert flagged["lossless"] is True
    assert flagged["fields"]["unknown"] == [
        {
            "kind": "Weakness",
            "field": "Future_Field",
            "in_file": 1,
            "imported": 1,
            "maps_to": None,
            "known": False,
        }
    ]
    assert "Fields the reader does not know: Weakness/Future_Field." in to_markdown(flagged)


def test_a_relationship_written_twice_is_counted_twice(tmp_path):
    line = '<Related_Weakness Nature="PeerOf" CWE_ID="352" View_ID="1000"/>'
    twice = reconcile(_edited(tmp_path, line, line + line))
    rel = twice["relationships"]
    assert twice["lossless"] is True
    assert (rel["in_file"], rel["imported"], rel["distinct_in_file"]) == (21, 21, 20)


# --- losses that leave every total equal (#249 review) ------------------------------------------


def test_one_relationship_losing_a_copy_as_another_gains_one_is_a_loss(monkeypatch, tmp_path):
    # The file writes PeerOf CWE-352 twice; the import keeps it once, and keeps CWE-79's
    # first relationship twice. The totals, the tuples and every view still agree.
    line = '<Related_Weakness Nature="PeerOf" CWE_ID="352" View_ID="1000"/>'
    twice = _edited(tmp_path, line, line + line)
    read = cwe._relationships

    def offsetting(name, label, kind, fields):
        found = read(name, label, kind, fields)
        if label != "CWE-79":
            return found
        peer = [r for r in found if (r.nature, r.target) == ("PeerOf", "CWE-352")]
        rest = [r for r in found if (r.nature, r.target) != ("PeerOf", "CWE-352")]
        return (*rest, rest[0], *peer[1:])

    monkeypatch.setattr(cwe, "_relationships", offsetting)
    lossy = reconcile(twice)
    rel = lossy["relationships"]
    assert (rel["in_file"], rel["imported"], rel["missing"], rel["extra"]) == (21, 21, [], [])
    assert rel["repeated_differently"] == [
        {"source": "CWE-79", "nature": "ChildOf", "target": "CWE-74", "view": "CWE-1000"}
        | {"ordinal": "Primary", "chain": None, "in_file": 1, "imported": 2},
        {"source": "CWE-79", "nature": "PeerOf", "target": "CWE-352", "view": "CWE-1000"}
        | {"ordinal": None, "chain": None, "in_file": 2, "imported": 1},
    ]
    assert lossy["lossless"] is False
    assert (
        "Given a different number of times: CWE-79 ChildOf CWE-74 in CWE-1000 (ordinal Primary)"
        in to_markdown(lossy)
    )


def test_two_entries_that_trade_kinds_are_a_loss(monkeypatch):
    # A weakness read as a category and a category read as a weakness leave the counts
    # by kind equal. Neither carries CAPEC links or observed examples, so nothing else moves.
    def traded(catalog):
        weakness = next(w for w in catalog.weaknesses if w.id == "CWE-373")
        category = next(c for c in catalog.categories if c.id == "CWE-411")
        return dataclasses.replace(
            catalog,
            weaknesses=(
                *(w for w in catalog.weaknesses if w is not weakness),
                dataclasses.replace(category, kind="Weakness"),
            ),
            categories=(
                *(c for c in catalog.categories if c is not category),
                dataclasses.replace(weakness, kind="Category"),
            ),
        )

    _losing(monkeypatch, traded)
    lossy = reconcile(SAMPLE, SAMPLE_SHA256)
    entries = lossy["entries"]
    assert entries["by_kind_in_file"] == entries["by_kind_imported"]
    assert (entries["missing"], entries["extra"]) == ([], [])
    assert entries["kind_changed"] == ["CWE-373", "CWE-411"]
    assert all(link["in_file"] == link["imported"] for link in lossy["links"].values())
    assert lossy["lossless"] is False
    assert "Read as another kind: CWE-373, CWE-411." in to_markdown(lossy)


def test_a_reference_kept_fewer_times_than_the_file_defines_it_is_a_loss(monkeypatch, tmp_path):
    # The file defines REF-7 twice; the import keeps one. The ids are the same set.
    text = SAMPLE.read_text(encoding="utf-8")
    start = text.rindex("\n", 0, text.index('<External_Reference Reference_ID="REF-7"')) + 1
    end = text.index("</External_Reference>", start) + len("</External_Reference>\n")
    doubled = tmp_path / "cwe.xml"
    doubled.write_text(text[:end] + text[start:end] + text[end:], encoding="utf-8")

    def once_each(catalog):
        kept = {}
        for reference in catalog.references:
            kept.setdefault(reference["@Reference_ID"], reference)
        return dataclasses.replace(catalog, references=tuple(kept.values()))

    _losing(monkeypatch, once_each)
    lossy = reconcile(doubled)
    references = lossy["references"]
    assert (references["in_file"], references["imported"]) == (4, 3)
    assert (references["missing"], references["extra"]) == ([], [])
    assert references["repeated_differently"] == ["REF-7"]
    assert lossy["lossless"] is False
    assert "Given a different number of times: REF-7." in to_markdown(lossy)


def test_an_element_kept_under_another_name_is_a_loss(monkeypatch):
    # CWE-79's Modes_Of_Introduction/Introduction/Phase read as Wrong_Phase: the same place,
    # attributes and text, so only the element's name tells them apart (@paria03, #249).
    def wrong_phase(fields):
        (modes,) = fields["Modes_Of_Introduction"]
        (introduction,) = modes["Introduction"]
        wrong = {("Wrong_Phase" if k == "Phase" else k): v for k, v in introduction.items()}
        introductions = (MappingProxyType(wrong),)
        fields["Modes_Of_Introduction"] = (MappingProxyType({"Introduction": introductions}),)
        return fields

    _losing(monkeypatch, lambda catalog: _with_fields(catalog, "CWE-79", wrong_phase))
    lossy = reconcile(SAMPLE, SAMPLE_SHA256)
    (loss,) = lossy["fields"]["not_kept"]
    assert (loss["entry"], loss["field"], loss["differs"]) == (
        "CWE-79",
        "Modes_Of_Introduction",
        ["names"],
    )
    assert loss["in_file"] == loss["kept"]  # same counts: only the name moved
    assert loss["first_name_difference"] == {
        "in_file": "Modes_Of_Introduction/Introduction/Phase",
        "kept": "Modes_Of_Introduction/Introduction/Wrong_Phase",
    }
    assert lossy["lossless"] is False
    assert "Fields not kept: CWE-79 Modes_Of_Introduction." in to_markdown(lossy)


# --- losses no tally or total shows (#249, second review) ---------------------------------------


def test_text_moved_into_the_next_element_is_a_loss(monkeypatch):
    # CWE-79's Phase text moved into the Note beside it: the same elements, names,
    # attributes and words, in the same order, but another element holds them
    # (@kriishnaa-18, #249).
    def moved(fields):
        (modes,) = fields["Modes_Of_Introduction"]
        (introduction,) = modes["Introduction"]
        (phase,), (note,) = introduction["Phase"], introduction["Note"]
        changed = MappingProxyType({**introduction, "Phase": ("",), "Note": (f"{phase} {note}",)})
        fields["Modes_Of_Introduction"] = (MappingProxyType({"Introduction": (changed,)}),)
        return fields

    _losing(monkeypatch, lambda catalog: _with_fields(catalog, "CWE-79", moved))
    lossy = reconcile(SAMPLE, SAMPLE_SHA256)
    assert lossy["lossless"] is False
    (loss,) = lossy["fields"]["not_kept"]
    assert (loss["entry"], loss["field"], loss["differs"]) == (
        "CWE-79",
        "Modes_Of_Introduction",
        ["placement"],
    )
    assert loss["in_file"] == loss["kept"]  # every tally agrees
    phase = "Modes_Of_Introduction/Introduction/Phase"
    assert loss["first_difference"] == {
        "in_file": {"path": phase, "attributes": {}, "text": ["Implementation"]},
        "kept": {"path": phase, "attributes": {}, "text": [""]},
    }


def test_an_attribute_lost_inside_structured_text_is_a_loss(monkeypatch, tmp_path):
    # An XHTML image whose src the import drops. The words and the field's own attributes
    # are unchanged, so only the image's attributes show it (@kriishnaa-18, #249: CWE-1189).
    image = '<xhtml:img src="images/variants.png" alt="Variants"/>'
    old = "<xhtml:p>There are many variants"
    edited = _edited(tmp_path, old, old.replace("<xhtml:p>", f"<xhtml:p>{image}"))
    assert reconcile(edited)["lossless"] is True  # the import keeps the image, src and all

    def without_src(fields):
        (description,) = fields["Extended_Description"]
        markup = description["#xhtml"].replace(' src="images/variants.png"', "", 1)
        fields["Extended_Description"] = (MappingProxyType({**description, "#xhtml": markup}),)
        return fields

    _losing(monkeypatch, lambda catalog: _with_fields(catalog, "CWE-79", without_src))
    lossy = reconcile(edited)
    assert lossy["lossless"] is False
    (loss,) = lossy["fields"]["not_kept"]
    assert (loss["entry"], loss["field"], loss["differs"]) == (
        "CWE-79",
        "Extended_Description",
        ["attributes"],
    )
    first = loss["first_difference"]
    assert first["in_file"]["path"] == first["kept"]["path"] == "Extended_Description/p/img"
    assert first["in_file"]["attributes"] == {"alt": "Variants", "src": "images/variants.png"}
    assert first["kept"]["attributes"] == {"alt": "Variants"}


def test_a_relationship_kept_without_its_ordinal_or_chain_is_a_loss(monkeypatch):
    # The fields keep Ordinal and Chain_ID, but the relationships the app reads lose them,
    # and the (entry, nature, target, view) tuples alone still agree (@kriishnaa-18, #249).
    read = cwe._relationships
    stripped = {"CWE-79": ("ChildOf", "CWE-74", 1000), "CWE-692": ("StartsWith", "CWE-184", 709)}

    def without(name, label, kind, fields):
        return tuple(
            dataclasses.replace(r, ordinal=None, chain=None)
            if (r.nature, r.target, r.view) == stripped.get(label)
            else r
            for r in read(name, label, kind, fields)
        )

    monkeypatch.setattr(cwe, "_relationships", without)
    lossy = reconcile(SAMPLE, SAMPLE_SHA256)
    assert lossy["lossless"] is False
    rel = lossy["relationships"]
    assert (rel["in_file"], rel["imported"]) == (20, 20)
    chain = {"source": "CWE-692", "nature": "StartsWith", "target": "CWE-184", "view": "CWE-709"}
    ordinal = {"source": "CWE-79", "nature": "ChildOf", "target": "CWE-74", "view": "CWE-1000"}
    assert rel["missing"] == [
        chain | {"ordinal": None, "chain": "CWE-692"},
        ordinal | {"ordinal": "Primary", "chain": None},
    ]
    assert rel["extra"] == [
        chain | {"ordinal": None, "chain": None},
        ordinal | {"ordinal": None, "chain": None},
    ]
    assert "CWE-79 ChildOf CWE-74 in CWE-1000 (ordinal Primary)" in to_markdown(lossy)


def test_an_observed_example_kept_with_another_reference_and_link_is_a_loss(monkeypatch):
    # The example's fields are kept, but the observed example the app reads names another
    # CVE and another URL, and every count agrees (@kriishnaa-18, #249).
    def other(catalog):
        def changed(weakness):
            first, *rest = weakness.observed_examples
            first = dataclasses.replace(
                first, reference="CVE-2024-0001", link="https://example.org/"
            )
            return dataclasses.replace(weakness, observed_examples=(first, *rest))

        weaknesses = tuple(changed(w) if w.id == "CWE-79" else w for w in catalog.weaknesses)
        return dataclasses.replace(catalog, weaknesses=weaknesses)

    _losing(monkeypatch, other)
    lossy = reconcile(SAMPLE, SAMPLE_SHA256)
    assert lossy["lossless"] is False
    examples = lossy["links"]["observed_examples"]
    assert examples["in_file"] == examples["imported"]
    (differ,) = examples["values_differ"]
    assert (differ["entry"], differ["number"]) == ("CWE-79", 1)
    cve = "CVE-2024-49038"
    assert differ["in_file"]["reference"] == cve
    assert differ["in_file"]["link"] == f"https://www.cve.org/CVERecord?id={cve}"
    assert (differ["imported"]["reference"], differ["imported"]["link"]) == (
        "CVE-2024-0001",
        "https://example.org/",
    )
    assert "Observed examples kept with other values: CWE-79 example 1." in to_markdown(lossy)


def test_a_capec_link_kept_with_another_target_is_a_loss(monkeypatch):
    # CWE-689's first CAPEC link read as another attack pattern: the fields and the
    # count of links agree (@kriishnaa-18, #249).
    def other(catalog):
        weaknesses = tuple(
            dataclasses.replace(w, attack_patterns=("CAPEC-1", *w.attack_patterns[1:]))
            if w.id == "CWE-689"
            else w
            for w in catalog.weaknesses
        )
        return dataclasses.replace(catalog, weaknesses=weaknesses)

    _losing(monkeypatch, other)
    lossy = reconcile(SAMPLE, SAMPLE_SHA256)
    assert lossy["lossless"] is False
    capec = lossy["links"]["attack_pattern_links"]
    assert capec["in_file"] == capec["imported"]
    assert capec["values_differ"] == [
        {
            "entry": "CWE-689",
            "in_file": ["CAPEC-26", "CAPEC-27"],
            "imported": ["CAPEC-1", "CAPEC-27"],
        }
    ]
    assert "CAPEC links kept with other values: CWE-689." in to_markdown(lossy)


XSS = "Improper Neutralization of Input During Web Page Generation ('Cross-site Scripting')"


def test_a_wrong_name_and_an_empty_description_from_intact_fields_are_a_loss(monkeypatch):
    # The import keeps every field of CWE-79 but serves another name and no description,
    # which the app shows and to_objects exports; every field agrees (@paria03, #249).
    wrong = {"name": "Wrong weakness name", "description": ""}
    _losing(monkeypatch, lambda catalog: _with_entry(catalog, "CWE-79", **wrong))
    lossy = reconcile(SAMPLE, SAMPLE_SHA256)
    assert lossy["lossless"] is False
    assert lossy["fields"]["not_kept"] == []
    name, description = lossy["values"]["values_differ"]
    assert (name["entry"], name["value"], name["in_file"], name["imported"]) == (
        "CWE-79",
        "name",
        XSS,
        "Wrong weakness name",
    )
    assert (description["value"], description["imported"]) == ("description", "")
    assert description["in_file"].startswith("The product does not neutralize")
    (exported,) = lossy["objects"]["weaknesses"]["values_differ"]
    assert exported["id"] == "weakness:cwe-79"
    assert exported["in_file"] == {
        "id": "weakness:cwe-79",
        "name": XSS,
        "description": description["in_file"],
        "catalog_ref": "CWE-79",
    }
    assert exported["exported"] == {**exported["in_file"], **wrong}
    page = to_markdown(lossy)
    assert "**Lossless: no.**" in page
    assert "Values that differ: CWE-79 name, CWE-79 description." in page
    assert "Exported with other values: weakness:cwe-79." in page
    assert main([str(SAMPLE), "--sha256", SAMPLE_SHA256]) == 1


@pytest.mark.parametrize(
    ("entry_id", "value", "served"),
    [
        ("CWE-79", "status", "Draft"),
        ("CWE-79", "abstraction", "Variant"),
        ("CWE-689", "structure", "Chain"),
        ("CWE-709", "view_type", "Explicit"),
        ("CWE-79", "usage", "Discouraged"),
        ("CWE-79", "likelihood", None),
        ("CWE-79", "alternate_terms", ("XSS",)),
        ("CWE-79", "mitigations", 11),
        ("CWE-411", "description", "Another summary"),  # a category's is its Summary
        ("CWE-709", "description", ""),  # a view's is its Objective
    ],
)
def test_each_value_the_app_shows_is_compared(monkeypatch, entry_id, value, served):
    # Fields intact, one value the app shows wrong: nothing else in the report moves.
    _losing(monkeypatch, lambda catalog: _with_entry(catalog, entry_id, **{value: served}))
    lossy = reconcile(SAMPLE, SAMPLE_SHA256)
    assert lossy["lossless"] is False
    assert lossy["fields"]["not_kept"] == []
    (differ,) = lossy["values"]["values_differ"]
    assert (differ["entry"], differ["value"]) == (entry_id, value)
    assert differ["imported"] == (list(served) if isinstance(served, tuple) else served)
    assert differ["in_file"] != differ["imported"]


def test_the_values_are_the_ones_the_apps_answer_gives(monkeypatch):
    # The entry holds the right name, but the answer the app serves for it (to_dict) puts
    # its status there: the comparison reads the answer, not the entry's attributes.
    answer = cwe.CweEntry.to_dict

    def misnamed(entry):
        served = answer(entry)
        return {**served, "name": served["status"]} if entry.id == "CWE-79" else served

    monkeypatch.setattr(cwe.CweEntry, "to_dict", misnamed)
    lossy = reconcile(SAMPLE, SAMPLE_SHA256)
    assert lossy["lossless"] is False
    assert [(x["entry"], x["value"], x["imported"]) for x in lossy["values"]["values_differ"]] == [
        ("CWE-79", "name", "Stable")
    ]


def _retargeted(objects):
    _object(objects, "assertions", "assertion:cwe-79-exploited-by-capec-209")["object"] = (
        "attack-pattern:capec-1"
    )


def _without_evidence(objects):
    statement = _object(objects, "assertions", "assertion:cve-2024-49038-instance-of-cwe-79")
    del statement["evidence"]


def _recatalogued(objects):
    _object(objects, "vulnerabilities", "vulnerability:cve-2024-49038")["catalog_ref"] = "CVE-1"


def _renamed(objects):
    _object(objects, "weaknesses", "weakness:cwe-689")["catalog_ref"] = "CWE-690"


@pytest.mark.parametrize(
    ("change", "collection", "object_id"),
    [
        (_retargeted, "assertions", "assertion:cwe-79-exploited-by-capec-209"),
        (_without_evidence, "assertions", "assertion:cve-2024-49038-instance-of-cwe-79"),
        (_recatalogued, "vulnerabilities", "vulnerability:cve-2024-49038"),
        (_renamed, "weaknesses", "weakness:cwe-689"),
    ],
)
def test_an_object_exported_with_another_value_is_a_loss(
    monkeypatch, change, collection, object_id
):
    # The entries are imported right, but the objects the app imports from them are not.
    _exporting(monkeypatch, change)
    lossy = reconcile(SAMPLE, SAMPLE_SHA256)
    assert lossy["lossless"] is False
    assert lossy["values"]["values_differ"] == [] and lossy["fields"]["not_kept"] == []
    differ = [(k, x["id"]) for k, o in lossy["objects"].items() for x in o["values_differ"]]
    assert differ == [(collection, object_id)]
    assert f"Exported with other values: {object_id}." in to_markdown(lossy)


def test_an_object_missing_extra_or_exported_twice_is_a_loss(monkeypatch):
    def changed(objects):
        dropped = "assertion:cwe-79-exploited-by-capec-209"
        objects["assertions"] = [o for o in objects["assertions"] if o["id"] != dropped]
        objects["attack_patterns"].append(
            {"id": "attack-pattern:capec-1", "catalog_ref": "CAPEC-1"}
        )
        objects["weaknesses"].append(dict(_object(objects, "weaknesses", "weakness:cwe-79")))

    _exporting(monkeypatch, changed)
    lossy = reconcile(SAMPLE, SAMPLE_SHA256)
    assert lossy["lossless"] is False
    objects = lossy["objects"]
    assert objects["assertions"]["missing"] == ["assertion:cwe-79-exploited-by-capec-209"]
    assert (objects["assertions"]["in_file"], objects["assertions"]["exported"]) == (41, 40)
    assert objects["attack_patterns"]["extra"] == ["attack-pattern:capec-1"]
    assert objects["weaknesses"]["repeated_differently"] == ["weakness:cwe-79"]
    page = to_markdown(lossy)
    assert (
        "Missing: assertion:cwe-79-exploited-by-capec-209. Extra: attack-pattern:capec-1." in page
    )
    assert "Given a different number of times: weakness:cwe-79. Exported with" in page


def _answering(monkeypatch, entry_id, change):
    """Make the app's answer for one entry (`to_dict`) differ: `change` edits a copy."""
    answer = cwe.CweEntry.to_dict

    def changed(entry):
        served = answer(entry)
        if entry.id == entry_id:
            change(served)
        return served

    monkeypatch.setattr(cwe.CweEntry, "to_dict", changed)


def test_every_key_of_the_answer_is_compared(monkeypatch):
    # The entry is right, but its answer, which the app serves, is not: another id, kind,
    # page, no relationships, no CAPEC links, no examples and no fields (#249 review).
    def wrong(served):
        served.update(id="CWE-80", kind="Category", url="https://example.org/")
        served.update(relationships=[], attack_patterns=[], observed_examples=[], fields={})

    _answering(monkeypatch, "CWE-79", wrong)
    lossy = reconcile(SAMPLE, SAMPLE_SHA256)
    assert lossy["lossless"] is False
    named = [x["value"] for x in lossy["values"]["values_differ"]]
    assert named == ["id", "kind", "relationships", "url"]
    assert [x["entry"] for x in lossy["links"]["attack_pattern_links"]["values_differ"]] == [
        "CWE-79"
    ]
    assert (
        lossy["links"]["observed_examples"]["imported"]
        < lossy["links"]["observed_examples"]["in_file"]
    )
    assert {x["entry"] for x in lossy["fields"]["not_kept"]} == {"CWE-79"}


def test_an_answer_key_no_section_compares_is_a_loss(monkeypatch):
    _answering(monkeypatch, "CWE-79", lambda served: served.update(severity="High"))
    lossy = reconcile(SAMPLE, SAMPLE_SHA256)
    assert lossy["lossless"] is False
    assert lossy["values"]["not_compared"] == ["severity"]
    assert "Answer keys no section compares: severity." in to_markdown(lossy)


def _changed_method(monkeypatch, name, change):
    """Make one of the catalog's answers (`links`, `report`) differ: `change` edits it."""
    method = getattr(cwe.CweCatalog, name)

    def changed(catalog):
        served = method(catalog)
        change(served)
        return served

    monkeypatch.setattr(cwe.CweCatalog, name, changed)


def test_the_link_summary_the_app_serves_is_compared(monkeypatch):
    # The Weaknesses tab shows links(): CWE-79's repeated or non-CVE examples are lists the
    # counts do not show (#249 review).
    def wrong(links):
        links["observed_examples_without_cve_id"].append({"weakness": "CWE-79", "reference": "x"})
        links["observed_examples"] += 1

    _changed_method(monkeypatch, "links", wrong)
    lossy = reconcile(SAMPLE, SAMPLE_SHA256)
    assert lossy["lossless"] is False
    assert lossy["answers"]["links_differ"] == [
        "observed_examples",
        "observed_examples_without_cve_id",
    ]
    assert (
        "Link summaries that differ: observed_examples, observed_examples_without_cve_id."
        in to_markdown(lossy)
    )


def test_the_field_counts_the_app_serves_are_compared(monkeypatch):
    def wrong(rows):
        (name,) = [r for r in rows if (r["kind"], r["field"]) == ("Weakness", "@Name")]
        name["entries"] = 0
        rows.append(
            {"kind": "Weakness", "field": "Bogus", "entries": 7, "maps_to": None, "known": False}
        )

    _changed_method(monkeypatch, "report", wrong)
    lossy = reconcile(SAMPLE, SAMPLE_SHA256)
    assert lossy["lossless"] is False
    assert lossy["answers"]["field_counts_differ"] == [
        {"kind": "Weakness", "field": "@Name", "in_file": [9, True], "served": [0, True]},
        {"kind": "Weakness", "field": "Bogus", "in_file": [], "served": [7, False]},
    ]
    assert "Field counts that differ: Weakness/@Name, Weakness/Bogus." in to_markdown(lossy)


def test_a_container_the_import_does_not_read_is_a_loss(tmp_path):
    # Its content is dropped, and the importer only counts it (DL-0050): the counts agree,
    # but the import has lost what the container holds.
    changed = _edited(
        tmp_path, "</Weakness_Catalog>", "<Notes><Note>dropped</Note></Notes></Weakness_Catalog>"
    )
    lossy = reconcile(changed)
    assert lossy["lossless"] is False
    assert lossy["answers"]["not_read"] == ["Notes"]
    assert lossy["answers"]["field_counts_differ"] == []
    assert "Containers the import does not read: Notes." in to_markdown(lossy)


def test_the_catalogs_name_version_and_date_are_compared(monkeypatch):
    _losing(monkeypatch, lambda catalog: dataclasses.replace(catalog, version="4.21"))
    lossy = reconcile(SAMPLE, SAMPLE_SHA256)
    assert lossy["lossless"] is False
    assert lossy["answers"]["catalog_differs"] == ["version"]


def test_the_exports_collections_are_compared(monkeypatch):
    def changed(objects):
        del objects["parties"]
        objects["threats"] = [{"id": "threat:made-up"}]

    _exporting(monkeypatch, changed)
    lossy = reconcile(SAMPLE, SAMPLE_SHA256)
    assert lossy["lossless"] is False
    assert lossy["answers"]["collections"] == {"missing": ["parties"], "extra": ["threats"]}


def test_an_exported_object_with_no_id_is_named_not_a_crash(monkeypatch, capsys):
    def changed(objects):
        del objects["weaknesses"][0]["id"]

    _exporting(monkeypatch, changed)
    lossy = reconcile(SAMPLE, SAMPLE_SHA256)
    assert lossy["lossless"] is False
    assert lossy["objects"]["weaknesses"]["extra"] == [None]
    assert "Extra: None." in to_markdown(lossy)
    assert main([str(SAMPLE), "--sha256", SAMPLE_SHA256]) == 1
    assert main([str(SAMPLE), "--sha256", SAMPLE_SHA256, "--json"]) == 1


def test_the_lookups_for_one_entry_are_compared(monkeypatch):
    # The Weaknesses tab asks for one entry by id, and for that weakness's objects alone.
    get, export = cwe.CweCatalog.get, cwe.to_objects

    def wrong_entry(catalog, cwe_id):
        return get(catalog, "CWE-80" if str(cwe_id) == "CWE-79" else cwe_id)

    def without_assertions(catalog, numbers=None):
        objects = export(catalog, numbers)
        if numbers is not None and list(numbers) == [689]:
            objects["assertions"] = []
        return objects

    monkeypatch.setattr(cwe.CweCatalog, "get", wrong_entry)
    monkeypatch.setattr(cwe, "to_objects", without_assertions)
    lossy = reconcile(SAMPLE, SAMPLE_SHA256)
    assert lossy["lossless"] is False
    lookups = lossy["answers"]["lookups"]
    assert (lookups["entries_differ"], lookups["exports_differ"]) == (["CWE-79"], ["CWE-689"])
    assert lossy["objects"]["assertions"]["values_differ"] == []  # the whole export is right
    page = to_markdown(lossy)
    assert "Entries looked up with another answer: CWE-79." in page
    assert "Weaknesses exported alone with other objects: CWE-689." in page


def test_an_entry_imported_twice_is_a_loss(monkeypatch):
    # CWE-769 is deprecated: it writes no relationship and has no link, so a second copy
    # moves no other count, and entries keyed by id fold the copies into one (#249).
    def twice(catalog):
        copy = next(w for w in catalog.weaknesses if w.id == "CWE-769")
        return dataclasses.replace(catalog, weaknesses=(*catalog.weaknesses, copy))

    _losing(monkeypatch, twice)
    lossy = reconcile(SAMPLE, SAMPLE_SHA256)
    assert lossy["lossless"] is False
    entries = lossy["entries"]
    assert entries["by_kind_imported"]["Weakness"] == entries["by_kind_in_file"]["Weakness"] + 1
    assert (entries["missing"], entries["extra"]) == ([], [])
    assert entries["repeated_differently"] == ["CWE-769"]
    assert "Given a different number of times: CWE-769." in to_markdown(lossy)


def test_a_reference_copy_kept_with_the_other_copys_content_is_a_loss(monkeypatch, tmp_path):
    # The file defines REF-7 twice, the first copy with another title. The import keeps
    # the second copy twice. The ids and the counts agree, and a comparison keyed by id
    # sees only the last copy on each side (@kriishnaa-18, #249).
    text = SAMPLE.read_text(encoding="utf-8")
    start = text.rindex("\n", 0, text.index('<External_Reference Reference_ID="REF-7"')) + 1
    end = text.index("</External_Reference>", start) + len("</External_Reference>\n")
    title = "<Title>Writing Secure Code</Title>"
    first = text[start:end].replace(title, "<Title>Writing Secure Code, a draft</Title>")
    assert first != text[start:end]
    doubled = tmp_path / "cwe.xml"
    doubled.write_text(text[:start] + first + text[start:], encoding="utf-8")

    def second_twice(catalog):
        references = list(catalog.references)
        a, b = (i for i, r in enumerate(references) if r["@Reference_ID"] == "REF-7")
        references[a] = references[b]
        return dataclasses.replace(catalog, references=tuple(references))

    _losing(monkeypatch, second_twice)
    lossy = reconcile(doubled)
    assert lossy["lossless"] is False
    references = lossy["references"]
    assert (references["in_file"], references["imported"]) == (4, 4)
    assert references["repeated_differently"] == []
    (loss,) = lossy["fields"]["not_kept"]
    assert (loss["entry"], loss["copy"], loss["field"], loss["differs"]) == (
        "REF-7",
        1,
        "Title",
        ["words"],
    )
    assert "Fields not kept: REF-7 (copy 1) Title." in to_markdown(lossy)


# --- the report, the command and the committed copy -----------------------------------------


def test_the_same_file_always_gives_the_same_report(report):
    assert to_markdown(reconcile(SAMPLE, SAMPLE_SHA256)) == to_markdown(report)
    text = to_markdown(report)
    assert text.startswith("# CWE import reconciliation: CWE 4.20\n")
    assert "**Lossless: yes.**" in text and text.endswith("\n")
    assert "\u2014" not in text  # the project writes no em dashes


def test_the_report_does_not_depend_on_the_files_name(tmp_path, report):
    # CI saves MITRE's download under its own name; the committed report must still match
    renamed = tmp_path / "downloaded.xml"
    renamed.write_bytes(SAMPLE.read_bytes())
    again = reconcile(renamed, SAMPLE_SHA256)
    assert again["catalog"]["file"] == "downloaded.xml"  # the JSON still says which file
    assert to_markdown(again) == to_markdown(report)
    assert "downloaded.xml" not in to_markdown(again)


def test_write_then_check_passes_and_a_stale_report_fails(tmp_path, capsys):
    saved = tmp_path / "report.md"
    assert main([str(SAMPLE), "--sha256", SAMPLE_SHA256, "--write", str(saved)]) == 0
    assert saved.read_text(encoding="utf-8") == to_markdown(reconcile(SAMPLE, SAMPLE_SHA256))
    assert main([str(SAMPLE), "--sha256", SAMPLE_SHA256, "--check", str(saved)]) == 0
    saved.write_text("an older report\n", encoding="utf-8")
    capsys.readouterr()
    assert main([str(SAMPLE), "--sha256", SAMPLE_SHA256, "--check", str(saved)]) == 1
    assert f"regenerate it with --write {saved}" in capsys.readouterr().err
    assert main([str(SAMPLE), "--check", str(tmp_path / "missing.md")]) == 2


def test_json_is_the_report(capsys):
    assert main([str(SAMPLE), "--sha256", SAMPLE_SHA256, "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == reconcile(SAMPLE, SAMPLE_SHA256)


def test_other_bytes_than_the_pinned_ones_are_refused(capsys):
    assert main([str(SAMPLE), "--sha256", "0" * 64]) == 2
    assert "is not the" in capsys.readouterr().err


def test_a_file_that_changes_between_the_two_reads_is_refused(monkeypatch):
    real, reads = cwe._read, []

    def changing(path):  # the importer's read sees the file; the second read, other bytes
        reads.append(path)
        return real(path) if len(reads) == 1 else real(path) + b"\n<!-- changed -->"

    monkeypatch.setattr(cwe, "_read", changing)
    with pytest.raises(cwe.CweError, match="changed while it was being read"):
        cwe_reconcile.reconcile(SAMPLE)
    assert len(reads) == 2


def test_a_deprecated_entry_a_view_reaches_is_not_among_those_none_reaches(tmp_path):
    # CWE 4.21 deprecates three weaknesses its views still reach: "the 64 deprecated
    # entries" would have claimed all 67 of them (#280 review)
    old = (
        'ID="1174" Name="ASP.NET Misconfiguration: Improper Model Validation" '
        'Abstraction="Variant" Structure="Simple" Status="Draft"'
    )
    changed = reconcile(_edited(tmp_path, old, old.replace('"Draft"', '"Deprecated"')))
    assert changed["views"]["deprecated_in_file"] == 4
    without = [x["id"] for x in changed["views"]["entries_without_view"]]
    assert without == ["CWE-373", "CWE-709", "CWE-769", "CWE-1187"]
    sentence = "4 are reached by none: {} and the 1 implicit view"
    assert sentence.format("3 of the 4 deprecated entries") in to_markdown(changed)
    # with every deprecated entry unreached, as in 4.20, the sentence is as it was
    assert sentence.format("the 3 deprecated entries") in to_markdown(reconcile(SAMPLE))


# --- the releases CI reconciles (#280) ---------------------------------------------------

LIBRARY = TESTS / "fixtures" / "library"  # its cwe record pins no CWE release


def _library(tmp_path, *releases):
    """The test library with `cwe` pinning MITRE's 4.20 zip, and a record for each
    (id, version, supersedes) in `releases`; `supersedes` None writes no link."""
    root = tmp_path / "lib"
    shutil.copytree(LIBRARY, root)
    path = root / "records" / "other" / "cwe" / "record.yaml"
    text = path.read_text(encoding="utf-8")
    content = 'content:\n  url: https://cwe.mitre.org/\n  sha256: ""\n'
    assert text.count(content) == 1

    def pinned(version):
        url = f"https://cwe.mitre.org/data/xml/cwec_v{version}.xml.zip"
        digest = hashlib.sha256(version.encode()).hexdigest()
        return text.replace(content, f'content:\n  url: {url}\n  sha256: "{digest}"\n')

    path.write_text(pinned("4.20"), encoding="utf-8")
    for record_id, version, supersedes in releases:
        new = pinned(version).replace("id: cwe\n", f"id: {record_id}\n", 1)
        if supersedes is not None:
            new = new.replace("  supersedes: []\n", f"  supersedes:\n    - {supersedes}\n", 1)
        folder = root / "records" / "other" / record_id
        folder.mkdir(parents=True)
        (folder / "record.yaml").write_text(new, encoding="utf-8")
    return root


def _releases(root):
    return [(r["record"], r["version"]) for r in cwe_reconcile.pinned_releases(load_library(root))]


def _rewritten(path, old, new):
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1, old
    path.write_text(text.replace(old, new), encoding="utf-8")


def test_the_releases_are_the_line_from_cwe_oldest_first(tmp_path):
    root = _library(tmp_path, ("cwe-4-22", "4.22", "cwe-4-21"), ("cwe-4-21", "4.21", "cwe"))
    assert _releases(root) == [("cwe", "4.20"), ("cwe-4-21", "4.21"), ("cwe-4-22", "4.22")]
    assert cwe_reconcile.pinned_releases(load_library(root))[0] == {
        "record": "cwe",
        "version": "4.20",
        "url": "https://cwe.mitre.org/data/xml/cwec_v4.20.xml.zip",
        "sha256": hashlib.sha256(b"4.20").hexdigest(),
    }


def test_a_link_written_on_the_older_record_joins_the_line(tmp_path):
    root = _library(tmp_path, ("cwe-4-21", "4.21", None))
    _rewritten(
        root / "records" / "other" / "cwe" / "record.yaml",
        "  superseded_by: []\n",
        "  superseded_by:\n    - cwe-4-21\n",
    )
    assert _releases(root) == [("cwe", "4.20"), ("cwe-4-21", "4.21")]


def test_a_cwe_list_record_no_link_joins_to_the_line_is_refused(tmp_path):
    # It could be a newer release whose link was lost, so it is refused, as the engine
    # refuses it (kriishnaa-18's review of #307), not left out.
    root = _library(tmp_path, ("cwe-4-21", "4.21", "cwe"), ("cwe-5-0", "5.0", None))
    with pytest.raises(cwe.CweError, match="no link joins to its cwe line: cwe-5-0"):
        cwe_reconcile.pinned_releases(load_library(root))


def test_a_release_that_pins_no_digest_is_refused(tmp_path):
    root = _library(tmp_path, ("cwe-4-21", "4.21", "cwe"))
    record = root / "records" / "other" / "cwe-4-21" / "record.yaml"
    _rewritten(record, hashlib.sha256(b"4.21").hexdigest(), "")
    with pytest.raises(cwe.CweError, match="cwe-4-21 record pins no SHA-256"):
        cwe_reconcile.pinned_releases(load_library(root))


def test_a_served_record_that_pins_no_cwe_list_file_is_refused(tmp_path):
    # Not a CWE List file, so not in the line: the engine refuses it first (#307) and
    # gives its own reason.
    root = _library(tmp_path, ("cwe-next", "4.21", "cwe"))
    _rewritten(
        root / "records" / "other" / "cwe-next" / "record.yaml",
        "https://cwe.mitre.org/data/xml/cwec_v4.21.xml.zip",
        "https://capec.mitre.org/data/xml/capec_v3.9.xml",
    )
    with pytest.raises(cwe.CweError, match="passes through cwe-next, which pins no CWE List file"):
        cwe_reconcile.pinned_releases(load_library(root))


# kriishnaa-18's review of 95d8c17: what the engine knows as a release, with its whole version


@pytest.mark.parametrize("newer", [True, False])
def test_a_release_ci_cannot_download_from_mitre_is_refused_not_left_out(tmp_path, newer):
    # A CWE List file's name, so the engine knows it as a release, but not MITRE's URL:
    # refused whether it is the newest release or one behind cwe, not left out of CI.
    version = "4.21" if newer else "4.19"
    root = _library(tmp_path, ("cwe-next", version, "cwe" if newer else None))
    if not newer:  # behind cwe: cwe supersedes it
        _rewritten(
            root / "records" / "other" / "cwe" / "record.yaml",
            "  supersedes: []\n",
            "  supersedes:\n    - cwe-next\n",
        )
    _rewritten(
        root / "records" / "other" / "cwe-next" / "record.yaml",
        f"https://cwe.mitre.org/data/xml/cwec_v{version}.xml.zip",
        f"https://example.org/cwec_v{version}.xml.zip",
    )
    with pytest.raises(
        cwe.CweError,
        match=rf"cwe-next record pins CWE {version} at https://example.org/cwec_v{version}"
        r"\.xml\.zip, which CI cannot reconcile",
    ):
        cwe_reconcile.pinned_releases(load_library(root))


def test_a_patch_release_keeps_its_whole_version_in_the_line(tmp_path):
    root = _library(tmp_path, ("cwe-4-21", "4.21", "cwe-4-20-1"), ("cwe-4-20-1", "4.20.1", "cwe"))
    assert _releases(root) == [("cwe", "4.20"), ("cwe-4-20-1", "4.20.1"), ("cwe-4-21", "4.21")]


def test_a_patch_release_behind_cwe_sorts_before_it(tmp_path):
    root = _library(tmp_path, ("cwe-4-19-1", "4.19.1", None), ("cwe-4-21", "4.21", "cwe"))
    _rewritten(
        root / "records" / "other" / "cwe" / "record.yaml",
        "  supersedes: []\n",
        "  supersedes:\n    - cwe-4-19-1\n",
    )
    assert _releases(root) == [("cwe-4-19-1", "4.19.1"), ("cwe", "4.20"), ("cwe-4-21", "4.21")]


def test_a_patch_release_no_link_joins_is_refused_not_left_out(tmp_path):
    # 95d8c17 left 4.19.1 out without a word: two numbers only.
    root = _library(tmp_path, ("cwe-4-21", "4.21", "cwe"), ("cwe-4-19-1", "4.19.1", None))
    with pytest.raises(cwe.CweError, match="no link joins to its cwe line: cwe-4-19-1"):
        cwe_reconcile.pinned_releases(load_library(root))


# kriishnaa-18's re-review of 1688071: CI's releases and the engine's served one agree


@pytest.mark.parametrize("linked", [True, False])
def test_a_cwe_list_url_that_cannot_be_read_is_refused_not_left_out(tmp_path, capsys, linked):
    # The engine refuses it, since it could be a newer release (cwe.release_version, #307),
    # and CI gives the engine's reason. On 1688071, CI left the unlinked one out without a
    # word, and refused the linked one only because its engine served it.
    root = _library(
        tmp_path, ("cwe-4-21", "4.21", "cwe"), ("cwe-4-22", "4.22", "cwe-4-21" if linked else None)
    )
    _rewritten(
        root / "records" / "other" / "cwe-4-22" / "record.yaml",
        "https://cwe.mitre.org/data/xml/cwec_v4.22.xml.zip",
        "https://[cwe.mitre.org/data/xml/cwec_v4.22.xml.zip",
    )
    library = load_library(root)
    reason = "cwe-4-22 record names a CWE List file in a URL that cannot be read"
    with pytest.raises(cwe.CweError, match=re.escape(reason)):
        cwe.served_record(library)
    with pytest.raises(cwe.CweError, match=re.escape(reason)):
        cwe_reconcile.pinned_releases(library)
    assert main(["--releases", str(root)]) == 2
    assert reason in capsys.readouterr().err


@pytest.mark.parametrize("where", ["newer record", "older record only", "through a patch"])
def test_the_newest_release_ci_reconciles_is_the_one_the_engine_serves(tmp_path, where):
    # A link written only on the older record put 4.21 in CI's list while the engine,
    # which followed only `supersedes` before #307, served 4.20.
    if where == "through a patch":
        releases = (("cwe-4-21", "4.21", "cwe-4-20-1"), ("cwe-4-20-1", "4.20.1", "cwe"))
    else:
        releases = (("cwe-4-21", "4.21", "cwe" if where == "newer record" else None),)
    root = _library(tmp_path, *releases)
    if where == "older record only":
        _rewritten(
            root / "records" / "other" / "cwe" / "record.yaml",
            "  superseded_by: []\n",
            "  superseded_by:\n    - cwe-4-21\n",
        )
    library = load_library(root)
    assert cwe.served_record(library).id == "cwe-4-21"
    assert cwe_reconcile.pinned_releases(library)[-1]["record"] == "cwe-4-21"


def test_a_served_release_older_than_the_newest_ci_reconciles_is_refused(tmp_path, monkeypatch):
    # A link written only on the older record, and a stand-in for the engine before #307,
    # which served cwe (4.20) for it while CI checked 4.21.
    root = _library(tmp_path, ("cwe-4-21", "4.21", None))
    _rewritten(
        root / "records" / "other" / "cwe" / "record.yaml",
        "  superseded_by: []\n",
        "  superseded_by:\n    - cwe-4-21\n",
    )
    library = load_library(root)
    monkeypatch.setattr(cwe, "served_record", lambda library: library.get("cwe"))
    with pytest.raises(
        cwe.CweError,
        match=r"the CWE release the engine serves \(cwe, 4\.20\) is older than the newest one "
        r"CI reconciles \(cwe-4-21, 4\.21\)",
    ):
        cwe_reconcile.pinned_releases(library)


def test_with_two_mistakes_ci_gives_the_engines_reason(tmp_path):
    # A fork, and a URL that names a CWE List file but cannot be read: CI asks the engine
    # before it reads any record, so it names the fork, as the engine does (the review
    # pass on this round).
    root = _library(tmp_path, ("cwe-4-21", "4.21", "cwe"), ("cwe-4-22", "4.22", "cwe"))
    _rewritten(
        root / "records" / "other" / "cwe-4-22" / "record.yaml",
        "https://cwe.mitre.org/data/xml/cwec_v4.22.xml.zip",
        "https://[cwe.mitre.org/data/xml/cwec_v4.22.xml.zip",
    )
    library = load_library(root)
    reason = "the library's CWE line forks: cwe-4-21, cwe-4-22 each supersede cwe"
    with pytest.raises(cwe.CweError, match=re.escape(reason)):
        cwe.served_record(library)
    with pytest.raises(cwe.CweError, match=re.escape(reason)):
        cwe_reconcile.pinned_releases(library)


def test_a_cwe_record_whose_url_cannot_be_read_gets_the_engines_reason(tmp_path):
    # Before this round, CI said only that the cwe record pins no CWE release.
    root = _library(tmp_path, ("cwe-4-21", "4.21", "cwe"))
    _rewritten(
        root / "records" / "other" / "cwe" / "record.yaml",
        "https://cwe.mitre.org/data/xml/cwec_v4.20.xml.zip",
        "https://[cwe.mitre.org/data/xml/cwec_v4.20.xml.zip",
    )
    reason = "the library's cwe record names a CWE List file in a URL that cannot be read"
    with pytest.raises(cwe.CweError, match=re.escape(reason)):
        cwe_reconcile.pinned_releases(load_library(root))


def test_a_release_keeps_its_files_spelling_of_its_version(tmp_path):
    # MITRE does not pad a number with a zero, but a file that did would be named as it is
    # in CI, and read as 4.21 by the engine, so CI does not refuse it against itself.
    root = _library(tmp_path, ("cwe-4-21", "4.021", "cwe"))
    assert cwe.release_version(load_library(root).get("cwe-4-21")) == (4, 21)
    assert _releases(root) == [("cwe", "4.20"), ("cwe-4-21", "4.021")]


WORKFLOW = TESTS.parents[1] / ".github" / "workflows" / "cwe.yml"


def _ci_step():
    """CI's whole-release step for a release, read from cwe.yml: its run text, the test
    files it runs, and its -k selection, so these tests follow the workflow."""
    jobs = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]
    (step,) = [
        s
        for s in jobs["reconcile"]["steps"]
        if s.get("name") == "The release's whole-release tests"
    ]
    run = step["run"]
    (selection,) = re.findall(r'-k "([^"]+)"', run)
    return run, re.findall(r"tests/test_\w+\.py", run), selection


def _ci_job_tests(**env):
    """CI's whole-release step for a release, with TMODEL_CWE_FULL naming no file, so
    every whole-release test skips, and `env` added."""
    _run, files, selection = _ci_step()
    clean = {k: v for k, v in os.environ.items() if not k.startswith("TMODEL_CWE_")}
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *files, "-k", selection],
        cwd=TESTS.parent,
        env={**clean, **env},
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )


def test_ci_sets_the_required_release_from_the_jobs_version():
    # Without the variable, or with an empty VERSION, the check would be off without a word.
    run, files, _selection = _ci_step()
    assert 'TMODEL_CWE_REQUIRE="${VERSION:?}"' in run
    assert [Path(f).stem for f in files] == [
        "test_load_cwe",
        "test_cwe_relationships",
        "test_cwe_reconcile",
    ]


def test_ci_fails_a_release_whose_whole_release_tests_all_skip():
    # 95d8c17's job for a release passed with every whole-release test skipped. The error
    # names each file the workflow runs, with how many of its tests passed on the release.
    run = _ci_job_tests(TMODEL_CWE_REQUIRE="4.21")
    assert run.returncode == 1, run.stdout
    assert "error: TMODEL_CWE_REQUIRE=4.21, but too few tests of CWE 4.21 passed in " in run.stdout
    for f in _ci_step()[1]:
        assert f"{Path(f).stem} (0 of " in run.stdout


def test_without_a_required_release_those_tests_may_skip():
    run = _ci_job_tests()
    assert run.returncode == 0, run.stdout
    assert "skipped" in run.stdout and "passed" not in run.stdout


@pytest.mark.parametrize("second", ["skips", "passes"])
def test_ci_counts_only_the_tests_that_passed_on_the_release(tmp_path, second):
    # A file was counted once a test was handed the zip, so one that skipped after that,
    # or a test deselected next to one that ran, still counted (the review of these fixes).
    fake = tmp_path / "cwec_v9.9.xml.zip"
    fake.write_bytes(b"a stand-in for MITRE's zip")
    digest = hashlib.sha256(fake.read_bytes()).hexdigest()
    conftest = (TESTS / "conftest.py").read_text(encoding="utf-8")
    (tmp_path / "conftest.py").write_text(
        conftest + f'\nCWE_RELEASES["9.9"] = "{digest}"\n', encoding="utf-8"
    )
    one = "def test_one(cwe_full):\n    cwe_full('9.9')\n"
    then = "    pytest.skip('after the file')\n" if second == "skips" else ""
    two = f"def test_two(cwe_full):\n    cwe_full('9.9')\n{then}"
    for name, body in [
        ("test_load_cwe", one),
        ("test_cwe_relationships", one),
        ("test_cwe_reconcile", f"import pytest\n\n\n{one}\n\n{two}"),
    ]:
        (tmp_path / f"{name}.py").write_text(body, encoding="utf-8")
    clean = {k: v for k, v in os.environ.items() if not k.startswith("TMODEL_CWE_")}
    run = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "--rootdir",
            str(tmp_path),
        ],
        cwd=tmp_path,
        env={**clean, "TMODEL_CWE_FULL": str(fake), "TMODEL_CWE_REQUIRE": "9.9"},
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    if second == "skips":
        assert run.returncode == 1, run.stdout
        assert "passed in test_cwe_reconcile (1 of 2)" in run.stdout
    else:
        assert run.returncode == 0, run.stdout


def test_a_record_whose_url_cannot_be_read_is_not_a_release(tmp_path, capsys):
    # urlparse raises ValueError for it, which made --releases end in a traceback.
    root = _library(tmp_path, ("cwe-4-21", "4.21", "cwe"), ("odd", "4.20", None))
    _rewritten(
        root / "records" / "other" / "odd" / "record.yaml",
        "https://cwe.mitre.org/data/xml/cwec_v4.20.xml.zip",
        "https://[bad/report.pdf",
    )
    assert _releases(root) == [("cwe", "4.20"), ("cwe-4-21", "4.21")]
    assert main(["--releases", str(root)]) == 0


def test_the_command_prints_a_patch_releases_whole_version(tmp_path, capsys):
    root = _library(tmp_path, ("cwe-4-20-1", "4.20.1", "cwe"))
    assert main(["--releases", str(root)]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert [(r["version"], r["url"].rsplit("/", 1)[1]) for r in printed] == [
        ("4.20", "cwec_v4.20.xml.zip"),
        ("4.20.1", "cwec_v4.20.1.xml.zip"),
    ]


def test_a_library_whose_cwe_record_pins_no_release_is_refused():
    with pytest.raises(cwe.CweError, match="the library's cwe record pins no CWE release"):
        cwe_reconcile.pinned_releases(load_library(LIBRARY))


def test_the_command_prints_the_releases_as_json(tmp_path, capsys):
    root = _library(tmp_path, ("cwe-4-21", "4.21", "cwe"))
    assert main(["--releases", str(root)]) == 0
    assert [r["version"] for r in json.loads(capsys.readouterr().out)] == ["4.20", "4.21"]


def test_the_command_says_why_it_cannot_list_the_releases(tmp_path, capsys):
    assert main(["--releases", str(LIBRARY)]) == 2
    assert capsys.readouterr().err == "error: the library's cwe record pins no CWE release\n"
    root = _library(tmp_path)
    (root / "records" / "other" / "cwe" / "record.yaml").write_text("id: [", encoding="utf-8")
    assert main(["--releases", str(root)]) == 2  # a library the build would refuse
    assert capsys.readouterr().err.startswith("error: ")


@pytest.mark.parametrize("extra", [["x.zip"], ["--json"], ["--check", "r.md"]])
def test_releases_takes_no_other_argument(extra):
    with pytest.raises(SystemExit) as stopped:
        main(["--releases", "lib", *extra])
    assert stopped.value.code == 2


def test_the_command_needs_a_file_or_releases():
    with pytest.raises(SystemExit) as stopped:
        main([])
    assert stopped.value.code == 2


def test_the_whole_420_release_is_lossless_and_the_committed_report_is_its_report(cwe_full):
    full = reconcile(*cwe_full("4.20"))
    assert full["lossless"] is True
    assert full["entries"]["by_kind_in_file"] == {"Weakness": 969, "Category": 422, "View": 59}
    assert full["references"]["in_file"] == 1026
    rel = full["relationships"]
    assert (rel["in_file"], rel["imported"], rel["distinct_in_file"]) == (6626, 6626, 6626)
    assert full["fields"]["checked"] == 2476 and full["fields"]["unknown"] == []
    without = full["views"]["entries_without_view"]
    assert full["views"]["entries_reached"] == 1371 and len(without) == 79
    assert sum(1 for x in without if x["status"] == "Deprecated") == 64
    assert all(x["view_type"] == "Implicit" for x in without if x["status"] != "Deprecated")
    assert full["views"]["named"]["entries_reached"] == full["views"]["named"]["imported"] == 1000
    for link in full["links"].values():
        assert link["values_differ"] == []
    assert (
        full["links"]["attack_pattern_links"]["in_file"],
        full["links"]["observed_examples"]["in_file"],
    ) == (1212, 3134)
    assert full["values"] == {"compared": 1450, "values_differ": [], "not_compared": []}
    answers = full["answers"]
    assert (answers["lookups"]["entries"], answers["lookups"]["weaknesses"]) == (1450, 969)
    assert answers["lookups"]["entries_differ"] == answers["lookups"]["exports_differ"] == []
    assert answers["catalog_differs"] == answers["not_read"] == answers["links_differ"] == []
    assert answers["field_counts_differ"] == []
    assert {k: (o["in_file"], o["exported"]) for k, o in full["objects"].items()} == {
        "weaknesses": (969, 969),
        "attack_patterns": (450, 450),
        "vulnerabilities": (2154, 2154),
        "assertions": (4329, 4329),
    }
    for o in full["objects"].values():
        assert o["missing"] == o["extra"] == o["repeated_differently"] == o["values_differ"] == []
    # two of the 17 implicit views are deprecated, so the rest are the 15 "other" ones
    assert (
        "the 64 deprecated entries (2 of them implicit views) and the 15 other implicit views"
        in (to_markdown(full))
    )
    assert to_markdown(full) == (REPORTS / "report-cwe-4.20.md").read_text(encoding="utf-8")


def test_the_whole_421_release_is_lossless_and_the_committed_report_is_its_report(cwe_full):
    # CWE 4.21, the release the app serves since #262 (#280)
    full = reconcile(*cwe_full("4.21"))
    assert full["lossless"] is True
    assert full["entries"]["by_kind_in_file"] == {"Weakness": 984, "Category": 431, "View": 62}
    assert full["references"]["in_file"] == 1081
    rel = full["relationships"]
    assert (rel["in_file"], rel["imported"], rel["distinct_in_file"]) == (6785, 6785, 6785)
    assert full["fields"]["checked"] == 2558 and full["fields"]["unknown"] == []
    without = full["views"]["entries_without_view"]
    assert full["views"]["entries_reached"] == 1398 and len(without) == 79
    assert sum(1 for x in without if x["status"] == "Deprecated") == 64
    assert all(x["view_type"] == "Implicit" for x in without if x["status"] != "Deprecated")
    assert full["views"]["named"]["entries_reached"] == full["views"]["named"]["imported"] == 1015
    for link in full["links"].values():
        assert link["values_differ"] == []
    assert (
        full["links"]["attack_pattern_links"]["in_file"],
        full["links"]["observed_examples"]["in_file"],
    ) == (1212, 3183)
    assert full["values"] == {"compared": 1477, "values_differ": [], "not_compared": []}
    answers = full["answers"]
    assert (answers["lookups"]["entries"], answers["lookups"]["weaknesses"]) == (1477, 984)
    assert answers["lookups"]["entries_differ"] == answers["lookups"]["exports_differ"] == []
    assert answers["catalog_differs"] == answers["not_read"] == answers["links_differ"] == []
    assert answers["field_counts_differ"] == []
    assert {k: (o["in_file"], o["exported"]) for k, o in full["objects"].items()} == {
        "weaknesses": (984, 984),
        "attack_patterns": (450, 450),
        "vulnerabilities": (2202, 2202),
        "assertions": (4384, 4384),
    }
    for o in full["objects"].values():
        assert o["missing"] == o["extra"] == o["repeated_differently"] == o["values_differ"] == []
    report = to_markdown(full)
    # what 4.20 does not have: the reference fields 4.21 first uses, and its new nature
    for row in ("| `Alt_URL` | 6 | 6 |", "| `Rationale` | 10 | 10 |", "| Overlaps | 3 | 3 |"):
        assert row in report
    assert report == (REPORTS / "report-cwe-4.21.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("version", ["4.20", "4.21"])
def test_on_the_whole_release_a_wrong_name_fails_the_ci_check(monkeypatch, cwe_full, version):
    # @paria03's case on each release CI checks: CWE-79 served with another name and no
    # description, its fields intact. The command CI runs must fail (#249, fourth review).
    path, sha256 = cwe_full(version)
    wrong = {"name": "Wrong weakness name", "description": ""}
    _losing(monkeypatch, lambda catalog: _with_entry(catalog, "CWE-79", **wrong))
    full, report = str(path), str(REPORTS / f"report-cwe-{version}.md")
    assert main([full, "--sha256", sha256, "--check", report]) == 1
    # and for the loss itself, not only because the report's text changed (#249 review)
    assert main([full, "--sha256", sha256]) == 1
    lossy = reconcile(full, sha256)
    assert lossy["lossless"] is False
    assert [(x["entry"], x["value"]) for x in lossy["values"]["values_differ"]] == [
        ("CWE-79", "name"),
        ("CWE-79", "description"),
    ]
