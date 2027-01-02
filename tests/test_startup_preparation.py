"""Native section payload and privately prepared membership transfer contracts."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from picture_capture.persistence import page_sections
from picture_capture.ui import page_load_payload as owner


@pytest.mark.parametrize("rows", [[], [(1, 5), (8, 13)]])
def test_native_sections_are_staged_once_and_adopted_without_io(monkeypatch, rows):
    calls = []
    page, stamp, size = Path("page.png"), object(), (100, 200)
    def observe(path, expected, *, source_size, reader):
        calls.append((path, expected, source_size, reader))
        return rows
    monkeypatch.setattr(owner, "read_observed_sections", observe)
    prepared = owner.prepare_observed_sections(page, stamp, source_size=size)
    payload = owner.PageLoadPayload(sections=prepared)
    assert owner.adopt_observed_sections(payload, page, stamp, source_size=size,
                                        reader=page_sections.read_page_sections) == rows
    assert calls == [(page, stamp, size, page_sections.read_page_sections)]
    adopted = owner.adopt_observed_sections(payload, page, stamp, source_size=size,
                                           reader=page_sections.read_page_sections)
    assert adopted is not rows


@pytest.mark.parametrize("kind", ["custom", "unstamped", "legacy", "missing"])
def test_untrusted_or_injected_section_payload_uses_existing_reader(monkeypatch, kind):
    native = page_sections.read_page_sections
    reader = (lambda _: []) if kind == "custom" else native
    stamp = None if kind == "unstamped" else object()
    payload = {"sections": ["stale"]} if kind == "legacy" else owner.PageLoadPayload(sections=["stale"])
    if kind == "missing":
        payload.pop("sections")
    calls = []
    def observe(page, expected, *, source_size, reader):
        calls.append((expected, reader))
        return ["current"]
    monkeypatch.setattr(owner, "read_observed_sections", observe)
    if kind in ("custom", "unstamped"):
        assert owner.prepare_observed_sections(Path("p.png"), stamp, source_size=(1, 1), reader=reader) is None
        assert not calls
    assert owner.adopt_observed_sections(payload, Path("p.png"), stamp, source_size=(1, 1), reader=reader) == ["current"]
    assert calls == [(stamp, reader)]


def test_project_word_membership_transfers_only_the_matching_prepared_source():
    project = SimpleNamespace(words=["字", "字", "word"])
    prepared = set(project.words)
    payload = owner.PageLoadPayload(project_words_source=project.words, project_words=prepared)
    assert owner.adopt_project_words(project, payload) is prepared
    project.words = ["new"]
    assert owner.adopt_project_words(project, payload) == {"new"}
    assert owner.adopt_project_words(project, None) == {"new"}
    assert owner.adopt_project_words(project, dict(payload)) == {"new"}
