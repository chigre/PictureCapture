"""Native drawing buttons keep their actual actions without eager dialog imports."""
from pathlib import Path
import os
import subprocess
import sys

import pytest


def test_native_drawing_menu_defers_optional_modules_and_routes_every_action(tmp_path):
    env = {**os.environ, **dict.fromkeys(("HOME", "USERPROFILE", "APPDATA",
                                         "LOCALAPPDATA", "XDG_CONFIG_HOME",
                                         "XDG_DATA_HOME", "XDG_CACHE_HOME"), str(tmp_path))}
    proc = subprocess.run([sys.executable, str(Path(__file__).resolve()), str(tmp_path)],
                          env=env, capture_output=True, text=True, timeout=90)
    if proc.returncode == 77 and sys.platform.startswith("linux"):
        pytest.skip(proc.stderr.strip())
    assert proc.returncode == 0, proc.stdout + proc.stderr


def _exercise(home):
    import tkinter as tk
    from tkinter import ttk, filedialog
    import time
    import hashlib
    from PIL import Image, ImageDraw
    from picture_capture import __version__
    from picture_capture.bootstrap.application import build_application
    from picture_capture.io.formats import pdic_path, read_pdic, write_pdic
    from picture_capture.models import AppSettings, Entry
    from picture_capture.persistence.project_storage import ensure_project_storage, settings_path
    from picture_capture.ui import workspace_tools as tools

    app_module = build_application()
    prefix = "picture_capture.ui."
    optional = {
        prefix + name for name in (
            "illustrated_dictionary_window", "dictionary_pattern_dialog", "attribute_pair_dialog",
            "adaptive_profile_review_dialog", "adaptive_learning_dialog", "ordinary_preview",
            "ocr_detection_inspector",
        )
    }
    assert not (optional & sys.modules.keys()), optional & sys.modules.keys()
    try:
        app = app_module.PictureCaptureApp()
    except tk.TclError as exc:
        if sys.platform.startswith("linux") and "display" in str(exc).lower():
            print(exc, file=sys.stderr)
            return 77
        raise
    errors = []
    app.report_callback_exception = lambda *args: errors.append(args)
    def descendants(widget):
        for child in widget.winfo_children():
            yield child
            yield from descendants(child)

    def button(label):
        values = [w for w in descendants(panel) if isinstance(w, ttk.Button) and w.cget("text") == label]
        assert len(values) == 1, (label, len(values))
        return values[0]

    try:
        title = "四、画线 / OCR / 插图 / 校对"
        assert not app.workspace_tools_visible
        assert not optional & sys.modules.keys(), optional & sys.modules.keys()
        panel = app.workspace_tools_sections[title]
        assert app.polygon_draw_button is button("编辑插图")
        assert app._ref_box_edit_button is button("编辑'REF'")
        # Eager native widgets (not their optional action imports) still take
        # part in actual preprocess lock/unlock even while the popup is hidden.
        app._set_workspace_preprocess_locked(True)
        assert "disabled" in button("图案样本（画/部）").state()
        button("图案样本（画/部）").invoke()
        assert prefix + "dictionary_pattern_dialog" not in sys.modules
        app._set_workspace_preprocess_locked(False)
        assert "disabled" not in button("图案样本（画/部）").state()
        tools.show_workspace_task(app, title)
        app.update_idletasks()
        assert not optional & sys.modules.keys(), optional & sys.modules.keys()

        # Real first-use guarded actions invoke the exact original callbacks.
        for label, module, status in (
            ("图案样本（画/部）", "dictionary_pattern_dialog", "请先打开词典扫描页"),
            ("词条版式（双图案）", "attribute_pair_dialog", "请先打开词典页面"),
            ("智能Profile（只读核对）", "adaptive_profile_review_dialog", "请先打开词典项目"),
            ("智能Profile（学习与验证）", "adaptive_learning_dialog", "请先打开词典项目"),
            ("普通画线试画（本页只读）", "ordinary_preview", "请先打开要试画的词典页。"),
        ):
            assert prefix + module not in sys.modules, module
            app.status_var.set("before")
            button(label).invoke()
            assert prefix + module in sys.modules and app.status_var.get() == status, (label, app.status_var.get())
        # The original archive action presents an actual file chooser; cancel
        # it at its existing boundary, without loading a file or training.
        chooser = filedialog.askopenfilename
        choices = []
        try:
            filedialog.askopenfilename = lambda **kw: choices.append(kw) or ""
            button("智能Profile（训练包学习）").invoke()
        finally:
            filedialog.askopenfilename = chooser
        assert len(choices) == 1 and choices[0]["parent"] is app and "training-v3" in choices[0]["title"]
        assert prefix + "ocr_detection_inspector" not in sys.modules
        previous = set(app.winfo_children())
        button("OCR／融合画线决策可视化（只读）").invoke()
        assert prefix + "ocr_detection_inspector" in sys.modules
        new = [w for w in app.winfo_children() if w not in previous and isinstance(w, tk.Toplevel)]
        assert len(new) == 1 and "最终决策可视化" in new[0].title()
        new[0].destroy()

        # All illustrated commands retain their full action argument. Stub
        # the actual domain dispatch only, so no OCR/export is executed; the
        # first native button still imports and invokes the real UI facade.
        from picture_capture.ui import illustrated_main_canvas
        old = illustrated_main_canvas.illustrated_main_action
        calls = []
        illustrated_main_canvas.illustrated_main_action = lambda owner, action="open": calls.append((owner, action))
        try:
            app.settings.dictionary_layout_kind = "illustrated"
            assert tools.choose_workspace_section(app, title)
            assert prefix + "illustrated_dictionary_window" not in sys.modules
            actions = [
                ("选择 V", "select"), ("画框 B", "box"), ("显示/隐藏网格", "grid"),
                ("管理辅助线…", "guides"), ("对齐 / 分布…", "align"), ("组合 / 取消组合…", "align"),
                ("撤销", "undo"), ("重做", "redo"), ("主画布文字框编辑 / 校对", "open"),
                ("全页 OCR 检测与文字组归并", "detect"), ("接受本页 OCR 候选", "accept"),
                ("图解词典多语言索引导出", "export"),
            ]
            for label, _ in actions:
                button(label).invoke()
            assert prefix + "illustrated_dictionary_window" in sys.modules
            assert calls == [(app, action) for _, action in actions]
        finally:
            illustrated_main_canvas.illustrated_main_action = old
            app.settings.dictionary_layout_kind = "traditional"

        # Ordinary action opens the authentic project-bound Toplevel, without
        # touching the project's original image or a human-confirmed marker.
        root = home / "dictionary"
        root.mkdir()
        ensure_project_storage(root, __version__)
        page = root / "001.png"
        with Image.new("RGB", (320, 400), "white") as image:
            draw = ImageDraw.Draw(image)
            for y in range(40, 350, 24):
                draw.rectangle((40, y, 220, y + 4), fill="black")
            image.save(page)
        source = hashlib.sha256(page.read_bytes()).hexdigest()
        AppSettings(columns=1, column_width=240, start_y=40, review_network_lookup_enabled=False).to_json(settings_path(root))
        assert write_pdic(pdic_path(page), [Entry("啁𠯩", 40, 100)], 320, (page.stem, "@", "@"))
        app._load_project(root)
        deadline = time.monotonic()+20
        while time.monotonic() < deadline:
            app.update()
            if app.current_page == page and not app._ui_worker_key_active("project-load"):
                break
            time.sleep(.01)
        else:
            raise AssertionError(app.status_var.get())
        assert tools.choose_workspace_section(app, title)
        previous = set(app.winfo_children())
        button("词条版式（双图案）").invoke()
        app.update_idletasks()
        new = [w for w in app.winfo_children() if w not in previous and isinstance(w, tk.Toplevel)]
        assert len(new) == 1 and "词条版式 · 双图案" in new[0].title()
        new[0].destroy()
        row = read_pdic(pdic_path(page))[0]
        assert (row.word, row.x, row.y) == ("啁𠯩", 40, 100)
        assert hashlib.sha256(page.read_bytes()).hexdigest() == source
        assert not errors, errors
    finally:
        app.on_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(_exercise(Path(sys.argv[1])))
