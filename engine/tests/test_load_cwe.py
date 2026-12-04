"""The CWE reader and its objects (#144): every field kept, the extraction's values found.

Runs on `fixtures/cwe/cwec_v4.20-sample.xml`, built from the library's 13 example files
(12 entries and 3 external references, copied verbatim from CWE 4.20), and compares what
it reads with what the library's extraction says an importer must find
(`fixtures/cwe/expected.json`, from its examples/expected.yaml). Set TMODEL_CWE_FULL to
MITRE's cwec_v4.20.xml.zip, cwec_v4.21.xml.zip or both, separated by `:`, to check each
whole release as well (`conftest.py`): 4.20 against the extraction's catalog-stats.yaml,
and 4.21 against the counts #280 locks in.
"""

import io
import json
import os
import shutil
import sys
import threading
import zipfile
import zlib
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from xml.etree import ElementTree

import pytest

from engine.load import cwe
from engine.load.library import load_library

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "cwe"
SAMPLE = FIXTURES / "cwec_v4.20-sample.xml"
SAMPLE_SHA256 = "e26b565b22747a93e88a999f24d1578299e53d6669011bb9c015e690fef26b43"
EXPECTED = json.loads((FIXTURES / "expected.json").read_text(encoding="utf-8"))
EXPECTED_ENTRIES = [e for fixture in EXPECTED.values() for e in fixture["entries"]]
# Values the extraction derives by reading the text, not fields an importer reads.
DERIVED = {
    "kind",
    "id",
    "cwe_ids_named_in_prose",
    "successor_machine_readable",
    "m2_mapping_decision",
    "modification_dates_ascending",
}
SAMPLE_NUMBERS = [1093, 1174, 1187, 373, 689, 692, 710, 769, 79]  # in file order


@pytest.fixture(scope="module")
def catalog():
    return cwe.load_catalog(SAMPLE, SAMPLE_SHA256)


# --- reading the sample ----------------------------------------------------------------


def test_sample_loads_with_its_pinned_digest(catalog):
    assert (catalog.name, catalog.version, catalog.date) == ("CWE", "4.20", "2026-04-30")
    assert (catalog.schema, catalog.file, catalog.sha256) == (
        "7.3",
        "cwec_v4.20-sample.xml",
        SAMPLE_SHA256,
    )
    assert [w.number for w in catalog.weaknesses] == SAMPLE_NUMBERS
    assert [c.id for c in catalog.categories] == ["CWE-411", "CWE-811"]
    assert [v.id for v in catalog.views] == ["CWE-709"]
    assert [r["@Reference_ID"] for r in catalog.references] == ["REF-7", "REF-44", "REF-726"]
    assert catalog.unknown == ()


def test_get_takes_any_spelling_of_an_id(catalog):
    assert catalog.get("CWE-79") is catalog.get("cwe-79") is catalog.get("79") is catalog.get(79)
    assert catalog.get("CWE-411").kind == "Category"
    assert catalog.get("CWE-99999") is None and catalog.get("not an id") is None


@pytest.mark.parametrize(
    "expected",
    EXPECTED_ENTRIES,
    ids=[f"{e['kind']}-{e.get('id', e.get('reference_id'))}" for e in EXPECTED_ENTRIES],
)
def test_every_entry_has_the_values_the_extraction_names(catalog, expected):
    if expected["kind"] == "External_Reference":
        fields = next(
            r for r in catalog.references if r["@Reference_ID"] == expected["reference_id"]
        )
    else:
        fields = catalog.get(expected["id"]).fields
    found = _read(expected["kind"], fields)
    for key, value in expected.items():
        if key not in DERIVED:
            assert _like(found[key], value) == value, key


def test_typed_fields_agree_with_the_entry(catalog):
    xss = catalog.get("CWE-79")
    assert (xss.abstraction, xss.structure, xss.status, xss.usage) == (
        "Base",
        "Simple",
        "Stable",
        "Allowed",
    )
    assert xss.description.startswith("The product does not neutralize or incorrectly")
    assert "XSS" in xss.alternate_terms
    assert xss.attack_patterns == tuple(f"CAPEC-{n}" for n in (209, 588, 591, 592, 63, 85))
    assert len(xss.observed_examples) == 20 and xss.mitigations == 12
    first = xss.observed_examples[0]
    assert first.reference.startswith("CVE-") and first.link.startswith("https://")
    assert xss.url == "https://cwe.mitre.org/data/definitions/79.html"
    view = catalog.get("CWE-709")
    assert (view.view_type, view.description) == (
        "Implicit",
        "This view displays Named Chains and their components.",
    )


# --- nothing lost ------------------------------------------------------------------------


def test_every_element_attribute_and_word_is_kept(catalog):
    root = ElementTree.parse(SAMPLE).getroot()
    entries = [e for container in root for e in container]
    kept = [
        *(c.fields for c in (*catalog.weaknesses, *catalog.categories, *catalog.views)),
        *catalog.references,
    ]
    by_key = {_key(f): f for f in kept}
    assert len(by_key) == len(entries)
    for element in entries:
        fields = by_key[(element.get("ID") or element.get("Reference_ID"))]
        assert _tally(fields) == _source_tally(element), element.get("ID")


def test_a_reference_cited_twice_is_kept_twice(catalog):
    cited = catalog.get("CWE-79").fields["References"][0]["Reference"]
    sections = [r.get("@Section", "") for r in cited if r["@External_Reference_ID"] == "REF-44"]
    assert [s.split(":")[0] for s in sections] == ['"Sin 2', '"Sin 3']


def test_interleaved_children_keep_their_order(catalog):
    root = ElementTree.parse(SAMPLE).getroot()
    source = next(w for w in root.iter(f"{{{cwe.CWE_NS}}}Weakness") if w.get("ID") == "79")
    example = next(source.iter(f"{{{cwe.CWE_NS}}}Demonstrative_Example"))
    kept = catalog.get("CWE-79").fields["Demonstrative_Examples"][0]["Demonstrative_Example"][0]
    assert [next(iter(item)) for item in kept["#items"]] == [
        child.tag.rpartition("}")[2] for child in example
    ]


def test_structured_text_keeps_its_markup(catalog):
    extended = catalog.get("CWE-79").fields["Extended_Description"][0]["#xhtml"]
    assert extended.startswith("<p>There are many variants of cross-site scripting")
    assert "xhtml:" not in extended and "xmlns" not in extended


def test_plain_text_is_never_read_as_markup():
    assert cwe.plain_text("if x < y and y > z") == "if x < y and y > z"
    assert cwe.plain_text({"#xhtml": "<p>if x &lt; y</p><p>and y &gt; z</p>"}) == (
        "if x < y and y > z"
    )
    assert cwe.plain_text({"@Date": "2008-04-11", "#text": "  Old  name "}) == "Old name"


def test_an_unknown_field_is_kept_and_reported(tmp_path):
    changed = tmp_path / "cwe.xml"
    text = SAMPLE.read_text(encoding="utf-8")
    changed.write_text(
        text.replace("<Mapping_Notes>", "<Future_Field>soon</Future_Field><Mapping_Notes>", 1),
        encoding="utf-8",
    )
    catalog = cwe.load_catalog(changed)
    assert catalog.unknown == (("Weakness/Future_Field", 1),)
    assert catalog.get("CWE-1093").fields["Future_Field"] == ("soon",)
    row = catalog.report()[-1]
    assert row == {
        "kind": "Weakness",
        "field": "Future_Field",
        "entries": 1,
        "maps_to": None,
        "known": False,
    }


