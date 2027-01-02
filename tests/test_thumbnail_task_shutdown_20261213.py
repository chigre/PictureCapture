from pathlib import Path
from threading import Event
from PIL import Image
import pytest
from picture_capture.thumbnail import tasks as jobs


def _assert_closed(image):
    with pytest.raises(ValueError):
        image.getpixel((0, 0))


@pytest.mark.parametrize('when', ['queued', 'running', 'one_running_one_waiting'])
def test_shutdown_releases_uncollected_thumbnail_images(monkeypatch, when):
    started, release = Event(), Event()
    image = Image.new('RGB', (12, 16), 'red')
    calls = []

    def build(*args):
        calls.append(args)
        started.set()
        if not release.wait(5):
            raise RuntimeError('test worker not released')
        return image

    monkeypatch.setattr(jobs, 'get_page_thumbnail', build)
    tasks = jobs.ThumbnailTasks(workers=1)
    try:
        assert tasks.submit(0, ('first',), Path('.'), Path('scan'), {}) == 1
        assert started.wait(5)
        if when == 'queued':
            release.set()
            tasks._pool.shutdown(wait=True)
            assert tasks._completed.qsize() == 1
        elif when == 'one_running_one_waiting':
            assert tasks.submit(1, ('second',), Path('.'), Path('scan2'), {}) == 2
        tasks.shutdown()
        # Do not wait for the running worker to finish to detach the owner.
        assert tasks.active == 0
        assert tasks.submit(2, ('third',), Path('.'), Path('scan3'), {}) is None
        if when != 'queued':
            assert not release.is_set()
        release.set()
        tasks._pool.shutdown(wait=True)
        assert len(calls) == 1
        assert tasks.collect() == []
        _assert_closed(image)
        tasks.shutdown()
    finally:
        release.set()
        tasks.shutdown()
        tasks._pool.shutdown(wait=True)
        image.close()


def test_shutdown_preserves_already_collected_image(monkeypatch):
    image = Image.new('RGB', (12, 16), 'red')
    monkeypatch.setattr(jobs, 'get_page_thumbnail', lambda *args: image)
    tasks = jobs.ThumbnailTasks()
    try:
        assert tasks.submit(0, ('first',), Path('.'), Path('scan'), {}) == 1
        tasks._pool.shutdown(wait=True)
        result, = tasks.collect()
        assert result.image is image
        tasks.shutdown()
        assert result.image.getpixel((0, 0)) == (255, 0, 0)
        assert tasks.active == 0
    finally:
        tasks.shutdown()
        image.close()


def test_cancel_pending_keeps_running_result_for_live_consumer(monkeypatch):
    started, release = Event(), Event()
    image = Image.new('RGB', (12, 16), 'red')
    def build(*args):
        started.set()
        if not release.wait(5):
            raise RuntimeError('test worker not released')
        return image
    monkeypatch.setattr(jobs, 'get_page_thumbnail', build)
    tasks = jobs.ThumbnailTasks(workers=1)
    try:
        assert tasks.submit(0, ('first',), Path('.'), Path('scan'), {}) == 1
        assert started.wait(5)
        assert tasks.submit(1, ('second',), Path('.'), Path('scan2'), {}) == 2
        tasks.cancel_pending()
        release.set()
        tasks._pool.shutdown(wait=True)
        results = {result.ticket: result for result in tasks.collect()}
        assert results[1].image is image
        assert results[1].image.getpixel((0, 0)) == (255, 0, 0)
        assert results[2].error == 'cancelled'
        assert tasks.active == 0
    finally:
        release.set()
        tasks.shutdown()
        tasks._pool.shutdown(wait=True)
        image.close()


def test_shutdown_races_two_worker_completions(monkeypatch):
    from threading import Barrier
    for _ in range(30):
        barrier = Barrier(3)
        images = [Image.new('RGB', (12, 16), 'red') for _ in range(2)]

        def build(root, source, names):
            barrier.wait(timeout=5)
            return images[int(source.name)]

        monkeypatch.setattr(jobs, 'get_page_thumbnail', build)
        tasks = jobs.ThumbnailTasks()
        try:
            for index in range(2):
                assert tasks.submit(index, ('race', index), Path('.'), Path(str(index)), {}) is not None
            barrier.wait(timeout=5)
            tasks.shutdown()
            tasks._pool.shutdown(wait=True)
            assert tasks.active == 0
            assert tasks.collect() == []
            for image in images:
                _assert_closed(image)
        finally:
            tasks.shutdown()
            tasks._pool.shutdown(wait=True)
            for image in images:
                image.close()
