"""Per-page export checkpoints and optional wall-clock profiling.

Existing public export APIs stay unchanged. UI cancellation is checked at
safe boundaries, never inside an atomic write or inside a diagnostic's
exception-to-unavailable conversion. Timings are opt-in local profile logs,
not nondeterministic fields in the training annotation or manifest.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from time import perf_counter
from typing import Callable

from .zip_publish import TrainingExportCancelled


@dataclass
class _Session:
    should_stop: Callable[[], bool] | None
    last: float
    stages: dict[str, float] = field(default_factory=dict)

    def check_stop(self):
        if self.should_stop is not None and self.should_stop():
            raise TrainingExportCancelled("训练标记包导出已停止")


_CURRENT: ContextVar[_Session | None] = ContextVar("training_page_session", default=None)


@contextmanager
def training_page_session(page: Path, index: int, *, should_stop=None):
    session = _Session(should_stop, perf_counter())
    token = _CURRENT.set(session)
    try:
        session.check_stop()
        yield session.stages
        session.check_stop()
    finally:
        _CURRENT.reset(token)
        from ..quality.draw_performance_profile import record_page
        record_page(page, index, session.stages, mode="training", stage_group="training_page")


def training_stage_completed(name: str):
    session = _CURRENT.get()
    if session is None:
        return
    now = perf_counter()
    session.stages[name] = now - session.last
    session.last = now
    session.check_stop()
