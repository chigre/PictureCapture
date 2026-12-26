"""Nonblocking Tk worker generations, callbacks and close-safe queue polling.

Historical app class names and signatures stay stable; current Tk modules,
thread/queue callbacks, and OCR runtime helpers are injected per invocation.
"""
from __future__ import annotations
from typing import Any
from time import monotonic


_INTERACTIVE_POLL_MS = 8


def _worker_poll_delay(handlers, fallback: int) -> int:
    """Prioritize page/crop delivery, then a visible reference index."""
    reference_pending = False
    for key, _generation in handlers:
        if key in {"project-load", "page-load"} or key.startswith(
            ("review-render-", "focused-filter-render-")
        ):
            return _INTERACTIVE_POLL_MS
        if key.startswith("review-reference-index-"):
            reference_pending = True
    # Reference indexing can take hundreds of milliseconds. Do not apply
    # the 8 ms foreground crop cadence throughout that heavier operation.
    return min(fallback, 20) if reference_pending else fallback


def _register_owned_poll(self, milliseconds):
    """Register one callback before replacing the previous accepted owner."""
    owner = object()
    deadline = None if milliseconds is None else monotonic() + milliseconds / 1000
    job = None

    def run():
        if (self.__dict__.get("_ui_worker_poll_owner") is not owner
                or job is None or self._ui_worker_poll_job != job):
            return
        self._poll_ui_worker_queue()

    job = self.after_idle(run) if milliseconds is None else self.after(milliseconds, run)
    self._ui_worker_poll_job = job
    self._ui_worker_poll_owner = owner
    self._ui_worker_poll_deadline = deadline
    if milliseconds is not None:
        self._ui_worker_poll_idle_fallback_used = False


def _expedite_interactive_poll(self, delay):
    """Advance a known slower timer; retain the accepted observer on refusal."""
    old_job = self._ui_worker_poll_job
    deadline = self.__dict__.get("_ui_worker_poll_deadline")
    if (delay not in (_INTERACTIVE_POLL_MS, 20) or deadline is None
            or deadline <= monotonic() + delay / 1000):
        return
    try:
        _register_owned_poll(self, delay)
    except Exception:
        return
    # A canceled callback may already be queued. The dispatch token, not the
    # Tcl handle, is its authority. Avoid canceling a reused adapter handle.
    if old_job != self._ui_worker_poll_job:
        try:
            self.after_cancel(old_job)
        except Exception:
            pass


def start_ui_worker(
    self, key: str, worker, on_done, on_error=None, *, wait_on_close: bool = False,
    deps: dict[str, Any],
) -> int:
    threading = deps["threading"]
    traceback = deps["traceback"]
    """Run one replaceable blocking operation without letting its worker touch Tk.

    wait_on_close is reserved for workers that may mutate durable files.
    A close request suppresses their UI callback but defers destroy() until
    the worker has reached its own success/error cleanup boundary.
    """
    if self._ui_worker_shutdown or self._ui_close_requested:
        return -1
    # Keep the previous callback ownership until a replacement thread has
    # *actually* started. A failed constructor/start cannot invalidate an
    # older durable writer or strand its wait-on-close generation.
    previous_generation = self._ui_worker_generations.get(key)
    stale = {
        token: handler for token, handler in self._ui_worker_handlers.items()
        if token[0] == key
    }
    for token in stale:
        self._ui_worker_handlers.pop(token, None)
    generation = int(self._ui_worker_generations.get(key, 0)) + 1
    self._ui_worker_generations[key] = generation
    token = (key, generation)
    self._ui_worker_handlers[token] = (on_done, on_error)
    self._ui_worker_active.add(token)
    if wait_on_close:
        self._ui_worker_close_wait.add(token)

    # The worker needs the delivery queue, not the Tk owner.
    delivery_queue = self._ui_worker_queue

    def runner() -> None:
        try:
            result = worker()
            event = ("done", key, generation, result, None, None)
        except BaseException as exc:
            # Even a worker interruption must retire its active/close-wait
            # token through the ordinary error path. Never acknowledge success.
            try:
                detail = traceback.format_exc()
                error = exc if isinstance(exc, Exception) else RuntimeError(
                    f"Background worker interrupted: {type(exc).__name__}"
                )
            except BaseException:
                # Error reporting must not prevent terminal delivery.
                detail = None
                error = RuntimeError("Background worker failed; traceback unavailable")
            event = ("error", key, generation, None, error, detail)
        delivery_queue.put(event)

    def rollback_reservation() -> None:
        # Restore only the prior generation displaced by this attempted
        # replacement; never discard another worker's close-wait ownership.
        self._ui_worker_handlers.pop(token, None)
        self._ui_worker_active.discard(token)
        self._ui_worker_close_wait.discard(token)
        self._ui_worker_handlers.update(stale)
        if previous_generation is None:
            self._ui_worker_generations.pop(key, None)
        else:
            self._ui_worker_generations[key] = previous_generation

    try:
        # Register the first Tk poll before constructing or starting a worker.
        # If Tcl rejects after(), no background operation has begun, so this
        # generation can be rolled back without stranding a running worker.
        # Keep an accepted poll if Thread construction/start later fails: it
        # can still service a restored same-key worker, or harmlessly drain
        # once when this was the only attempted worker.
        delay = _worker_poll_delay(self._ui_worker_handlers, 40)
        if self._ui_worker_poll_job is None:
            _register_owned_poll(self, delay)
        else:
            _expedite_interactive_poll(self, delay)
        threading.Thread(
            target=runner, name=f"PictureCapture-{key}-{generation}", daemon=True,
        ).start()
    except Exception:
        rollback_reservation()
        raise
    return generation


