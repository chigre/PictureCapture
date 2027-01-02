"""Bounded background thumbnail I/O. No Tk or GUI objects in worker threads.

The GUI owns selection, priority and PhotoImage creation. Only decoded small PIL
images and immutable identity tickets cross back through a thread-safe queue.
Every file generation and cache validation runs off the Tk event loop.
"""
from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor, CancelledError
from dataclasses import dataclass
from pathlib import Path
from queue import Empty, Queue
from threading import Lock
from typing import Mapping

from PIL import Image

from picture_capture.thumbnail.cache import get_page_thumbnail

_NATIVE_THUMBNAIL_DECODER = get_page_thumbnail


@dataclass(frozen=True)
class ThumbnailResult:
    ticket: int
    page_index: int
    identity: tuple
    image: object | None
    error: str | None = None
    cancelled: bool = False
    owns_image: bool = False


def release_collected_thumbnail(result) -> None:
    """Release native private pixels, never an externally borrowed result."""
    if (type(result) is ThumbnailResult and result.owns_image
            and isinstance(result.image, Image.Image)):
        result.image.close()


class ThumbnailTasks:
    """Max two running jobs; no unbounded backlog under rapid page scrolling."""

    def __init__(self, *, workers: int = 2) -> None:
        self._pool = ThreadPoolExecutor(
            max_workers=max(1, min(2, workers)), thread_name_prefix="pc-thumb",
        )
        self._completed: Queue[ThumbnailResult] = Queue()
        self._futures: dict[int, Future] = {}
        self._serial = 0
        self._closed = False
        self._completion_lock = Lock()

    @property
    def active(self) -> int:
        return len(self._futures)

    def submit(
        self, page_index: int, identity: tuple, project_root: Path,
        source_path: Path, names: Mapping[str, str],
    ) -> int | None:
        if self._closed or len(self._futures) >= 2:
            return None
        self._serial += 1
        ticket = self._serial
        # The worker owns scan I/O, source hashing and image decoding.
        decode = get_page_thumbnail
        future = self._pool.submit(
            decode, project_root, source_path, names,
        )
        self._futures[ticket] = future

        def finished(fut: Future) -> None:
            try:
                image = fut.result()
                result = ThumbnailResult(
                    ticket, page_index, identity, image,
                    owns_image=decode is _NATIVE_THUMBNAIL_DECODER,
                )
            except CancelledError:
                result = ThumbnailResult(ticket, page_index, identity, None, "cancelled", cancelled=True)
            except BaseException as exc:
                # Future.result can re-raise a worker interruption. Always
                # publish a terminal result so its bounded slot is released.
                try:
                    error = str(exc) or type(exc).__name__
                except BaseException:
                    # Exception formatting itself may fail; the terminal
                    # result must still release the bounded worker slot.
                    error = type(exc).__name__
                result = ThumbnailResult(ticket, page_index, identity, None, error)
            # Queue is thread-safe. NEVER call tkinter/after from this callback.
            with self._completion_lock:
                if not self._closed:
                    self._completed.put(result)
                    return
            # Shutdown has no future consumer for this private worker result.
            if isinstance(result.image, Image.Image):
                result.image.close()

        future.add_done_callback(finished)
        return ticket

    def collect(self) -> list[ThumbnailResult]:
        results: list[ThumbnailResult] = []
        while True:
            try:
                item = self._completed.get_nowait()
            except Empty:
                return results
            self._futures.pop(item.ticket, None)
            results.append(item)

    def cancel_pending(self) -> None:
        """Cancel waiting jobs; running ones may finish and are discarded by UI."""
        for future in self._futures.values():
            future.cancel()

    def shutdown(self) -> None:
        with self._completion_lock:
            if self._closed:
                return
            self._closed = True
        # Do not hold the lock while cancelling: Future.cancel() can run
        # finished() synchronously on this thread.
        self.cancel_pending()
        self._pool.shutdown(wait=False, cancel_futures=True)
        # Completion either queued before closure or observes _closed above.
        # Only uncollected images still belong to this task owner.
        for result in self.collect():
            if isinstance(result.image, Image.Image):
                result.image.close()
        self._futures.clear()


__all__ = ["ThumbnailTasks", "ThumbnailResult"]
