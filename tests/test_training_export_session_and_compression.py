"""Training export fast ZIP members, safe cancellation and per-page timings."""
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

import pytest
from PIL import Image

from picture_capture.training.zip_publish import make_training_zip, TrainingExportCancelled
from picture_capture.training.export_session import training_page_session, training_stage_completed


def test_scan_members_are_stored_without_changing_bytes_or_text_compression(tmp_path):
    stage = tmp_path / "stage"
    images = stage / "images"
    images.mkdir(parents=True)
    with Image.new("RGB", (120, 160), "white") as image:
        image.save(images / "中文.PNG")
        image.save(images / "page.jpg")
        image.save(images / "page.tiff")
    (stage / "diagnostic.json").write_text('{"rows": []}', encoding="utf-8")
    expected = {p.relative_to(stage).as_posix(): p.read_bytes()
                for p in stage.rglob("*") if p.is_file()}
    target = make_training_zip(stage, tmp_path / "training.zip")
    with ZipFile(target) as archive:
        assert archive.testzip() is None
        assert {n: archive.read(n) for n in archive.namelist()} == expected
        assert archive.getinfo("images/中文.PNG").compress_type == ZIP_STORED
        assert archive.getinfo("images/page.jpg").compress_type == ZIP_STORED
        assert archive.getinfo("images/page.tiff").compress_type == ZIP_DEFLATED
        assert archive.getinfo("diagnostic.json").compress_type == ZIP_DEFLATED


def test_training_cancel_checks_stage_boundary_and_resets_scope(tmp_path):
    stopped = False
    with pytest.raises(TrainingExportCancelled):
        with training_page_session(tmp_path / "page.png", 1, should_stop=lambda: stopped) as stages:
            training_stage_completed("geometry")
            stopped = True
            training_stage_completed("baseline")
            pytest.fail("next expensive stage must not run")
    assert set(stages) == {"geometry", "baseline"}
    assert all(v >= 0 for v in stages.values())
    training_stage_completed("outside_session")  # no leaked cancellation
    with training_page_session(tmp_path / "page2.png", 2) as next_stages:
        training_stage_completed("unified")
    assert set(next_stages) == {"unified"}


def test_training_profile_reports_nonoverlapping_stage_names(tmp_path, monkeypatch):
    from picture_capture.quality import draw_performance_profile as profile
    seen = []
    monkeypatch.setattr(profile, "record_page", lambda *a, **kw: seen.append((a, kw)))
    page = tmp_path / "page.png"
    with training_page_session(page, 3) as stages:
        training_stage_completed("first")
        training_stage_completed("second")
    assert seen == [((page, 3, stages), {"mode": "training", "stage_group": "training_page"})]