def schedule_ui_worker_poll(self, milliseconds: int = 40) -> bool:
    """Best-effort Tk-thread registration; never lose durable-worker ownership.

    An idle fallback is attempted at most once until a normal timed poll is
    accepted. Both schedulers can fail during Tcl teardown; leave the window
    visible and retryable rather than silently abandoning a durable worker.
    """
    if self._ui_worker_poll_job is not None:
        return True
    try:
        _register_owned_poll(self, milliseconds)
    except Exception:
        if getattr(self, "_ui_worker_poll_idle_fallback_used", False):
            return False
        try:
            _register_owned_poll(self, None)
        except Exception:
            return False
        self._ui_worker_poll_idle_fallback_used = True
        return True
    self._ui_worker_poll_idle_fallback_used = False
    return True


def _handle_poll_registration_failure(self) -> None:
    """Keep deferred close intent authoritative while exposing a retry surface."""
    if self._ui_close_requested:
        # Do not cancel close intent: worker callbacks must remain suppressed
        # after their handlers were invalidated. Reopening only permits an
        # explicit close retry to re-establish the Tk completion observer.
        try:
            self.deiconify()
        except Exception:
            pass
    try:
        self.status_var.set(
            "后台操作尚未结束，界面轮询暂不可用；请保持程序运行并重试关闭。"
        )
    except Exception:
        pass


def poll_ui_worker_queue(self, *, deps: dict[str, Any]) -> None:
    tk = deps["tk"]
    queue = deps["queue"]
    traceback = deps["traceback"]
    self._ui_worker_poll_job = None
    self._ui_worker_poll_owner = None
    self._ui_worker_poll_deadline = None
    if self._ui_worker_shutdown:
        return
    processed = 0
    deadline = monotonic() + 0.012  # 12 ms cooperative UI delivery budget
    budget_exhausted = False
    while processed < 48:
        try:
            kind, key, generation, result, exc, detail = self._ui_worker_queue.get_nowait()
        except queue.Empty:
            break
        processed += 1
        token = (key, generation)
        self._ui_worker_active.discard(token)
        self._ui_worker_close_wait.discard(token)
        handler = self._ui_worker_handlers.pop(token, None)
        owned = (
            not self._ui_close_requested
            and generation == self._ui_worker_generations.get(key)
            and handler is not None
        )
        try:
            if owned:
                on_done, on_error = handler
                try:
                    if kind == "done":
                        on_done(result)
                    elif on_error is not None:
                        on_error(exc, detail)
                    else:
                        if detail:
                            print(detail)
                        self.show_error(f"{key}失败", exc)
                except tk.TclError:
                    pass
                except Exception as callback_exc:
                    traceback.print_exc()
                    try:
                        self.show_error(f"{key}完成处理失败", callback_exc)
                    except tk.TclError:
                        pass
        finally:
            if kind == "done" and key in {"page-load", "project-load"}:
                from .page_load_payload import release_page_worker_result
                release_page_worker_result(key, result, getattr(self, "image", None))
            elif kind == "done" and not owned and key.startswith("review-render-"):
                from .review_trace_lifecycle import release_discarded_review_render
                release_discarded_review_render(result)
            elif kind == "done" and not owned and key.startswith(
                ("focused-filter-render-", "focused-filter-prefetch-")
            ):
                from .focused_crop_delivery import discard_focused_crop_payload
                discard_focused_crop_payload(result)
        # A single callback is not interruptible. Yield only between
        # completed deliveries, after releasing their private resources.
        # Durable close-wait tokens for unprocessed events remain live.
        if monotonic() >= deadline:
            budget_exhausted = True
            break

    if self._ui_close_requested and not self._ui_worker_close_wait:
        try:
            self.after_idle(self.on_close)
        except Exception:
            # Already on the Tk thread: finish the deferred close directly.
            self.on_close()
        return
    if (
        (self._ui_worker_handlers or self._ui_worker_close_wait or self._ui_worker_active)
        and not self._ui_worker_shutdown
    ):
        delay = 8 if budget_exhausted or processed >= 48 else _worker_poll_delay(self._ui_worker_handlers, 60)
        if not schedule_ui_worker_poll(self, delay):
            _handle_poll_registration_failure(self)


def _ui_worker_key_active(self, key: str, *, deps: dict[str, Any]) -> bool:
    return any(token[0] == key for token in self._ui_worker_active)


def _invalidate_ui_worker(self, key: str, *, deps: dict[str, Any]) -> None:
    self._ui_worker_generations[key] = int(self._ui_worker_generations.get(key, 0)) + 1
    stale = [token for token in self._ui_worker_handlers if token[0] == key]
    for token in stale:
        self._ui_worker_handlers.pop(token, None)