def test_the_report_names_every_entry_field_and_where_it_goes(catalog):
    rows = catalog.report()
    assert len(rows) == sum(len(names) for names in cwe.ENTRY_FIELDS.values())
    by = {(r["kind"], r["field"]): r for r in rows}
    assert by[("Weakness", "Description")] == {
        "kind": "Weakness",
        "field": "Description",
        "entries": 9,
        "maps_to": "Weakness.description",
        "known": True,
    }
    assert by[("Weakness", "Potential_Mitigations")]["maps_to"] is None  # kept on the entry
    assert by[("External_Reference", "Author")]["entries"] == 3


def test_links_name_what_is_not_mapped(catalog):
    links = catalog.links()
    assert links["attack_pattern_links"] == 13
    assert links["observed_examples"] == 28
    assert links["observed_examples_without_cve_id"] == []
    assert links["attack_pattern_links_repeated"] == links["observed_examples_repeated"] == []


# --- refusing what is not the pinned catalog ------------------------------------------------


def test_other_bytes_than_the_pinned_ones_are_refused():
    with pytest.raises(cwe.CweError, match=f"SHA-256 {SAMPLE_SHA256} is not the 0+ the library"):
        cwe.load_catalog(SAMPLE, "0" * 64)


def test_the_zip_mitre_publishes_is_read(tmp_path):
    archive = tmp_path / "cwec_v4.20.xml.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(SAMPLE, "cwec_v4.20.xml")
    catalog = cwe.load_catalog(archive)
    assert catalog.file == "cwec_v4.20.xml.zip" and len(catalog.weaknesses) == 9


@pytest.mark.parametrize(
    "members, message",
    [((), "found nothing"), (("a.xml", "b.xml"), "found a.xml, b.xml"), (("a.txt",), "a.txt")],
)
def test_a_zip_must_hold_one_xml_file(tmp_path, members, message):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for name in members:
            z.writestr(name, SAMPLE.read_bytes())
    archive = tmp_path / "bad.zip"
    archive.write_bytes(buffer.getvalue() if members else b"PK\x03\x04 not a zip")
    with pytest.raises(cwe.CweError, match=message if members else "not a readable zip"):
        cwe.load_catalog(archive)


def test_an_entity_hidden_behind_a_comment_is_never_expanded(tmp_path):
    # The case from #233's review: before this check covered the whole file, the
    # catalog loaded and CWE-79's name began with the expanded entity.
    text = SAMPLE.read_text(encoding="utf-8")
    sneaky = text.replace(
        "?>", "?><!-- <Weakness_Catalog --><!DOCTYPE W [<!ENTITY e 'expanded'>]>", 1
    ).replace('Name="Improper Neutralization', 'Name="&e; Improper Neutralization', 1)
    bad = tmp_path / "sneaky.xml"
    bad.write_text(sneaky, encoding="utf-8")
    with pytest.raises(cwe.CweError, match="has a DOCTYPE or ENTITY declaration"):
        cwe.load_catalog(bad)


def test_corrupt_deflate_data_in_the_zip_is_a_cwe_error(tmp_path):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("cwec_v4.20.xml", SAMPLE.read_bytes())
    data = bytearray(buffer.getvalue())
    start = 30 + len("cwec_v4.20.xml")  # the local file header, then the compressed data
    data[start + 100 : start + 200] = b"\xff" * 100
    archive = tmp_path / "corrupt.zip"
    archive.write_bytes(bytes(data))
    with pytest.raises(cwe.CweError, match="not a readable zip") as caught:
        cwe.load_catalog(archive)
    assert isinstance(caught.value.__cause__, zlib.error)  # what escaped before (#233 review)


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda t: t.replace("?>", "?><!DOCTYPE x [<!ENTITY a 'b'>]>", 1), "DOCTYPE"),
        # a comment holding the root's name no longer hides a DOCTYPE behind it (#233 review)
        (
            lambda t: t.replace(
                "?>", "?><!-- <Weakness_Catalog --><!DOCTYPE W [<!ENTITY e 'x'>]>", 1
            ),
            "DOCTYPE or ENTITY",
        ),
        # and a declaration is refused wherever it is in the file
        (lambda t: t.replace("<Weaknesses>", "<Weaknesses><!-- <!ENTITY e 'x'> -->", 1), "ENTITY"),
        (lambda t: t.replace("cwe.mitre.org/cwe-7", "cwe.mitre.org/cwe-8", 1), "Schema 7"),
        (lambda t: "<root/>", "no Weakness_Catalog"),
        (lambda t: t[: len(t) // 2], "not well-formed"),
        (lambda t: t.replace('ID="1187"', 'ID="411"', 1), "both a Weakness and a Category"),
        (lambda t: t.replace('ID="1187" ', "", 1), "no whole-number ID"),
    ],
)
def test_what_is_not_a_cwe_schema_7_catalog_is_refused(tmp_path, change, message):
    bad = tmp_path / "bad.xml"
    bad.write_text(change(SAMPLE.read_text(encoding="utf-8")), encoding="utf-8")
    with pytest.raises(cwe.CweError, match=message):
        cwe.load_catalog(bad)


def test_a_file_over_the_size_limit_is_refused_before_it_is_read(monkeypatch):
    monkeypatch.setattr(cwe, "MAX_FILE_BYTES", SAMPLE.stat().st_size - 1)
    with pytest.raises(cwe.CweError, match="larger than .* bytes, so it is not read"):
        cwe.load_catalog(SAMPLE, SAMPLE_SHA256)
    monkeypatch.setattr(cwe, "MAX_FILE_BYTES", SAMPLE.stat().st_size)
    assert len(cwe.load_catalog(SAMPLE, SAMPLE_SHA256).weaknesses) == 9


def test_a_zip_whose_xml_is_over_the_size_limit_is_refused(tmp_path, monkeypatch):
    archive = tmp_path / "cwec_v4.20.xml.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(SAMPLE, "cwec_v4.20.xml")
    monkeypatch.setattr(cwe, "MAX_XML_BYTES", SAMPLE.stat().st_size - 1)
    with pytest.raises(cwe.CweError, match="cwec_v4.20.xml is larger than"):
        cwe.load_catalog(archive)


def test_a_missing_file_cannot_be_read(tmp_path):
    with pytest.raises(cwe.CweError, match="missing.xml: cannot read"):
        cwe.load_catalog(tmp_path / "missing.xml")


@pytest.mark.parametrize("kind", ["directory", "device"])
def test_only_a_regular_file_is_read(tmp_path, kind):
    target = tmp_path if kind == "directory" else Path(os.devnull)
    if not target.exists():
        pytest.skip(f"no {os.devnull} here")
    with pytest.raises(cwe.CweError, match="cannot read|not a regular file"):
        cwe.load_catalog(target)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no FIFOs on this platform")
def test_a_fifo_is_refused_without_waiting_for_a_writer(tmp_path):
    fifo = tmp_path / "cwec_v4.20.xml"
    os.mkfifo(fifo)
    errors = []

    def load():
        try:
            cwe.load_catalog(fifo)
        except cwe.CweError as exc:
            errors.append(str(exc))

    worker = threading.Thread(target=load, daemon=True)
    worker.start()
    worker.join(timeout=10)
    waited = worker.is_alive()
    if waited:  # open the FIFO's other end, so the thread can finish
        os.close(os.open(fifo, os.O_WRONLY | os.O_NONBLOCK))
        worker.join(timeout=10)
    assert not waited, "load_catalog waited for a writer instead of refusing the FIFO"
    assert errors == ["cwec_v4.20.xml: not a regular file, so it is not read"]


