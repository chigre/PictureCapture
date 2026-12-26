"""Merged PDIC resolution reuses only the last exact token."""
import pytest

from picture_capture.proofreading import pdic_restore as owner


def row(page, x=1, word="word"):
    return f"{word}#{x}#2#0#0#{page}#@#@"


def test_grouped_tokens_reuse_resolution_including_misses(monkeypatch):
    real = owner.resolve_page_token
    calls = []
    def observed(token, stems, lookup):
        calls.append(token)
        return real(token, stems, lookup)

    monkeypatch.setattr(owner, "resolve_page_token", observed)
    tokens = ["0001"] * 20 + ["missing"] * 10 + ["0001"] * 10 + ["2"] * 20
    text = "\n".join(row(token, word=str(index)) for index, token in enumerate(tokens))
    pages, stats = owner.parse_merged_pdic_text(text, ["0001", "0002"])
    assert calls == ["0001", "missing", "0001", "2"]
    assert stats == {"records": 60, "matched": 50, "unmatched": 10}
    assert [e.word for e in pages["0001"]] == [str(i) for i in (*range(20), *range(30, 40))]
    assert [e.word for e in pages["0002"]] == [str(i) for i in range(40, 60)]


@pytest.mark.parametrize("bad, message", [
    ("short#1", "第 3 行字段不足"),
    (row("0001", x="invalid"), "第 3 行坐标无效"),
    (row("missing", x="invalid"), "第 3 行坐标无效"),
])
def test_repeated_token_does_not_skip_late_row_validation(bad, message):
    text = "\n".join([row("0001"), row("missing"), bad])
    with pytest.raises(ValueError, match=message):
        owner.parse_merged_pdic_text(text, ["0001", "0002"])


def test_ambiguous_suffix_and_exact_page_token_remain_distinct():
    text = "\n".join(row(token) for token in ["3", "3", "leaf003", "leaf003", "3", "other003"])
    mapping, stats = owner.parse_merged_pdic_text(text, ["leaf003", "other003"])
    assert stats == {"records": 6, "matched": 3, "unmatched": 3}
    assert len(mapping["leaf003"]) == 2
    assert len(mapping["other003"]) == 1


def test_empty_or_unmatched_input_still_fails():
    with pytest.raises(ValueError, match="文件为空"):
        owner.parse_merged_pdic_text("\n \n", ["0001"])
    with pytest.raises(ValueError, match="没有任何记录"):
        owner.parse_merged_pdic_text("\n".join([row("missing")] * 3), ["0001"])
