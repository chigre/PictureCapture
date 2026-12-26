"""Actual sidecar read/write speed must preserve manual classifications."""
from __future__ import annotations

import json
import random

from picture_capture.models import Entry
from picture_capture.proofreading import classification as cls


def _sidecar(pdic, rows):
    path = cls.classification_sidecar_path(pdic)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"format": cls.SIDECAR_FORMAT, "entries": rows}), encoding="utf-8")
    return path


def test_dense_shuffled_classification_read_and_write_visit_only_nearby_rows(tmp_path, monkeypatch):
    pdic = tmp_path / "page.pdic"
    n = 360
    rows = [{
        "x": 80, "y": 30 * i, "word": f"字{i}", "entry_source": "manual",
        "entry_scale": "oversized" if i % 2 else "regular",
        "detected_head_height": 40 + i, "manual_override": True,
    } for i in range(n)]
    random.Random(88).shuffle(rows)
    _sidecar(pdic, rows)
    expected = {row["y"]: row for row in rows}
    probes = 0
    original = cls._distance

    def measure(entry, row):
        nonlocal probes
        probes += 1
        return original(entry, row)

    monkeypatch.setattr(cls, "_distance", measure)
    entries = [Entry(f"字{i}", 80, 30 * i) for i in range(n)]
    cls.apply_classification_sidecar(entries, pdic)
    for entry in entries:
        meta = cls.get_entry_classification(entry)
        assert meta.manual_override
        assert meta.entry_scale == expected[entry.y]["entry_scale"]
        assert meta.detected_head_height == expected[entry.y]["detected_head_height"]
    assert probes <= 3 * n

    # Real save of moved, fresh OCR rows must carry the exact prior manual
    # decisions, not just discard the sidecar's original row identity.
    probes = 0
    moved = [Entry(f"字{i}", 80, 30 * i + 6) for i in range(n)]
    assert cls.write_classification_sidecar(moved, pdic)
    assert probes <= 3 * n
    again = [Entry(e.word, e.x, e.y) for e in moved]
    cls.apply_classification_sidecar(again, pdic)
    for entry in again:
        meta = cls.get_entry_classification(entry)
        assert meta.manual_override
        assert meta.entry_scale == expected[entry.y - 6]["entry_scale"]
        assert meta.detected_head_height == expected[entry.y - 6]["detected_head_height"]


def test_classification_index_matches_existing_greedy_contract_with_invalid_and_duplicate_rows(tmp_path):
    rng = random.Random(17)
    pdic = tmp_path / "page.pdic"
    for _ in range(5):
        rows = [{
            "x": rng.randrange(-50, 120), "y": rng.randrange(-50, 250),
            "entry_scale": "oversized" if i % 2 else "regular",
            "detected_head_height": i + 1, "manual_override": bool(i % 3),
        } for i in range(240)]
        rows.extend([
            {**rows[5], "detected_head_height": 241},
            {"x": None, "y": 1, "detected_head_height": 242},
            {"x": float("inf"), "y": 1, "detected_head_height": 243},
            {"detected_head_height": 244},  # legacy zero coordinates
        ])
        _sidecar(pdic, rows)
        entries = [Entry("啁𠯩", rng.randrange(-60, 130), rng.randrange(-60, 260))
                   for _ in range(180)]
        used = set()
        expected = [cls._match_row(entry, rows, used) for entry in entries]
        cls.apply_classification_sidecar(entries, pdic)
        for entry, row in zip(entries, expected):
            if row is not None:
                assert cls.get_entry_classification(entry) == cls._meta_from_row(row)
            else:
                assert not cls.get_entry_classification(entry).manual_override