def test_cached_catalog_reloads_only_when_the_bytes_change(tmp_path):
    copy = tmp_path / "cwe.xml"
    copy.write_bytes(SAMPLE.read_bytes())
    first = cwe.cached_catalog(copy, SAMPLE_SHA256)
    assert cwe.cached_catalog(copy, SAMPLE_SHA256.upper()) is first
    copy.write_bytes(SAMPLE.read_bytes().replace(b"Improper Neutral", b"Improper neutral", 1))
    with pytest.raises(cwe.CweError, match="is not the"):
        cwe.cached_catalog(copy, SAMPLE_SHA256)


def test_configured_catalog_reads_the_variable(monkeypatch):
    monkeypatch.delenv(cwe.CATALOG_ENV, raising=False)
    assert cwe.configured_catalog() is None
    monkeypatch.setenv(cwe.CATALOG_ENV, "  ")
    assert cwe.configured_catalog() is None
    monkeypatch.setenv(cwe.CATALOG_ENV, str(SAMPLE))
    assert cwe.configured_catalog() == SAMPLE


# The release the pinned library serves: its newest CWE record, cwe-4-21 (DL-0065).
PINNED_URL = "https://cwe.mitre.org/data/xml/cwec_v4.21.xml.zip"
PINNED_SHA256 = "5225e2b4976696b5b90b62cdad0ddab4e8898103d61350971e366a377e718862"
PINNED_LIBRARY = Path(__file__).resolve().parents[2] / "library"


def test_bundled_name_is_the_urls_last_segment():
    assert cwe.bundled_name(PINNED_URL) == "cwec_v4.21.xml.zip"


@pytest.mark.skipif(
    not (PINNED_LIBRARY / "records").is_dir(), reason="library submodule not checked out"
)
def test_the_pinned_library_serves_cwe_4_21():
    # A tripwire: a library bump that brings a newer CWE record changes what the app
    # ships, so it fails here until the same pull request says so.
    record = cwe.served_record(load_library(PINNED_LIBRARY))
    assert record is not None
    assert (record.id, record.content.url, record.content.sha256) == (
        "cwe-4-21",
        PINNED_URL,
        PINNED_SHA256,
    )
    assert record.related("supersedes") == ("cwe",)


def test_packaged_engine_reads_its_bundled_release(monkeypatch, tmp_path):
    # ADR-0014: bin/build-engine bundles the pinned release below _MEIPASS/catalogs.
    monkeypatch.delenv(cwe.CATALOG_ENV, raising=False)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    bundled = tmp_path / cwe.BUNDLED_CATALOGS / "cwec_v4.21.xml.zip"
    bundled.parent.mkdir()
    bundled.write_bytes(b"release bytes")
    assert cwe.configured_catalog(PINNED_URL) == bundled
    assert cwe.configured_catalog() is None  # without the pinned url there is nothing to find


def test_packaged_engine_without_a_bundled_release_has_none(monkeypatch, tmp_path):
    monkeypatch.delenv(cwe.CATALOG_ENV, raising=False)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert cwe.configured_catalog(PINNED_URL) is None


def test_the_variable_still_wins_in_a_packaged_engine(monkeypatch, tmp_path):
    monkeypatch.setenv(cwe.CATALOG_ENV, str(SAMPLE))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert cwe.configured_catalog(PINNED_URL) == SAMPLE


# --- which library record is served ----------------------------------------------------

LINE_LIBRARY = FIXTURES / "library"  # one record: cwe, pinning the sample


def _add_release(root: Path, record_id: str, supersedes: str | None) -> None:
    """A copy of the test library's cwe record as a newer release that supersedes another,
    or, with `supersedes` None, one that names no older record itself."""
    text = (LINE_LIBRARY / "records" / "other" / "cwe" / "record.yaml").read_text(encoding="utf-8")
    text = text.replace("id: cwe\n", f"id: {record_id}\n", 1)
    if supersedes is not None:
        text = text.replace("  supersedes: []\n", f"  supersedes:\n    - {supersedes}\n", 1)
    folder = root / "records" / "other" / record_id
    folder.mkdir(parents=True)
    (folder / "record.yaml").write_text(text, encoding="utf-8")


def _superseded_by(root: Path, record_id: str, *newer: str) -> None:
    """Name `newer` in `record_id`'s superseded_by: the link written on the older record."""
    path = root / "records" / "other" / record_id / "record.yaml"
    text = path.read_text(encoding="utf-8")
    listed = "".join(f"    - {n}\n" for n in newer)
    assert "  superseded_by: []\n" in text
    path.write_text(
        text.replace("  superseded_by: []\n", f"  superseded_by:\n{listed}", 1), encoding="utf-8"
    )


def test_a_library_with_one_cwe_record_serves_it():
    assert cwe.served_record(load_library(LINE_LIBRARY)).id == "cwe"


def test_the_newest_release_in_the_line_is_served(tmp_path):
    shutil.copytree(LINE_LIBRARY, tmp_path / "lib")
    _add_release(tmp_path / "lib", "cwe-4-21", "cwe")
    _add_release(tmp_path / "lib", "cwe-4-22", "cwe-4-21")
    assert cwe.served_record(load_library(tmp_path / "lib")).id == "cwe-4-22"


def test_a_line_that_forks_is_refused(tmp_path):
    shutil.copytree(LINE_LIBRARY, tmp_path / "lib")
    _add_release(tmp_path / "lib", "cwe-4-21", "cwe")
    _add_release(tmp_path / "lib", "cwe-x", "cwe")
    with pytest.raises(cwe.CweError, match="forks: cwe-4-21, cwe-x each supersede cwe"):
        cwe.served_record(load_library(tmp_path / "lib"))


def test_a_release_linked_only_from_the_older_record_is_served(tmp_path):
    # #279: the newer record names no older one; the older says it is superseded_by it.
    shutil.copytree(LINE_LIBRARY, tmp_path / "lib")
    _add_release(tmp_path / "lib", "cwe-4-21", None)
    _superseded_by(tmp_path / "lib", "cwe", "cwe-4-21")
    assert cwe.served_record(load_library(tmp_path / "lib")).id == "cwe-4-21"


def test_a_link_written_on_both_records_is_one_release(tmp_path):
    shutil.copytree(LINE_LIBRARY, tmp_path / "lib")
    _add_release(tmp_path / "lib", "cwe-4-21", "cwe")
    _superseded_by(tmp_path / "lib", "cwe", "cwe-4-21")
    assert cwe.served_record(load_library(tmp_path / "lib")).id == "cwe-4-21"


def test_a_line_linked_each_way_by_turns_is_followed_to_its_end(tmp_path):
    shutil.copytree(LINE_LIBRARY, tmp_path / "lib")
    _add_release(tmp_path / "lib", "cwe-4-21", None)
    _superseded_by(tmp_path / "lib", "cwe", "cwe-4-21")
    _add_release(tmp_path / "lib", "cwe-4-22", "cwe-4-21")
    assert cwe.served_record(load_library(tmp_path / "lib")).id == "cwe-4-22"


def test_two_releases_named_from_either_side_are_a_fork(tmp_path):
    shutil.copytree(LINE_LIBRARY, tmp_path / "lib")
    _add_release(tmp_path / "lib", "cwe-4-21", "cwe")
    _add_release(tmp_path / "lib", "cwe-x", None)
    _superseded_by(tmp_path / "lib", "cwe", "cwe-x")
    with pytest.raises(cwe.CweError, match="forks: cwe-4-21, cwe-x each supersede cwe"):
        cwe.served_record(load_library(tmp_path / "lib"))


