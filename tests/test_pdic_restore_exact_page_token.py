from picture_capture.io.formats import write_pdic
from picture_capture.models import Entry
from picture_capture.proofreading.page_word_mapping import _parse_words_of_pages_text
from picture_capture.proofreading.pdic_restore import (
    build_page_lookup,
    parse_merged_pdic_text,
    resolve_page_token,
)


def test_written_dotted_stem_restores_to_exact_source(tmp_path):
    target = tmp_path / "scan.v1.pdic"
    write_pdic(target, [Entry(word="詞", x=21, y=46)], 100, ("scan.v1", "scan", "@"))
    text = target.read_text(encoding="utf-8")
    pages = ["scan", "scan.v1"]
    result, stats = parse_merged_pdic_text(text, pages)
    assert stats == {"records": 1, "matched": 1, "unmatched": 0}
    assert result["scan"] == []
    assert [(entry.word, entry.x, entry.y) for entry in result["scan.v1"]] == [("詞", 21, 46)]
    assert _parse_words_of_pages_text(text, pages) == {"scan": [], "scan.v1": ["詞"]}


def test_restore_does_not_strip_arbitrary_suffix_into_existing_page():
    text = "ignored#1#2#0#0#scan.v2#@#@\nkept#3#4#0#0#scan.v1.PNG#@#@\n"
    result, stats = parse_merged_pdic_text(text, ["scan", "scan.v1"])
    assert stats == {"records": 2, "matched": 1, "unmatched": 1}
    assert result["scan"] == []
    assert [entry.word for entry in result["scan.v1"]] == ["kept"]


def test_exact_stem_precedes_image_extension_and_legacy_numeric_alias():
    pages = ["scan", "scan.png", "book0002"]
    lookup = build_page_lookup(pages)
    assert resolve_page_token("scan.png", pages, lookup) == "scan.png"
    assert resolve_page_token("scan.png.JPG", pages, lookup) == "scan.png"
    assert resolve_page_token("2", pages, lookup) == "book0002"
    assert resolve_page_token("book0002.pdic", pages, lookup) == "book0002"


def test_literal_case_and_spaces_win_before_legacy_normalization():
    pages = ["scan.v1", "SCAN.V1", "scan", "scan ", "straße", "strasse"]
    lookup = build_page_lookup(pages)
    assert resolve_page_token("scan.v1", pages, lookup) == "scan.v1"
    assert resolve_page_token("SCAN.V1", pages, lookup) == "SCAN.V1"
    assert resolve_page_token("Scan.v1", pages, lookup) is None
    assert resolve_page_token("scan.v1.PNG", pages, lookup) == "scan.v1"
    assert resolve_page_token("Scan.v1.PNG", pages, lookup) is None
    assert resolve_page_token("scan ", pages, lookup) == "scan "
    assert resolve_page_token("  SCAN  ", pages, lookup) == "scan"
    assert resolve_page_token("straße", pages, lookup) == "straße"
    assert resolve_page_token("STRASSE", pages, lookup) is None


def test_merged_restore_keeps_case_distinct_dotted_pages_isolated():
    data = "小#1#2#0#0#scan.v1#@#@\n大#3#4#0#0#SCAN.V1#@#@\n"
    mapping, stats = parse_merged_pdic_text(data, ["scan.v1", "SCAN.V1"])
    assert stats == {"records": 2, "matched": 2, "unmatched": 0}
    assert {key: [entry.word for entry in entries] for key, entries in mapping.items()} == {
        "scan.v1": ["小"], "SCAN.V1": ["大"],
    }


def test_nondecimal_digit_stem_is_a_literal_not_a_numeric_alias():
    pages = ["²", "0002"]
    lookup = build_page_lookup(pages)
    assert resolve_page_token("²", pages, lookup) == "²"
    assert resolve_page_token("².png", pages, lookup) == "²"
    assert resolve_page_token("2", pages, lookup) == "0002"
    assert resolve_page_token("³", pages, lookup) is None
