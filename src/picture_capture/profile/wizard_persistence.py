"""Explicit Profile wizard save, step transitions and close behavior; no schema changes."""
from __future__ import annotations
from typing import TYPE_CHECKING
from .ocr_parameter_contract import profile_validation_changed
if TYPE_CHECKING:
    from ..models import AppSettings


def publish_current_profile_pair(root, settings, *, settings_path, profile_path):
    """Publish native Wizard configuration under the existing writer lock."""
    from pathlib import Path
    from .. import models
    from ..io.formats import native_text_bytes
    from ..persistence.configuration_scope import (
        configuration_write_scope, require_clear_configuration_routes,
    )
    from ..persistence.profile_pair_publication import (
        read_profile_pair, publish_profile_pair,
    )
    from .dictionary import serialize_project_profile
    from .settings_storage_io import serialize_settings_json

    # Prepare both canonical payloads before touching live settings or disk.
    payloads = (
        native_text_bytes(serialize_settings_json(settings, deps={
            "canonicalize_app_settings_payload": models.canonicalize_app_settings_payload,
            "_normalize_display_opacity": models._normalize_display_opacity,
            "asdict": models.asdict, "json": models.json,
        })),
        native_text_bytes(serialize_project_profile(settings, settings.dictionary_profile_id)),
    )
    require_clear_configuration_routes(root)
    target = Path(settings_path(root))
    sidecar = Path(profile_path(root))
    if target.parent != sidecar.parent or sidecar.name != "dictionary_profile.json":
        raise RuntimeError("Project configuration route changed; reopen before saving")
    with configuration_write_scope(target):
        require_clear_configuration_routes(root)
        if Path(settings_path(root)) != target or Path(profile_path(root)) != sidecar:
            raise RuntimeError("Project configuration route changed; reopen before saving")
        expected = read_profile_pair(target.parent, target.name)
        publish_profile_pair(target.parent, target.name, expected=expected, payloads=payloads)


class ProfileDraftRejected(ValueError):
    """The current save attempt stopped before touching live or disk settings."""


def persist_current_profile(
    self, *, finalize: bool = False, apply_runtime: bool = False,

    deps,
) -> AppSettings:
    replace = deps["replace"]
    copy_settings = deps["copy_settings"]
    settings_path = deps["settings_path"]
    write_project_profile = deps["write_project_profile"]
    project_profile_path = deps["project_profile_path"]
    """Write current Wizard fields so navigation/closing cannot lose work."""
    try:
        if self.parent.project is not self.project:
            raise ValueError("项目已经切换，拒绝保存旧 Profile。")
        settings = self._settings_from_ui()
        if not finalize:
            # A partial Wizard save is a recoverable draft, not proof that a
            # new-project Profile has completed the full setup workflow.
            settings.profile_setup_version = int(
                getattr(self.working, "profile_setup_version", 0) or 0
            )
        settings.profile_last_validated_pages = list(
            getattr(self.working, "profile_last_validated_pages", []) or []
        )
        # Catch effective input changes even if a Tk after-idle change callback
        # has not run yet (for example Return followed immediately by Save).
        if profile_validation_changed(self.working, settings):
            settings.profile_last_validated_pages = []
    except Exception as exc:
        raise ProfileDraftRejected(str(exc)) from exc
    publish_pair = deps.get("publish_profile_pair")
    if publish_pair is not None:
        publish_pair(self.project.root, settings, settings_path=settings_path,
                     profile_path=project_profile_path)
        # Publish live values only after the verified disk transaction.
        copy_settings(self.parent.settings, settings)
    else:
        # Compatibility for alternate/injected legacy writer implementations.
        copy_settings(self.parent.settings, settings)
        self.parent.settings.to_json(settings_path(self.project.root))
        write_project_profile(
            project_profile_path(self.project.root),
            self.parent.settings,
            self.parent.settings.dictionary_profile_id,
            force=True,
        )
    self.working = replace(settings)
    self._headword_preset_reset_pending = False
    self.parent.sync_quick_settings()
    if apply_runtime:
        self.parent.redraw()
    return settings