def test_a_line_that_loops_back_through_either_link_is_refused(tmp_path):
    shutil.copytree(LINE_LIBRARY, tmp_path / "lib")
    _add_release(tmp_path / "lib", "cwe-4-21", "cwe")
    _superseded_by(tmp_path / "lib", "cwe-4-21", "cwe")  # and back again, from the newer record
    with pytest.raises(cwe.CweError, match="loops back to cwe"):
        cwe.served_record(load_library(tmp_path / "lib"))


def test_a_loop_further_along_the_line_is_refused(tmp_path):
    # the loop leaves cwe behind: cwe-4-22 names cwe-4-21, which it supersedes, as newer
    shutil.copytree(LINE_LIBRARY, tmp_path / "lib")
    _add_release(tmp_path / "lib", "cwe-4-21", "cwe")
    _add_release(tmp_path / "lib", "cwe-4-22", "cwe-4-21")
    _superseded_by(tmp_path / "lib", "cwe-4-22", "cwe-4-21")
    with pytest.raises(cwe.CweError, match="loops back to cwe-4-21"):
        cwe.served_record(load_library(tmp_path / "lib"))


def test_a_newer_release_the_library_does_not_hold_is_refused(tmp_path):
    # Serving cwe here would fall behind the release the library says replaces it. The
    # engine's loader checks neither a relation's name nor its target, so this is the check.
    shutil.copytree(LINE_LIBRARY, tmp_path / "lib")
    _superseded_by(tmp_path / "lib", "cwe", "cwe-9-99", "cwe-9-99")  # named once below
    with pytest.raises(
        cwe.CweError,
        match="cwe is superseded by cwe-9-99, which the library does not hold or could not read$",
    ):
        cwe.served_record(load_library(tmp_path / "lib"))


def test_a_missing_release_further_along_the_line_is_refused(tmp_path):
    shutil.copytree(LINE_LIBRARY, tmp_path / "lib")
    _add_release(tmp_path / "lib", "cwe-4-21", "cwe")
    _superseded_by(tmp_path / "lib", "cwe-4-21", "cwe-9-99")
    with pytest.raises(cwe.CweError, match="cwe-4-21 is superseded by cwe-9-99, which"):
        cwe.served_record(load_library(tmp_path / "lib"))


def _pinning(root: Path, record_id: str, url: str) -> None:
    """`record_id`'s content.url set to `url`."""
    path = root / "records" / "other" / record_id / "record.yaml"
    text = path.read_text(encoding="utf-8")
    old = "  url: engine/tests/fixtures/cwe/cwec_v4.20-sample.xml\n"
    assert old in text
    path.write_text(text.replace(old, f"  url: {url}\n", 1), encoding="utf-8")


def test_a_newer_record_that_pins_no_cwe_list_file_is_refused(tmp_path):
    # kriishnaa-18's review of #307: a line through another catalog's record, CAPEC's say
    shutil.copytree(LINE_LIBRARY, tmp_path / "lib")
    _add_release(tmp_path / "lib", "capec", "cwe")
    _pinning(tmp_path / "lib", "capec", "https://capec.mitre.org/data/xml/capec_v3.9.xml")
    with pytest.raises(cwe.CweError, match="passes through capec, which pins no CWE List file"):
        cwe.served_record(load_library(tmp_path / "lib"))


def test_a_newer_record_that_supersedes_another_is_refused(tmp_path):
    # Both ends of a link must agree: cwe says cwe-4-21 follows it, and cwe-4-21 says it
    # follows cwe-4-19.
    shutil.copytree(LINE_LIBRARY, tmp_path / "lib")
    _add_release(tmp_path / "lib", "cwe-4-21", "cwe-4-19")
    _superseded_by(tmp_path / "lib", "cwe", "cwe-4-21")
    with pytest.raises(
        cwe.CweError, match="cwe is superseded by cwe-4-21, but cwe-4-21 supersedes cwe-4-19"
    ):
        cwe.served_record(load_library(tmp_path / "lib"))


@pytest.mark.parametrize("supersedes", [None, "cwe-4-20b"])
def test_a_cwe_list_record_no_link_joins_to_the_line_is_refused(tmp_path, supersedes):
    # A newer release whose link was lost, or names a record the library does not hold:
    # serving 4.20 would fall behind it without a word.
    shutil.copytree(LINE_LIBRARY, tmp_path / "lib")
    _add_release(tmp_path / "lib", "cwe-4-21", supersedes)
    with pytest.raises(cwe.CweError, match="no link joins to its cwe line: cwe-4-21"):
        cwe.served_record(load_library(tmp_path / "lib"))


def test_records_of_other_files_and_older_releases_are_not_strays(tmp_path):
    # A record about one weakness (as the library's cwe-1426-genai-output-validation is),
    # and an older release linked behind cwe, leave cwe served.
    shutil.copytree(LINE_LIBRARY, tmp_path / "lib")
    _add_release(tmp_path / "lib", "cwe-1426-genai-output-validation", None)
    _pinning(
        tmp_path / "lib",
        "cwe-1426-genai-output-validation",
        "https://cwe.mitre.org/data/definitions/1426.html",
    )
    _add_release(tmp_path / "lib", "cwe-4-19", None)
    _superseded_by(tmp_path / "lib", "cwe-4-19", "cwe")
    assert cwe.served_record(load_library(tmp_path / "lib")).id == "cwe"


def _supersedes(root: Path, record_id: str, *older: str) -> None:
    """Name `older` in `record_id`'s supersedes: the link written on the newer record."""
    path = root / "records" / "other" / record_id / "record.yaml"
    text = path.read_text(encoding="utf-8")
    assert "  supersedes: []\n" in text
    listed = "".join(f"    - {o}\n" for o in older)
    path.write_text(
        text.replace("  supersedes: []\n", f"  supersedes:\n{listed}", 1), encoding="utf-8"
    )


def _release(version: str) -> str:
    return f"https://cwe.mitre.org/data/xml/cwec_v{version}.xml.zip"


def test_a_record_of_a_release_that_failed_to_load_is_refused(tmp_path):
    # The engine reads the library without strict checks: a newer release that fails to
    # load would drop out and leave 4.20 served without a word.
    shutil.copytree(LINE_LIBRARY, tmp_path / "lib")
    _add_release(tmp_path / "lib", "cwe-4-21", "cwe")
    path = tmp_path / "lib" / "records" / "other" / "cwe-4-21" / "record.yaml"
    path.write_text(path.read_text(encoding="utf-8") + "relations: [\n", encoding="utf-8")
    library = load_library(tmp_path / "lib", strict=False)
    assert library.problems
    with pytest.raises(cwe.CweError, match="failed to load and could be CWE releases .*cwe-4-21"):
        cwe.served_record(library)


def test_another_record_that_failed_to_load_leaves_the_line_alone(tmp_path):
    # The library's own main has records that fail (an empty title, say); one that names no
    # CWE List file cannot be a release, so the Weaknesses tab still has its catalog.
    shutil.copytree(LINE_LIBRARY, tmp_path / "lib")
    folder = tmp_path / "lib" / "records" / "other" / "not-a-release"
    folder.mkdir(parents=True)
    (folder / "record.yaml").write_text("id: [\n", encoding="utf-8")
    library = load_library(tmp_path / "lib", strict=False)
    assert library.problems
    assert cwe.served_record(library).id == "cwe"


