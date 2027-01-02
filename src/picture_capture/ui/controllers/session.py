from __future__ import annotations

import json
import math
import stat
import tempfile
from pathlib import Path
from typing import Any

from ...runtime.environment import legacy_user_config_files, user_config_root


SESSION_STATE_FILENAME = "session_state.json"


class SessionController:
    """Coordinate lightweight application-session persistence and restoration."""

    def __init__(self, app: Any) -> None:
        self.app = app

    @staticmethod
    def default_state_path() -> Path:
        return user_config_root() / SESSION_STATE_FILENAME

    def read_state(self) -> dict:
        app = self.app
        def read_candidate(candidate):
            try:
                raw = json.loads(candidate.read_text(encoding="utf-8"))
                return raw if isinstance(raw, dict) else None
            except (OSError, ValueError, TypeError):
                return None

        # The current session is the overwhelmingly common launch path.
        # Do not discover historical configuration directories unless needed,
        # or issue a separate exists() probe before the authoritative read.
        current = read_candidate(app._session_path)
        if current is not None:
            return current
        for candidate in legacy_user_config_files(SESSION_STATE_FILENAME):
            state = read_candidate(candidate)
            if state is not None:
                return state
        return {}

    def save_state(self) -> None:
        app = self.app
        try:
            state = {
                "last_project": str(app.project.root) if app.project else "",
                "last_page": app.current_page.name if app.current_page else "",
                "last_page_index": app.current_index,
                "image_suffix": app.settings.image_suffix,
                "page_range": (
                    app.page_range_var.get()
                    if hasattr(app, "page_range_var")
                    else "current"
                ),
                "page_range_spec": (
                    app.page_range_spec_var.get()
                    if hasattr(app, "page_range_spec_var")
                    else ""
                ),
                "view_zoom_percent": round(app.view_scale * 100),
                "appearance_mode": app.appearance_preference,
                "workspace_mode": getattr(app, "workspace_mode", "最大"),
                "section_expanded": dict(app.section_expanded),
                "line_edit_locked": bool(getattr(app, "_line_edit_locked", False)),
            }
            rendered = json.dumps(state, ensure_ascii=False, indent=2)
            # Project open and layout restoration can request the same save
            # twice. Only skip publication if the actual current file agrees;
            # an external replacement, deletion or legacy restore must heal.
            if getattr(app, "_last_session", None) == state:
                try:
                    # Only inspect regular files. A symlink or special file
                    # must not turn a convenience save into an unbounded read.
                    if stat.S_ISREG(app._session_path.lstat().st_mode):
                        with app._session_path.open("r", encoding="utf-8") as stream:
                            if stream.read(len(rendered) + 1) == rendered:
                                return
                except (OSError, UnicodeError):
                    pass
            app._session_path.parent.mkdir(parents=True, exist_ok=True)
            # Each publisher owns its staging file. Never truncate another
            # instance's pending save or follow a leftover fixed-name link.
            tmp: Path | None = None
            try:
                with tempfile.NamedTemporaryFile(
                    "w", encoding="utf-8", dir=app._session_path.parent,
                    prefix=f".{app._session_path.name}.", suffix=".tmp",
                    delete=False,
                ) as handle:
                    tmp = Path(handle.name)
                    handle.write(rendered)
                tmp.replace(app._session_path)
            finally:
                if tmp is not None:
                    try:
                        tmp.unlink(missing_ok=True)
                    except OSError:
                        pass
            app._last_session = state
        except OSError:
            # Session restoration is a convenience feature; never block editing
            # because a locked-down profile cannot persist it.
            pass

    def restore_last_session(self) -> None:
        from ..startup_scan_prefetch import clear_startup_scan_prefetch
        app = self.app
        # Startup restoration is a convenience, not a new navigation intent.
        # A delayed idle callback must not replace a manually selected project
        # or touch a session whose Tk owner is closing.
        active = getattr(app, "_ui_worker_key_active", None)
        if (getattr(app, "project", None) is not None
                or getattr(app, "_project_switch_committing", False)
                or getattr(app, "_ui_close_requested", False)
                or getattr(app, "_ui_worker_shutdown", False)
                or (callable(active) and active("project-load"))):
            clear_startup_scan_prefetch(app)
            return
        state = app._last_session or {}
        root_text = str(state.get("last_project") or "").strip()
        if not root_text:
            clear_startup_scan_prefetch(app)
            app._restore_workspace_layout()
            return
        try:
            root = Path(root_text).expanduser()
            available = root.is_dir()
        except (OSError, RuntimeError, ValueError):
            # An unavailable home directory or malformed path is not a reason
            # to skip restoring the workspace or block manual project opening.
            clear_startup_scan_prefetch(app)
            app.status_var.set("上次项目路径无效，请重新选择项目。")
            app._restore_workspace_layout()
            return
        if not available:
            clear_startup_scan_prefetch(app)
            app.status_var.set(f"上次项目不可用：{root}")
            app._restore_workspace_layout()
            return
        page_range = state.get("page_range")
        if isinstance(page_range, str) and page_range in {"current", "to_end", "specified"}:
            app.page_range_var.set(page_range)
        app.page_range_spec_var.set(str(state.get("page_range_spec") or ""))
        try:
            zoom_value = state.get("view_zoom_percent")
            try:
                zoom = float(zoom_value) / 100.0 if zoom_value is not None else None
                target_view_scale = (
                    min(3.0, max(0.08, zoom)) if zoom is not None and math.isfinite(zoom) else None
                )
            except (TypeError, ValueError, OverflowError):
                target_view_scale = None
            app.status_var.set(f"正在后台恢复上次项目：{root}")
            app._load_project(
                root,
                requested_suffix=(
                    str(state.get("image_suffix") or "").strip() or None
                ),
                target_page=str(state.get("last_page") or "").strip() or None,
                target_index=state.get("last_page_index"),
                target_view_scale=target_view_scale,
            )
        except Exception as exc:
            app.status_var.set(f"无法恢复上次项目：{exc}")
        finally:
            clear_startup_scan_prefetch(app)
