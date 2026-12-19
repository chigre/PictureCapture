"""A failed main save cannot roll back a newer structural editor owner."""
from types import SimpleNamespace

import pytest

from picture_capture.io.formats import pdic_path, write_pdic
from picture_capture.models import Entry
from picture_capture.proofreading.save_safety import protect_app_pdic_commit


@pytest.mark.parametrize("change", [
    "append", "remove", "replace_list", "move_marker", "new_project",
    "new_image", "new_index", "order_only",
])
def test_rollback_requires_same_entry_structure_and_page_owner(tmp_path, change):
    page = tmp_path / "synthetic.png"
    page.write_bytes(b"synthetic")
    first, second = Entry("甲", 10, 20), Entry("乙", 10, 40)
    write_pdic(pdic_path(page), [first, second], 100, ("synthetic", "@", "@"))
    source = pdic_path(page).read_bytes()
    app = SimpleNamespace(current_page=page, current_index=0, project=object(),
                          image=object(), entries=[first, second], entry_editor_bindings=[])
    with pytest.raises(OSError, match="original writer failure"):
        with protect_app_pdic_commit(app):
            first.word = "待保存𠯩"
            app.entries.reverse()
            if change == "append":
                app.entries.append(Entry("新增𠯩", 10, 60))
            elif change == "remove":
                app.entries.remove(second)
            elif change == "replace_list":
                app.entries = list(app.entries)
            elif change == "move_marker":
                first.y = 99
            elif change == "new_project":
                app.project = object()
            elif change == "new_image":
                app.image = object()
            elif change == "new_index":
                app.current_index = 1
            current_list = app.entries
            current_rows = tuple(app.entries)
            raise OSError("original writer failure")
    assert pdic_path(page).read_bytes() == source
    if change == "order_only":
        assert app.entries[0] is first and app.entries[1] is second
        assert first.word == "甲"
        assert not getattr(app, "_deferred_save_uncertain", False)
    else:
        assert app.entries is current_list
        assert len(app.entries) == len(current_rows)
        assert all(a is b for a, b in zip(app.entries, current_rows))
        assert first.word == "待保存𠯩"
        assert app._deferred_save_uncertain is True
        if change == "move_marker":
            assert first.y == 99