@pytest.mark.parametrize("written_on", ["newer", "older"])
def test_a_newer_release_linked_the_wrong_way_is_refused(tmp_path, written_on):
    # 4.21 written as the one cwe supersedes: joined to the line, never served, so 4.20 would
    # be served in its place (the review of #307's fixes)
    shutil.copytree(LINE_LIBRARY, tmp_path / "lib")
    _add_release(tmp_path / "lib", "cwe-4-21", None)
    _pinning(tmp_path / "lib", "cwe-4-21", _release("4.21"))
    if written_on == "newer":
        _superseded_by(tmp_path / "lib", "cwe-4-21", "cwe")
    else:
        _supersedes(tmp_path / "lib", "cwe", "cwe-4-21")
    with pytest.raises(
        cwe.CweError, match="newer than cwe, the release its cwe line leads to: cwe-4-21"
    ):
        cwe.served_record(load_library(tmp_path / "lib"))


def test_a_newer_release_off_a_release_behind_cwe_is_refused(tmp_path):
    shutil.copytree(LINE_LIBRARY, tmp_path / "lib")
    _add_release(tmp_path / "lib", "cwe-4-19", None)
    _pinning(tmp_path / "lib", "cwe-4-19", _release("4.19"))
    _supersedes(tmp_path / "lib", "cwe", "cwe-4-19")
    _add_release(tmp_path / "lib", "cwe-4-22", "cwe-4-19")
    _pinning(tmp_path / "lib", "cwe-4-22", _release("4.22"))
    with pytest.raises(
        cwe.CweError, match="newer than cwe, the release its cwe line leads to: cwe-4-22"
    ):
        cwe.served_record(load_library(tmp_path / "lib"))


def test_a_newer_release_named_as_superseded_by_an_older_one_is_refused(tmp_path):
    shutil.copytree(LINE_LIBRARY, tmp_path / "lib")
    _add_release(tmp_path / "lib", "cwe-4-21", "cwe")
    _pinning(tmp_path / "lib", "cwe-4-21", _release("4.21"))
    _add_release(tmp_path / "lib", "cwe-4-22", None)
    _pinning(tmp_path / "lib", "cwe-4-22", _release("4.22"))
    _superseded_by(tmp_path / "lib", "cwe-4-22", "cwe-4-21")
    with pytest.raises(cwe.CweError, match="newer than cwe-4-21, .*: cwe-4-22"):
        cwe.served_record(load_library(tmp_path / "lib"))


def test_a_cwe_record_that_names_capec_as_its_successor_is_refused(tmp_path):
    shutil.copytree(LINE_LIBRARY, tmp_path / "lib")
    _add_release(tmp_path / "lib", "capec", None)
    _pinning(tmp_path / "lib", "capec", "https://capec.mitre.org/data/xml/capec_v3.9.xml")
    _superseded_by(tmp_path / "lib", "cwe", "capec")
    with pytest.raises(cwe.CweError, match="passes through capec, which pins no CWE List file"):
        cwe.served_record(load_library(tmp_path / "lib"))


def test_a_library_without_a_cwe_record_serves_none(tmp_path):
    shutil.copytree(LINE_LIBRARY, tmp_path / "lib")
    shutil.rmtree(tmp_path / "lib" / "records" / "other" / "cwe")
    _add_release(tmp_path / "lib", "cwe-4-21", "cwe")  # superseding a record that is not there
    assert cwe.served_record(load_library(tmp_path / "lib", strict=False)) is None


# kriishnaa-18's re-review of 905948d: every predecessor, read from both sides of the link


def _capec(root: Path) -> None:
    """A record of CAPEC's release, which pins no CWE List file."""
    _add_release(root, "capec", None)
    _pinning(root, "capec", "https://capec.mitre.org/data/xml/capec_v3.9.xml")


@pytest.mark.parametrize(
    "extra, said",
    [
        ("capec", "cwe-4-21 supersedes capec as well$"),
        (
            "cwe-4-19",
            "cwe-4-21 supersedes cwe-4-19 as well, which the library does not hold or could "
            "not read$",
        ),
    ],
)
def test_a_newer_record_that_supersedes_another_as_well_is_refused(tmp_path, extra, said):
    # Her example, supersedes [cwe, capec], named cwe, so it passed; so did one naming a
    # record the library does not hold.
    shutil.copytree(LINE_LIBRARY, tmp_path / "lib")
    _capec(tmp_path / "lib")
    _add_release(tmp_path / "lib", "cwe-4-21", None)
    _supersedes(tmp_path / "lib", "cwe-4-21", "cwe", extra)
    with pytest.raises(cwe.CweError, match=f"cwe is superseded by cwe-4-21, but {said}"):
        cwe.served_record(load_library(tmp_path / "lib"))


def test_a_newer_record_that_supersedes_a_release_behind_cwe_as_well_is_refused(tmp_path):
    # Naming every older release: cwe-4-19, behind cwe, is not the record before cwe-4-21.
    shutil.copytree(LINE_LIBRARY, tmp_path / "lib")
    _add_release(tmp_path / "lib", "cwe-4-19", None)
    _supersedes(tmp_path / "lib", "cwe", "cwe-4-19")
    _add_release(tmp_path / "lib", "cwe-4-21", None)
    _supersedes(tmp_path / "lib", "cwe-4-21", "cwe", "cwe-4-19")
    with pytest.raises(cwe.CweError, match="but cwe-4-21 supersedes cwe-4-19 as well$"):
        cwe.served_record(load_library(tmp_path / "lib"))


@pytest.mark.parametrize("other", ["capec", "cwe-4-19"])
def test_another_record_said_to_be_superseded_by_the_next_release_is_refused(tmp_path, other):
    # The other side of the link: a record whose superseded_by names cwe-4-21, which
    # follows cwe.
    shutil.copytree(LINE_LIBRARY, tmp_path / "lib")
    if other == "capec":
        _capec(tmp_path / "lib")
    else:
        _add_release(tmp_path / "lib", other, None)
    _add_release(tmp_path / "lib", "cwe-4-21", "cwe")
    _superseded_by(tmp_path / "lib", other, "cwe-4-21")
    with pytest.raises(cwe.CweError, match=f"but {other} says it is superseded by cwe-4-21$"):
        cwe.served_record(load_library(tmp_path / "lib"))


@pytest.mark.parametrize(
    "link, said",
    [
        ("supersedes", "cwe supersedes capec, which pins no CWE List file$"),
        ("superseded_by", "capec says it is superseded by cwe, but pins no CWE List file$"),
        ("missing", "cwe supersedes cwe-4-19, which the library does not hold or could not read$"),
    ],
)
def test_the_first_record_supersedes_only_older_releases_the_library_holds(tmp_path, link, said):
    shutil.copytree(LINE_LIBRARY, tmp_path / "lib")
    _capec(tmp_path / "lib")
    if link == "supersedes":
        _supersedes(tmp_path / "lib", "cwe", "capec")
    elif link == "superseded_by":
        _superseded_by(tmp_path / "lib", "capec", "cwe")
    else:
        _supersedes(tmp_path / "lib", "cwe", "cwe-4-19")
    with pytest.raises(cwe.CweError, match=f"the library's CWE line is broken: {said}"):
        cwe.served_record(load_library(tmp_path / "lib"))


