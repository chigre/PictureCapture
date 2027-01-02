"""Round 19: manual review selection priority and sidecar compatibility."""
from __future__ import annotations

import json

from picture_capture import paddle_headwords_core as core
from picture_capture.ocr import review_manual_selection


def test_variant_exclusivity_prefers_last_manual_then_refined():
    candidates = [
        {"candidate_id": "r", "position_group_id": "g", "selected": True, "position_variant": "refined"},
        {"candidate_id": "a", "position_group_id": "g", "selected": True, "position_variant": "original"},
        {"candidate_id": "orphan", "selected": True},
    ]
    assert core._enforce_position_variant_exclusivity(candidates) == 1
    assert candidates[0]["selected"] is True
    assert candidates[1]["selected"] is False
    assert candidates[2]["selected"] is True

    candidates[0]["selected"] = True
    candidates[1]["selected"] = True
    candidates[1]["manual_override"] = True
    assert core._enforce_position_variant_exclusivity(candidates) == 1
    assert not candidates[0]["selected"] and candidates[1]["selected"]
    assert core._enforce_position_variant_exclusivity.__module__ == "picture_capture.paddle_headwords_core"


def test_manual_sidecar_read_and_apply_preserves_original_format(tmp_path):
    cache = tmp_path / "page.json"
    manual = core._manual_selection_path(cache)
    manual.write_text(json.dumps({
        "overrides": {
            "p1": {"selected": False, "word": "修正", "engine": "lens"},
            "invalid": "ignored",
        },
    }), encoding="utf-8")
    overrides = core._load_manual_selection_overrides(cache)
    assert overrides == {"p1": {"selected": False, "word": "修正", "engine": "lens"}}
    rows = [{"candidate_id": "p1", "selected": True, "issue_types": ["old"]},
            {"candidate_id": "p2", "selected": True}]
    core._apply_manual_selection_overrides(rows, overrides)
    assert rows[0]["selected"] is False
    assert rows[0]["word"] == "修正"
    assert rows[0]["final_engine"] == "lens"
    assert rows[0]["decision_reason"] == "manual_override"
    assert rows[0]["issue_types"] == ["old", "MANUAL_OVERRIDE"]
    assert rows[1] == {"candidate_id": "p2", "selected": True}
    core._apply_manual_selection_overrides(rows, overrides)
    assert rows[0]["issue_types"] == ["old", "MANUAL_OVERRIDE"]
    assert core._load_manual_selection_overrides(None) == {}


def test_selection_core_hooks_are_live_and_invalid_json_is_soft(tmp_path, monkeypatch):
    cache = tmp_path / "page.json"
    manual = core._manual_selection_path(cache)
    manual.write_text("{broken", encoding="utf-8")
    assert core._load_manual_selection_overrides(cache) == {}
    manual.write_text('{"overrides":{"ok":{"selected":true}}}', encoding="utf-8")
    called = []
    old = core._manual_selection_path
    def path_spy(cache_path):
        called.append(cache_path)
        return old(cache_path)
    monkeypatch.setattr(core, "_manual_selection_path", path_spy)
    assert core._load_manual_selection_overrides(cache) == {"ok": {"selected": True}}
    assert called == [cache]
    assert core._apply_manual_selection_overrides.__module__ == "picture_capture.paddle_headwords_core"
    assert review_manual_selection.enforce_position_variant_exclusivity([]) == 0

def _manual_row(cid="c1-y20", *, x=10, y=20, lemma="alpha", variant="refined"):
    return {"candidate_id": cid, "column": 0, "source_x": x, "source_y": y,
            "position_variant": variant, "selected": True, "word": lemma,
            "paddle": {"source_x": x, "source_y": y, "lemma": lemma}}


def _manual_scene(tmp_path, old, overrides):
    cache = tmp_path / "page.json"
    manual = core._manual_selection_path(cache)
    cache.write_text(json.dumps({"review_candidates": old}), encoding="utf-8")
    manual.write_text(json.dumps({"version": 1, "page": "page",
                                  "overrides": overrides}), encoding="utf-8")
    return cache, manual


