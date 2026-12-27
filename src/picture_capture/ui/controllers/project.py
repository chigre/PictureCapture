from __future__ import annotations

"""Project-entry orchestration for the main Picture Capture window.

This migration step owns only the user-facing project-selection boundary:
choosing a directory, deciding whether it is an existing/new project, and
selecting the scan-image suffix for a new project.  The larger asynchronous
``PictureCaptureApp._load_project`` state transition intentionally remains in
``app.py`` until it can be extracted independently.
"""

from pathlib import Path
from typing import Any
from tkinter import filedialog, messagebox, simpledialog

from ...models import project_page_images
from ...persistence.project_storage import has_legacy_project_data, is_managed_project


class ProjectController:
    """Coordinate opening or creating a project while the app owns loaded state."""

    def __init__(self, app: Any) -> None:
        self.app = app

    def choose_new_project_image_suffix(self, root: Path) -> str | None:
        """Choose the scan-image extension once when creating a project."""
        app = self.app
        pages = project_page_images(root)
        if not pages:
            raise ValueError("所选目录中没有 tif/tiff/png/jpg/jpeg/bmp 扫描图片。")

        counts: dict[str, int] = {}
        for page in pages:
            suffix = page.suffix.lower()
            counts[suffix] = counts.get(suffix, 0) + 1
        suffixes = sorted(counts, key=lambda item: (-counts[item], item))
        if len(suffixes) == 1:
            return suffixes[0]

        choices = "，".join(f"{suffix}（{counts[suffix]} 张）" for suffix in suffixes)
        initial = suffixes[0]
        while True:
            value = simpledialog.askstring(
                "选择扫描图片格式",
                "检测到该文件夹包含多种扫描图片格式：\n"
                f"{choices}\n\n"
                "请输入本项目要使用的图片后缀（例如 .png 或 .tif）：",
                initialvalue=initial,
                parent=app,
            )
            if value is None:
                return None
            suffix = app._normalize_suffix(value)
            if suffix in counts:
                return suffix
            messagebox.showerror(
                "图片格式不存在",
                f"该文件夹中没有 {suffix} 扫描图片。\n可选格式：{', '.join(suffixes)}",
                parent=app,
            )
            initial = suffix

    def confirm_configuration_recovery(self, root: Path) -> bool:
        """Recover only through an explicit, inactive project selection."""
        from ...persistence.profile_pair_publication import (
            inspect_project_profile_recovery, recover_project_profile_configuration,
        )
        app = self.app
        # Do not change files underneath an active project, including the
        # project that owns a modal editor or a pending background load.
        def ensure_idle():
            active = getattr(app, "project", None)
            busy = getattr(app, "_ui_worker_key_active", None)
            same_project = (active is not None and
                            Path(active.root).expanduser().resolve() == root.expanduser().resolve())
            if (same_project
                    or getattr(app, "_project_switch_committing", False)
                    or getattr(app, "_ui_close_requested", False)
                    or getattr(app, "_ui_worker_shutdown", False)
                    or (callable(busy) and busy("project-load"))):
                raise RuntimeError("目标项目仍在使用或程序正在切换项目。请结束相关操作；必要时重新启动程序，再手动选择待恢复项目。")
        ensure_idle()
        plan = inspect_project_profile_recovery(root)
        if plan is None:
            return True
        marker = plan[0]
        action = ("回滚未提交的配置更改" if marker.name.endswith(".pending.json")
                  else "保留已提交的配置并清理事务残留")
        if not messagebox.askyesno(
            "恢复项目配置",
            f"发现上次保存中断的 Settings/Profile 事务。\n\n"
            f"项目：{root}\n操作：{action}。\n\n"
            "请确认没有其他 Picture Capture 实例正在编辑此项目。"
            "建议先备份项目目录。只有事务记录和文件归属核验通过才会恢复。"
            "是否继续？",
            default="no", parent=app,
        ):
            return False
        ensure_idle()
        recover_project_profile_configuration(root, plan)
        return True

    def open_project(self) -> None:
        """Choose a project directory and hand the resolved request to the loader."""
        app = self.app
        chosen = filedialog.askdirectory(title="选择词典扫描项目目录")
        if not chosen:
            return
        try:
            root = Path(chosen)
            from ...persistence.configuration_scope import require_clear_configuration_routes
            try:
                require_clear_configuration_routes(root)
            except RuntimeError:
                if not self.confirm_configuration_recovery(root):
                    return
                require_clear_configuration_routes(root)
            if is_managed_project(root) and not messagebox.askyesno(
                "既有项目",
                "此目录已经包含 Picture Capture 项目资料。是否作为既有项目打开？",
                parent=app,
            ):
                return
            existing_project = is_managed_project(root) or has_legacy_project_data(root)
            requested_suffix = None
            if not existing_project:
                requested_suffix = self.choose_new_project_image_suffix(root)
                if requested_suffix is None:
                    return
            template_root = None
            if not existing_project and messagebox.askyesno(
                "复用现有项目参数",
                "是否从另一个现有词典项目复制布局、OCR、切图等参数？\\n"
                "选择“否”将使用你保存的新项目默认参数（若无则使用内置默认）。",
                parent=app,
            ):
                source = filedialog.askdirectory(
                    title="选择要复制参数的已有项目目录",
                    parent=app,
                )
                if not source:
                    return
                template_root = Path(source)
                if template_root.expanduser().resolve() == root.expanduser().resolve():
                    messagebox.showerror(
                        "参数来源无效", "不能把新项目本身作为参数来源。", parent=app,
                    )
                    return
            app._load_project(
                root,
                requested_suffix=requested_suffix,
                launch_profile_setup=not existing_project,
                **({"parameter_template_root": template_root} if template_root is not None else {}),
            )
        except Exception as exc:
            app.show_error("无法打开项目", exc)