def test_every_link_of_a_longer_line_is_checked(tmp_path):
    # Not only the first link: cwe-4-22, two releases on, supersedes capec as well.
    shutil.copytree(LINE_LIBRARY, tmp_path / "lib")
    _capec(tmp_path / "lib")
    _add_release(tmp_path / "lib", "cwe-4-21", "cwe")
    _add_release(tmp_path / "lib", "cwe-4-22", None)
    _supersedes(tmp_path / "lib", "cwe-4-22", "cwe-4-21", "capec")
    with pytest.raises(
        cwe.CweError,
        match="cwe-4-21 is superseded by cwe-4-22, but cwe-4-22 supersedes capec as well$",
    ):
        cwe.served_record(load_library(tmp_path / "lib"))


# The review of these fixes: the line behind cwe, and patch releases


def _behind(root: Path, *older: str) -> None:
    """Releases behind cwe, oldest last: cwe supersedes older[0], which supersedes older[1]."""
    _supersedes(root, "cwe", older[0])
    for newer, release in zip(older, older[1:], strict=False):
        _supersedes(root, newer, release)


@pytest.mark.parametrize(
    "shape, said",
    [
        ("missing", "cwe-4-19 is superseded by cwe-4-22, which the library does not hold or"),
        ("also", "cwe-4-19 is superseded by cwe, but also by cwe-x$"),
        ("fork", "forks behind cwe: cwe supersedes cwe-4-18, cwe-4-19$"),
        ("further", "cwe-4-18 is superseded by cwe-4-19, but also by cwe-x$"),
        ("capec", "cwe-4-19 supersedes capec, which pins no CWE List file$"),
    ],
)
def test_a_mistake_behind_cwe_is_refused(tmp_path, shape, said):
    # No release behind cwe is served, but each of these is a mistake in the line.
    shutil.copytree(LINE_LIBRARY, tmp_path / "lib")
    root = tmp_path / "lib"
    for older in ("cwe-4-19", "cwe-4-18"):
        _add_release(root, older, None)
    if shape == "fork":
        _supersedes(root, "cwe", "cwe-4-19", "cwe-4-18")
    elif shape == "capec":
        _capec(root)
        _supersedes(root, "cwe", "cwe-4-19")
        _supersedes(root, "cwe-4-19", "cwe-4-18", "capec")
    else:
        _behind(root, "cwe-4-19", "cwe-4-18")
    if shape in ("also", "further"):
        _add_release(root, "cwe-x", None)
    if shape == "missing":
        _superseded_by(root, "cwe-4-19", "cwe", "cwe-4-22")
    elif shape == "also":
        _superseded_by(root, "cwe-4-19", "cwe", "cwe-x")
    elif shape == "further":
        _superseded_by(root, "cwe-4-18", "cwe-4-19", "cwe-x")
    with pytest.raises(cwe.CweError, match=said):
        cwe.served_record(load_library(root))


def test_a_line_behind_cwe_that_is_one_chain_is_not_refused(tmp_path):
    shutil.copytree(LINE_LIBRARY, tmp_path / "lib")
    for older in ("cwe-4-19", "cwe-4-18"):
        _add_release(tmp_path / "lib", older, None)
    _behind(tmp_path / "lib", "cwe-4-19", "cwe-4-18")
    _superseded_by(tmp_path / "lib", "cwe-4-18", "cwe-4-19")  # the same link, from the other side
    _add_release(tmp_path / "lib", "cwe-4-21", "cwe")
    assert cwe.served_record(load_library(tmp_path / "lib")).id == "cwe-4-21"


@pytest.mark.parametrize(
    "url, version",
    [
        (_release("4.21"), (4, 21)),
        (_release("4.19.1"), (4, 19, 1)),
        ("engine/tests/fixtures/cwe/cwec_v4.20-sample.xml", (4, 20)),
        ("https://cwe.mitre.org/data/xml/cwec_v4.xml.zip", None),
        ("https://capec.mitre.org/data/xml/capec_v3.9.xml", None),
        ("https://[bad/report.pdf", None),  # urlparse refuses it, and it names no release
    ],
)
def test_a_release_keeps_every_number_of_its_version(tmp_path, url, version):
    shutil.copytree(LINE_LIBRARY, tmp_path / "lib")
    _pinning(tmp_path / "lib", "cwe", url)
    record = load_library(tmp_path / "lib", strict=False).get("cwe")
    assert cwe.release_version(record) == version


@pytest.mark.parametrize("written", ["behind", "ahead"])
def test_a_patch_release_left_behind_is_newer_and_refused(tmp_path, written):
    # 4.20.1 read as (4, 20) was no newer than cwe's 4.20, so cwe was served; and a line
    # 4.20, 4.21.1, 4.21 served 4.21.
    shutil.copytree(LINE_LIBRARY, tmp_path / "lib")
    root = tmp_path / "lib"
    if written == "behind":
        _add_release(root, "cwe-4-20-1", None)
        _pinning(root, "cwe-4-20-1", _release("4.20.1"))
        _supersedes(root, "cwe", "cwe-4-20-1")
        said = "newer than cwe, the release its cwe line leads to: cwe-4-20-1"
    else:
        _add_release(root, "cwe-4-21-1", "cwe")
        _pinning(root, "cwe-4-21-1", _release("4.21.1"))
        _add_release(root, "cwe-4-21", "cwe-4-21-1")
        _pinning(root, "cwe-4-21", _release("4.21"))
        said = "newer than cwe-4-21, the release its cwe line leads to: cwe-4-21-1"
    with pytest.raises(cwe.CweError, match=said):
        cwe.served_record(load_library(root))


def test_a_record_whose_url_cannot_be_read_is_not_a_release(tmp_path):
    # urlparse raises ValueError for it, which the Weaknesses tab answered as a bad request.
    shutil.copytree(LINE_LIBRARY, tmp_path / "lib")
    _add_release(tmp_path / "lib", "odd", None)
    _pinning(tmp_path / "lib", "odd", "https://[bad/report.pdf")
    assert cwe.served_record(load_library(tmp_path / "lib", strict=False)).id == "cwe"


@pytest.mark.parametrize("linked", [False, True])
def test_a_release_whose_url_cannot_be_read_is_refused(tmp_path, linked):
    # kriishnaa-18's re-review of b6c079a: a 4.22 record whose URL urlparse refuses was
    # passed over as no release, so 4.21 was served without a word, linked or not.
    shutil.copytree(LINE_LIBRARY, tmp_path / "lib")
    _add_release(tmp_path / "lib", "cwe-4-21", "cwe")
    _pinning(tmp_path / "lib", "cwe-4-21", _release("4.21"))
    _add_release(tmp_path / "lib", "cwe-4-22", "cwe-4-21" if linked else None)
    _pinning(tmp_path / "lib", "cwe-4-22", "https://[bad/data/xml/cwec_v4.22.xml.zip")
    with pytest.raises(
        cwe.CweError, match="cwe-4-22 record names a CWE List file in a URL that cannot be read"
    ):
        cwe.served_record(load_library(tmp_path / "lib", strict=False))


# --- fields newer releases add ---------------------------------------------------------


def test_the_reference_fields_cwe_4_21_carries_are_known(tmp_path):
    # Schema 8.0 (CWE 5.0) declares these five; CWE 4.21 carries them in its 7.x file.
    added = (
        "<Alt_URL>https://example.org/preprint.pdf</Alt_URL>"
        "<Alt_URL_Date>2026-10-23</Alt_URL_Date><Media_Type>PDF</Media_Type>"
        "<Access_Restrictions>Proprietary-Subscription</Access_Restrictions>"
        "<Rationale>Why the reference applies.</Rationale>"
    )
    changed = tmp_path / "cwe.xml"
    text = SAMPLE.read_text(encoding="utf-8")
    changed.write_text(
        text.replace("</External_Reference>", added + "</External_Reference>", 1),
        encoding="utf-8",
    )
    catalog = cwe.load_catalog(changed)
    assert catalog.unknown == ()
    assert catalog.references[0]["Media_Type"] == ("PDF",)
    assert catalog.references[0]["Rationale"] == ("Why the reference applies.",)