def test_manual_replay_accepts_unique_physical_owner_and_corrected_word(tmp_path):
    old = _manual_row()
    old["word"] = "human correction"
    current = [_manual_row()]
    overrides = {"c1-y20": {"selected": False, "word": "human correction", "engine": "paddle"}}
    cache, manual = _manual_scene(tmp_path, [old], overrides)
    before = (cache.read_bytes(), manual.read_bytes())
    source = review_manual_selection.preflight_manual_replay(cache, current, overrides)
    source.verify()
    core._apply_manual_selection_overrides(current, overrides)
    assert current[0]["word"] == "human correction"
    assert current[0]["selected"] is False
    assert current[0]["manual_override"] is True
    assert (cache.read_bytes(), manual.read_bytes()) == before


def test_manual_replay_refuses_ambiguous_or_changed_owner_without_mutation(tmp_path):
    import pytest
    from copy import deepcopy
    overrides = {"c1-y20": {"selected": False}}
    old = _manual_row()
    cache, manual = _manual_scene(tmp_path, [old], overrides)
    for rows in ([], [_manual_row("c1-y30", y=30)],
                 [_manual_row(), _manual_row(lemma="beta")],
                 [_manual_row(y=21)], [_manual_row(lemma="beta")],
                 [_manual_row(variant="original")]):
        snapshot = deepcopy(rows)
        before = (cache.read_bytes(), manual.read_bytes())
        with pytest.raises(RuntimeError, match="人工校对保护"):
            review_manual_selection.preflight_manual_replay(cache, rows, overrides)
        assert rows == snapshot
        assert (cache.read_bytes(), manual.read_bytes()) == before

    cache.write_text(json.dumps({"review_candidates": [old, old]}), encoding="utf-8")
    with pytest.raises(RuntimeError, match="归属不唯一"):
        review_manual_selection.preflight_manual_replay(cache, [_manual_row()], overrides)
    cache.unlink()
    with pytest.raises(RuntimeError, match="缺少旧OCR"):
        review_manual_selection.preflight_manual_replay(cache, [_manual_row()], overrides)


def test_duplicate_manual_id_is_rejected_before_any_in_memory_mutation():
    import pytest
    from copy import deepcopy
    rows = [_manual_row("unique"), _manual_row(), _manual_row(lemma="beta")]
    original = deepcopy(rows)
    with pytest.raises(RuntimeError, match="归属不唯一"):
        core._apply_manual_selection_overrides(
            rows, {"unique": {"selected": False}, "c1-y20": {"selected": False}})
    assert rows == original


def test_manual_replay_strict_sidecar_and_source_recheck(tmp_path):
    import pytest
    overrides = {"c1-y20": {"selected": False}}
    cache, manual = _manual_scene(tmp_path, [_manual_row()], overrides)
    for bad in (b"broken", b'{"overrides":{},"overrides":{}}',
                b'{"version":1,"page":"foreign","overrides":{}}',
                b'{"overrides":{"x":{"selected":"false"}}}'):
        manual.write_bytes(bad)
        with pytest.raises(RuntimeError, match="格式或页归属"):
            review_manual_selection.preflight_manual_replay(cache, [_manual_row()], {})
        assert manual.read_bytes() == bad
    cache, manual = _manual_scene(tmp_path, [_manual_row()], overrides)
    source = review_manual_selection.preflight_manual_replay(cache, [_manual_row()], overrides)
    manual.write_bytes(b'{"overrides":{}}')
    with pytest.raises(RuntimeError, match="来源在识别期间"):
        source.verify()
    cache, manual = _manual_scene(tmp_path, [_manual_row()], overrides)
    source = review_manual_selection.preflight_manual_replay(cache, [_manual_row()], overrides)
    cache.write_bytes(b'{}')
    with pytest.raises(RuntimeError, match="旧OCR候选来源"):
        source.verify()
    manual.unlink()
    source = review_manual_selection.preflight_manual_replay(cache, [], {})
    source.verify()
    manual.write_bytes(b'{"overrides":{}}')
    with pytest.raises(RuntimeError, match="来源在识别期间"):
        source.verify()

