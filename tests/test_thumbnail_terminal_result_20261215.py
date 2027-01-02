"""Worker interruption must still free a bounded thumbnail slot."""
import threading
import time

import pytest
from PIL import Image

from picture_capture.thumbnail import tasks


def _wait(pool):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        results = pool.collect()
        if results:
            return results
        time.sleep(0.005)
    pytest.fail("worker finished without a terminal thumbnail result")


@pytest.mark.parametrize("error", [KeyboardInterrupt, SystemExit, OSError])
def test_worker_terminal_result_releases_slot(tmp_path, monkeypatch, error):
    release = threading.Event()
    entered = threading.Event()

    def decoder(root, path, names):
        if path.name == "broken.png":
            entered.set()
            assert release.wait(5)
            raise error()
        return Image.new("RGB", (4, 4), "red")

    monkeypatch.setattr(tasks, "get_page_thumbnail", decoder)
    pool = tasks.ThumbnailTasks(workers=1)
    try:
        assert pool.submit(0, ("old",), tmp_path, tmp_path / "broken.png", {}) == 1
        assert entered.wait(5)
        release.set()
        results = _wait(pool)
        assert len(results) == 1
        assert results[0].ticket == 1 and results[0].identity == ("old",)
        assert results[0].image is None and results[0].error == error.__name__
        assert pool.active == 0
        assert pool.submit(1, ("new",), tmp_path, tmp_path / "good.png", {}) == 2
        results = _wait(pool)
        assert len(results) == 1 and results[0].error is None
        with results[0].image as image:
            assert image.getpixel((0, 0)) == (255, 0, 0)
        assert pool.active == 0
    finally:
        release.set()
        pool.shutdown()