def test_an_undeclared_reference_field_is_still_reported(tmp_path):
    changed = tmp_path / "cwe.xml"
    text = SAMPLE.read_text(encoding="utf-8")
    changed.write_text(
        text.replace(
            "</External_Reference>", "<Future_Field>x</Future_Field></External_Reference>", 1
        ),
        encoding="utf-8",
    )
    assert cwe.load_catalog(changed).unknown == (("External_Reference/Future_Field", 1),)


# --- objects in the tmodel object model ------------------------------------------------


def test_one_weakness_object_per_cwe_weakness(catalog):
    objects = cwe.to_objects(catalog)
    assert [w["id"] for w in objects["weaknesses"]] == [f"weakness:cwe-{n}" for n in SAMPLE_NUMBERS]
    xss = next(w for w in objects["weaknesses"] if w["catalog_ref"] == "CWE-79")
    assert xss == {
        "id": "weakness:cwe-79",
        "name": catalog.get("CWE-79").name,
        "description": catalog.get("CWE-79").description,
        "catalog_ref": "CWE-79",
    }


def test_capec_and_cve_links_become_proposed_assertions(catalog):
    objects = cwe.to_objects(catalog, [79])
    statements = objects["assertions"]
    exploited = [a for a in statements if a["predicate"] == "exploited_by"]
    assert [a["object"] for a in exploited] == [
        f"attack-pattern:capec-{n}" for n in (209, 588, 591, 592, 63, 85)
    ]
    assert [p["catalog_ref"] for p in objects["attack_patterns"]] == [
        f"CAPEC-{n}" for n in (63, 85, 209, 588, 591, 592)
    ]
    instances = [a for a in statements if a["predicate"] == "instance_of"]
    assert len(instances) == len(objects["vulnerabilities"]) == 20
    for statement in statements:
        assert statement["assertion_status"] == "proposed"
        assert statement["asserted_by"] == cwe.MITRE_PARTY
        assert "SHA-256 " + SAMPLE_SHA256 in statement["generated_by"]
    example = catalog.get("CWE-79").observed_examples[0]
    first = instances[0]
    assert first["subject"] == f"vulnerability:{example.reference.lower()}"
    assert first["object"] == "weakness:cwe-79"
    assert (first["description"], first["evidence"]) == (example.description, [example.link])


def test_every_reference_resolves_inside_the_objects(catalog):
    objects = cwe.to_objects(catalog)
    ids = {o["id"] for items in objects.values() for o in items}
    assert len(ids) == sum(len(items) for items in objects.values())  # ids are unique
    for statement in objects["assertions"]:
        assert {statement["subject"], statement["object"], statement["asserted_by"]} <= ids
    assert objects["parties"] == [
        {"id": "party:mitre-cwe", "name": "MITRE CWE Program", "party_kind": "organization"}
    ]


# --- the whole release, when MITRE's file is at hand --------------------------------------------


def test_the_whole_420_release_matches_the_extraction(cwe_full):
    full = cwe.load_catalog(*cwe_full("4.20"))
    assert (full.version, full.schema, full.unknown) == ("4.20", "7.3", ())
    counts = (len(full.weaknesses), len(full.categories), len(full.views), len(full.references))
    assert counts == (969, 422, 59, 1026)  # catalog-stats.yaml: counts
    assert Counter(w.status for w in full.weaknesses) == {
        "Incomplete": 486,
        "Draft": 432,
        "Stable": 26,
        "Deprecated": 25,
    }
    assert Counter(w.usage for w in full.weaknesses) == {
        "Allowed": 749,
        "Allowed-with-Review": 93,
        "Prohibited": 83,
        "Discouraged": 44,
    }
    history = {"Weakness": full.weaknesses, "Category": full.categories, "View": full.views}
    for kind, (modifications, submissions, names) in {
        "Weakness": (14707, 969, 774),
        "Category": (1677, 422, 134),
        "View": (191, 59, 17),
    }.items():
        found = Counter()
        for entry in history[kind]:
            for name, values in entry.fields["Content_History"][0].items():
                found[name] += len(values)
        assert (found["Modification"], found["Submission"], found["Previous_Entry_Name"]) == (
            modifications,
            submissions,
            names,
        )
    links = full.links()
    assert (links["attack_pattern_links"], links["observed_examples"]) == (1212, 3134)


def test_the_whole_421_release_matches_its_counts(cwe_full):
    # CWE 4.21, the release the app serves since #262 (#280). The library's cwe-4-21
    # summary counts its weaknesses, categories and views; a reading of the XML with
    # ElementTree alone gave every other number here.
    full = cwe.load_catalog(*cwe_full("4.21"))
    assert (full.version, full.schema, full.unknown) == ("4.21", "7.4", ())
    counts = (len(full.weaknesses), len(full.categories), len(full.views), len(full.references))
    assert counts == (984, 431, 62, 1081)
    assert Counter(w.status for w in full.weaknesses) == {
        "Incomplete": 498,
        "Draft": 432,
        "Stable": 26,
        "Deprecated": 28,
    }
    assert Counter(w.usage for w in full.weaknesses) == {
        "Allowed": 755,
        "Allowed-with-Review": 100,
        "Prohibited": 85,
        "Discouraged": 44,
    }
    history = {"Weakness": full.weaknesses, "Category": full.categories, "View": full.views}
    for kind, (modifications, submissions, names) in {
        "Weakness": (14708, 984, 774),
        "Category": (1677, 431, 134),
        "View": (191, 62, 17),
    }.items():
        found = Counter()
        for entry in history[kind]:
            for name, values in entry.fields["Content_History"][0].items():
                found[name] += len(values)
        assert (found["Modification"], found["Submission"], found["Previous_Entry_Name"]) == (
            modifications,
            submissions,
            names,
        )
    links = full.links()
    assert (links["attack_pattern_links"], links["observed_examples"]) == (1212, 3183)


# --- helpers -----------------------------------------------------------------------------------


def _one(fields, name):
    values = fields.get(name, ()) if isinstance(fields, Mapping) else ()
    return values[0] if values else None


def _all(fields, *path):
    found = [fields]
    for name in path:
        found = [
            value
            for holder in found
            if isinstance(holder, Mapping)
            for value in (_children(holder, name))
        ]
    return found


def _children(holder, name):
    if "#items" in holder:
        return [item[name] for item in holder["#items"] if name in item]
    return holder.get(name, ())


def _pairs(holder):
    """(name, value) for each child of a mapping, in file order."""
    if "#items" in holder:
        return [next(iter(item.items())) for item in holder["#items"]]
    return [(k, v) for k, values in holder.items() if not k.startswith(("@", "#")) for v in values]


def _text(value):
    return cwe.plain_text(value) if value is not None else None


def _optional(**values):
    return {k: v for k, v in values.items() if v is not None}