def save_profile_progress(
    self, *, finalize: bool = False, apply_runtime: bool = False,
    status: str = "Project Profile 当前内容已保存",

    deps,
) -> bool:
    messagebox = deps["messagebox"]
    self._profile_draft_rejected = False
    try:
        self._persist_current_profile(
            finalize=finalize, apply_runtime=apply_runtime,
        )
        self.parent.status_var.set(status)
        self._profile_publication_uncertain = False
        return True
    except Exception as exc:
        self._profile_draft_rejected = isinstance(exc, ProfileDraftRejected)
        if not self._profile_draft_rejected:
            self._profile_publication_uncertain = True
        messagebox.showerror(
            "Project Profile 保存失败", str(exc), parent=self,
        )
        return False



def move_step(self, delta: int) -> None:
    # 上一步 / 下一步 are explicit save points.
    if not self._save_profile_progress():
        return
    current = self.notebook.index(self.notebook.select())
    target = max(0, min(len(self.tabs) - 1, current + int(delta)))
    self.notebook.select(self.tabs[target])
    if (current == 0 and target == 1 and self.working.dictionary_layout_kind != "illustrated"
            and not self._analysis_suggestion and not self._analysis_running):
        self.analyze_representative_pages(auto_apply=True)



def save_and_close(self, *, deps) -> None:
    messagebox = deps["messagebox"]
    if vars(self).get("_closing") or vars(self).get("_profile_close_in_progress"):
        return
    state = vars(self)
    state["_profile_close_in_progress"] = True
    try:
        # The confirmation button saves immediately, even if the user chooses
        # to go back to validation instead of closing the Wizard.
        if not self._save_profile_progress(
            finalize=False,
            status="Project Profile 当前内容已保存",
        ):
            return
        try:
            if not self.working.profile_last_validated_pages:
                if not messagebox.askyesno(
                    "Profile 尚未完整验证",
                    "当前设置尚未通过全部代表页测试，或测试后又修改了设置。\n\n"
                    "建议先到【4 测试与确认】运行“测试当前 Profile”。"
                    "是否仍然保存并使用当前设置？",
                    parent=self,
                ):
                    self.notebook.select(self.tabs[3])
                    return
            if not self._save_profile_progress(
                finalize=True,
                apply_runtime=True,
                status="Project Profile 已保存并应用",
            ):
                return
            self._closing = True
            if self._validation_running:
                self._validation_close_requested = True
                self._validation_stop_event.set()
                self.validation_status_var.set("正在安全结束当前测试页，完成后关闭…")
                return
            self.destroy()
        except Exception as exc:
            messagebox.showerror("Project Profile 保存失败", str(exc), parent=self)

    finally:
        state.pop("_profile_close_in_progress", None)



def close_without_save(self, *, deps) -> None:
    messagebox = deps["messagebox"]
    PROFILE_SETUP_VERSION = deps["PROFILE_SETUP_VERSION"]
    state = vars(self)
    if state.get("_closing") or state.get("_profile_close_in_progress"):
        return
    state["_profile_close_in_progress"] = True
    try:
        # Preserve normal draft saving. Only a proven prepublication rejection
        # may offer discard; a disk or live publication failure is uncertain.
        if not self._save_profile_progress(
            finalize=False,
            apply_runtime=True,
            status="Project Profile 当前内容已保存",
        ):
            if (not state.get("_profile_draft_rejected")
                    or state.get("_profile_publication_uncertain")):
                return
            if not messagebox.askyesno(
                "放弃本次未保存的 Profile 输入？",
                "本次保存未进入配置写入步骤。是否放弃本次未保存的输入并关闭？"
                "此前已经保存的内容不会因此被撤销。",
                default="no", parent=self,
            ):
                return
        elif self.new_project and int(
            getattr(self.parent.settings, "profile_setup_version", 0) or 0
        ) < PROFILE_SETUP_VERSION:
            if not messagebox.askyesno(
                "尚未完成 Project Profile",
                "当前内容已经保存。项目 Profile 尚未完整确认，确定先关闭吗？"
                "以后可从【项目Profile】继续。",
                parent=self,
            ):
                return
        self._closing = True
        if self._validation_running:
            self._validation_close_requested = True
            self._validation_stop_event.set()
            self.validation_status_var.set("正在安全结束当前测试页，完成后关闭…")
            return
        self.destroy()
    finally:
        state.pop("_profile_close_in_progress", None)