def test_manual_id_only_change_reuses_historical_id_without_sidecar_rewrite(tmp_path):
    old = _manual_row()
    overrides = {"c1-y20": {"selected": False, "word": "corrected"}}
    cache, manual = _manual_scene(tmp_path, [old], overrides)
    current = [_manual_row("c1-y30")]
    original = manual.read_bytes()
    source = review_manual_selection.preflight_manual_replay(cache, current, overrides)
    assert current[0]["candidate_id"] == "c1-y30"
    source.apply_identity_bindings()
    core._apply_manual_selection_overrides(current, overrides)
    review_manual_selection.verify_manual_outcomes(current, overrides)
    assert current[0]["candidate_id"] == "c1-y20"
    assert current[0]["word"] == "corrected"
    assert current[0]["source_y"] == 20
    assert not current[0]["selected"]
    assert manual.read_bytes() == original


def test_manual_replay_rebinds_complete_position_group(tmp_path):
    old = [_manual_row(), _manual_row("c1-y20-rawy", y=18, variant="original")]
    new = [_manual_row("c1-y30"), _manual_row("c1-y30-rawy", y=18, variant="original")]
    for row in old:
        row["position_group_id"] = "c1-y20"
    for row in new:
        row["position_group_id"] = "c1-y30"
    overrides = {"c1-y20": {"selected": False}, "c1-y20-rawy": {"selected": True}}
    cache, manual = _manual_scene(tmp_path, old, overrides)
    source = review_manual_selection.preflight_manual_replay(cache, new, overrides)
    source.apply_identity_bindings()
    core._apply_manual_selection_overrides(new, overrides)
    core._enforce_position_variant_exclusivity(new)
    review_manual_selection.verify_manual_outcomes(new, overrides)
    assert [row["candidate_id"] for row in new] == ["c1-y20", "c1-y20-rawy"]
    assert {row["position_group_id"] for row in new} == {"c1-y20"}
    assert [row["selected"] for row in new] == [False, True]


def test_manual_id_rebinding_refuses_ambiguous_or_displaced_history(tmp_path):
    import pytest
    from copy import deepcopy
    overrides = {"c1-y20": {"selected": False}}
    old = _manual_row()
    cache, manual = _manual_scene(tmp_path, [old], overrides)
    for rows in (
        [_manual_row("c1-y30"), _manual_row("c1-y40")],
        [_manual_row("c1-y30"), _manual_row(y=80, lemma="other")],
        [_manual_row("c1-y30", y=21)],
    ):
        snapshot = deepcopy(rows)
        with pytest.raises(RuntimeError, match="人工校对保护"):
            review_manual_selection.preflight_manual_replay(cache, rows, overrides)
        assert rows == snapshot
    cache, manual = _manual_scene(tmp_path, [old, _manual_row("c1-y30", y=90)], overrides)
    with pytest.raises(RuntimeError, match="冲突"):
        review_manual_selection.preflight_manual_replay(cache, [_manual_row("c1-y30")], overrides)


def test_manual_rebinding_rejects_partial_group_and_late_selection_conflict(tmp_path):
    import pytest
    old = [_manual_row(), _manual_row("c1-y20-rawy", y=18, variant="original")]
    for row in old:
        row["position_group_id"] = "c1-y20"
    overrides = {"c1-y20": {"selected": True}}
    cache, manual = _manual_scene(tmp_path, old, overrides)
    new = [_manual_row("c1-y30")]
    new[0]["position_group_id"] = "c1-y30"
    with pytest.raises(RuntimeError, match="人工校对保护"):
        review_manual_selection.preflight_manual_replay(cache, new, overrides)
    assert new[0]["candidate_id"] == "c1-y30"
    current = [_manual_row()]
    current[0]["selected"] = False
    with pytest.raises(RuntimeError, match="最终去重冲突"):
        review_manual_selection.verify_manual_outcomes(current, overrides)