def _read(kind, f):
    """What an importer reads from an entry's fields, named as expected.yaml names it."""
    if kind == "External_Reference":
        return {
            "reference_id": f["@Reference_ID"],
            "authors": [_text(a) for a in f.get("Author", ())],
            **{
                key: _text(_one(f, name))
                for key, name in (
                    ("title", "Title"),
                    ("edition", "Edition"),
                    ("publication", "Publication"),
                    ("publication_year", "Publication_Year"),
                    ("publication_month", "Publication_Month"),
                    ("publication_day", "Publication_Day"),
                    ("publisher", "Publisher"),
                    ("url", "URL"),
                    ("url_date", "URL_Date"),
                )
            },
            "child_elements": [name for name, _ in _pairs(f)],
        }
    notes = _one(f, "Mapping_Notes")
    found = {
        "name": f["@Name"],
        "status": f["@Status"],
        "abstraction": f.get("@Abstraction"),
        "structure": f.get("@Structure"),
        "type": f.get("@Type"),
        "diagram": f.get("@Diagram"),
        "child_elements": [name for name, _ in _pairs(f)],
        "description": _text(_one(f, "Description")),
        "summary": _text(_one(f, "Summary")),
        "objective": _text(_one(f, "Objective")),
        "filter": _one(f, "Filter"),
        "related_weaknesses": [
            _optional(
                nature=r["@Nature"],
                cwe_id=int(r["@CWE_ID"]),
                view_id=int(r["@View_ID"]),
                ordinal=r.get("@Ordinal"),
                chain_id=int(r["@Chain_ID"]) if "@Chain_ID" in r else None,
            )
            for r in _all(f, "Related_Weaknesses", "Related_Weakness")
        ],
        "primary_parents": {
            r["@View_ID"]: int(r["@CWE_ID"])
            for r in _all(f, "Related_Weaknesses", "Related_Weakness")
            if r["@Nature"] == "ChildOf" and r.get("@Ordinal") == "Primary"
        },
        "weakness_ordinalities": [
            _text(_one(o, "Ordinality"))
            for o in _all(f, "Weakness_Ordinalities", "Weakness_Ordinality")
        ],
        "taxonomy_mappings": [
            _optional(
                taxonomy_name=t["@Taxonomy_Name"],
                entry_id=_one(t, "Entry_ID"),
                entry_name=_one(t, "Entry_Name"),
                mapping_fit=_one(t, "Mapping_Fit"),
            )
            for t in _all(f, "Taxonomy_Mappings", "Taxonomy_Mapping")
        ],
        "related_attack_patterns": [
            int(p["@CAPEC_ID"])
            for p in _all(f, "Related_Attack_Patterns", "Related_Attack_Pattern")
        ],
        "references_cited": list(  # distinct ids; a reference cited twice is kept twice
            dict.fromkeys(r["@External_Reference_ID"] for r in _all(f, "References", "Reference"))
        ),
        "counts": {
            name: n
            for name, n in {
                item: len(_all(f, container, item))
                for container, item in (
                    ("Common_Consequences", "Consequence"),
                    ("Detection_Methods", "Detection_Method"),
                    ("Potential_Mitigations", "Mitigation"),
                    ("Demonstrative_Examples", "Demonstrative_Example"),
                    ("Observed_Examples", "Observed_Example"),
                    ("Modes_Of_Introduction", "Introduction"),
                    ("Alternate_Terms", "Alternate_Term"),
                    ("Notes", "Note"),
                )
            }.items()
            if n
        },
        "note_types": [n["@Type"] for n in _all(f, "Notes", "Note")],
        "members": [
            {"relation": name, "cwe_id": int(m["@CWE_ID"]), "view_id": int(m["@View_ID"])}
            for holder in (*f.get("Relationships", ()), *f.get("Members", ()))
            for name, m in _pairs(holder)
        ],
        "audience": [
            _optional(type=_text(_one(s, "Type")), description=_text(_one(s, "Description")))
            for s in _all(f, "Audience", "Stakeholder")
        ],
        "mapping_notes": {
            "usage": _one(notes, "Usage"),
            "reasons": [r["@Type"] for r in _all(notes, "Reasons", "Reason")],
            "rationale": _text(_one(notes, "Rationale")),
            "comments": _text(_one(notes, "Comments")),
            "suggestions": [
                {"cwe_id": int(s["@CWE_ID"]), "comment": s["@Comment"]}
                for s in _all(notes, "Suggestions", "Suggestion")
            ],
        },
        "content_history": _history(_one(f, "Content_History")),
    }
    return found


def _history(h):
    submission = _one(h, "Submission")
    modifications = _all(h, "Modification")
    last = modifications[-1] if modifications else None
    return {
        "submission": _optional(
            name=_one(submission, "Submission_Name"),
            organization=_one(submission, "Submission_Organization"),
            date=_one(submission, "Submission_Date"),
            version=_one(submission, "Submission_Version"),
            release_date=_one(submission, "Submission_ReleaseDate"),
        ),
        "modifications": len(modifications),
        "modification_dates_ascending": [_one(m, "Modification_Date") for m in modifications]
        == sorted(_one(m, "Modification_Date") for m in modifications),
        "modifications_critical": [
            _optional(
                date=_one(m, "Modification_Date"),
                version=_one(m, "Modification_Version"),
                comment=_text(_one(m, "Modification_Comment")),
            )
            for m in modifications
            if _one(m, "Modification_Importance") == "Critical"
        ],
        "last_modification": _optional(
            date=_one(last, "Modification_Date"),
            version=_one(last, "Modification_Version"),
            release_date=_one(last, "Modification_ReleaseDate"),
        ),
        "contributions": [
            _optional(
                type=c["@Type"],
                date=_one(c, "Contribution_Date"),
                version=_one(c, "Contribution_Version"),
            )
            for c in _all(h, "Contribution")
        ],
        "previous_entry_names": [
            {"name": p["#text"], "date": p["@Date"]} for p in _all(h, "Previous_Entry_Name")
        ],
    }


def _like(found, expected):
    """`found` cut down to the keys `expected` has, so optional keys compare cleanly."""
    if isinstance(expected, dict) and isinstance(found, dict):
        return {key: _like(found.get(key), value) for key, value in expected.items()}
    if isinstance(expected, list) and isinstance(found, list) and len(found) == len(expected):
        return [_like(f, e) for f, e in zip(found, expected, strict=True)]
    return found


def _key(fields):
    return fields.get("@ID") or fields.get("@Reference_ID")


def _tally(value):
    """(elements, attributes, words) in a kept value, counting the entry itself."""
    elements, attributes, words = 1, 0, 0
    if isinstance(value, str):
        return 1, 0, len(cwe.plain_text(value).split())
    for key, item in value.items():
        if key.startswith("@"):
            attributes += 1
        elif key in ("#text", "#xhtml"):
            words += len(cwe.plain_text({key: item}).split())
        elif key == "#items":
            for one in item:
                e, a, w = _tally(next(iter(one.values())))
                elements, attributes, words = elements + e, attributes + a, words + w
        else:
            for one in item:
                e, a, w = _tally(one)
                elements, attributes, words = elements + e, attributes + a, words + w
    return elements, attributes, words


def _source_tally(element):
    """The same count read straight from the XML: XHTML inside an element counts as its words."""
    holds_markup = any(not c.tag.startswith(f"{{{cwe.CWE_NS}}}") for c in element)
    text = " ".join(element.itertext()) if holds_markup or not len(element) else ""
    elements, attributes, words = 1, len(element.attrib), len(text.split())
    if not holds_markup:
        for child in element:
            e, a, w = _source_tally(child)
            elements, attributes, words = elements + e, attributes + a, words + w
    return elements, attributes, words
