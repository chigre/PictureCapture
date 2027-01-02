"""Reproducible, isolated Tk saved-session startup benchmark.

Run from a checkout with the repository's locked runtime and a real display
(or Xvfb on Linux). Example:

  PYTHONPATH=src python scripts/benchmark_saved_session_startup.py \
    --baseline ../PictureCapture-before --candidate . --mode maximized \
    --repeats 4 --json startup-report.json

The benchmark creates and deletes its own synthetic project and user profile;
it never opens a real project or modifies an existing user's session. Trials
alternate A/B/B/A, use the same input pixels and check marker/crop parity.
Run on an otherwise idle computer. Reported times start before importing the
application in each fresh Python process; they exclude fixture creation,
synthetic session preparation, source hashing and interpreter process spawning.
Separate phase fields measure parent process launch to the first script timestamp
and script setup before application import; they do not include run_windows.bat.
Copying the fixture warms the OS cache, so these are not cold-disk timings.
No GPU, real scan, or real-user performance claim is implied.
"""
from __future__ import annotations

from time import perf_counter, perf_counter_ns

_SCRIPT_ENTRY_NS = perf_counter_ns()

import argparse
from contextlib import closing, ExitStack, contextmanager
from functools import wraps
from threading import Lock
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import weakref
from unittest.mock import patch

MODES = {"maximized": "最大", "compact": "紧凑", "minimal": "极简", "normal": "正常"}
WIDTH, HEIGHT = 3240, 4750
FIXTURE_MARKER = ".pc-synthetic-startup-benchmark"


def _fixture(root: Path, pages: int, reference_words: int, scan_mode: str = "RGB",
             reference_script: str = "basic-cjk", first_page_rows: int = 32) -> None:
    from PIL import Image, ImageDraw
    from picture_capture import __version__
    from picture_capture.io.formats import pdic_path, write_pdic
    from picture_capture.models import AppSettings, Entry
    from picture_capture.persistence.project_storage import ensure_project_storage, settings_path
    from picture_capture.proofreading.classification import SIDECAR_FORMAT, classification_sidecar_path

    prefix = {"basic-cjk": "字典詞", "rare-cjk": "啁𠯩"}[reference_script]
    if not 1 <= first_page_rows <= 128:
        raise ValueError("first-page rows must be 1–128")
    row_step = min(120, (HEIGHT - 360) // first_page_rows)
    root.mkdir()
    first = root / "page-0000.png"
    indexed = scan_mode in {"P", "P-alpha"}
    # The scan contains exactly three declared neutral colors. Construct
    # their palette/indexes directly so a codec's quantizer cannot change
    # the benchmark's input pixels or the transparency assignments.
    with Image.new("P" if indexed else "RGB", (WIDTH, HEIGHT),
                   0 if indexed else "white") as image:
        if indexed:
            image.putpalette([255, 255, 255, 25, 25, 25, 50, 50, 50])
        draw = ImageDraw.Draw(image)
        for j in range(first_page_rows):
            y = 180 + row_step * j
            draw.rectangle((80, y, 250, y + 24), fill=1 if indexed else (25, 25, 25))
            draw.rectangle((400, y, 2500, y + 12), fill=2 if indexed else (50, 50, 50))
        if scan_mode == "RGB-color":
            # A single off-grid saturated mark must invalidate the full
            # source-gray proof, even if almost all pixels are neutral.
            image.putpixel((401, 181), (20, 50, 80))
        if indexed:
            image.save(first, transparency=bytes([0, 128, 192]) if scan_mode == "P-alpha" else 0)
        else:
            with image.convert("RGB" if scan_mode == "RGB-color" else scan_mode) as scan:
                scan.save(first)
    ensure_project_storage(root, __version__)
    AppSettings(
        columns=1, layout_writing_mode="horizontal-tb", layout_columns_policy="fixed",
        manual_x=80, column_width=2600, start_y=100, character_height=26,
        row_padding=5, review_network_lookup_enabled=False,
        wordslist_path="wordslist.txt",
    ).to_json(settings_path(root))
    with (root / "wordslist.txt").open("w", encoding="utf-8", newline="\n") as stream:
        for j in range(reference_words):
            stream.write(f"{prefix}{j:06d}\n")
    for i in range(pages):
        stem = f"page-{i:04d}"
        page = first if i == 0 else root / f"{stem}.png"
        if i:
            shutil.copyfile(first, page)
        rows = (
            [Entry(f"{prefix}{j:06d}", 80, 180 + row_step * j) for j in range(first_page_rows)]
            if i == 0
            else [Entry(f"詞{j}", 20 + 40 * (j % 8), 20 + 40 * j) for j in range(96)]
        )
        path = pdic_path(page)
        write_pdic(path, rows, WIDTH, (stem, "@" if i == 0 else f"page-{i-1:04d}",
                                       "@" if i + 1 == pages else f"page-{i+1:04d}"))
        sidecar = classification_sidecar_path(path)
        sidecar.parent.mkdir(parents=True, exist_ok=True)
        sidecar.write_text(json.dumps({
            "format": SIDECAR_FORMAT, "entries": [
                {"x": e.x, "y": e.y, "word": e.word, "entry_source": "manual",
                 "entry_scale": "regular", "manual_override": False, "detected_head_height": 26}
                for e in rows
            ],
        }, ensure_ascii=False), encoding="utf-8")
    (root / FIXTURE_MARKER).write_text("generated synthetic data only", encoding="utf-8")


def _image_rgb_witness(image) -> str:
    """Hash dimensions, RGB mode and pixels rather than a codec's encoding."""
    if image.mode != "RGB":
        raise RuntimeError("Expected canonical RGB source for startup comparison")
    digest = hashlib.sha256()
    digest.update(str((image.size, image.mode)).encode("ascii"))
    digest.update(image.tobytes())
    return digest.hexdigest()


def _fixture_rgb_witness(path: Path) -> str:
    """Independent white-composite oracle, never the application's decoder."""
    from PIL import Image, ImageOps
    with (Image.open(path) as source, ImageOps.exif_transpose(source) as oriented,
          oriented.convert("RGBA") as rgba, Image.new("RGB", rgba.size, "white") as expected):
        expected.paste(rgba, (0, 0), rgba)
        return _image_rgb_witness(expected)


def _trial_python(args, label: str) -> str:
    """Keep the venv path itself: resolving its symlink loses the environment."""
    if label == "baseline" and args.baseline_python is not None:
        executable = args.baseline_python.absolute()
        if not executable.is_file():
            raise ValueError(f"Baseline Python is missing: {executable}")
        return str(executable)
    return sys.executable


def _isolated_environment(home: Path, checkout: Path, import_root: Path | None = None) -> dict[str, str]:
    env = dict(os.environ)
    env.update({
        "HOME": str(home), "USERPROFILE": str(home),
        "APPDATA": str(home / "AppData" / "Roaming"),
        "LOCALAPPDATA": str(home / "AppData" / "Local"),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_DATA_HOME": str(home / ".local" / "share"),
        "XDG_CACHE_HOME": str(home / ".cache"),
        "PYTHONPATH": os.pathsep.join((str(import_root or checkout / "src"), str(Path(__file__).resolve().parent))),
        "PYTHONIOENCODING": "utf-8",
    })
    return env


@contextmanager
def _measure_stages(targets):
    """Opt-in inclusive timings; stages may overlap, so never sum them."""
    samples = {}
    lock = Lock()
    with ExitStack() as stack:
        for label, owner, name in targets:
            original = getattr(owner, name)
            @wraps(original)
            def measured(*args, _original=original, _label=label, **kwargs):
                started = perf_counter()
                try:
                    return _original(*args, **kwargs)
                finally:
                    elapsed = perf_counter() - started
                    with lock:
                        samples.setdefault(_label, []).append(elapsed)
            stack.enter_context(patch.object(owner, name, measured))
        yield samples


@contextmanager
def _observe_startup_scan_take():
    """Count actual private scan adoptions without retaining their pixels."""
    observed = []
    owner = sys.modules.get("picture_capture.ui.startup_scan_prefetch")
    if owner is None:
        yield observed  # Older comparison trees have no early predecode.
        return
    original = owner.StartupScanPrefetch.take

    @wraps(original)
    def take(*args, **kwargs):
        result = original(*args, **kwargs)
        observed.append(result is not None)
        return result

    with patch.object(owner.StartupScanPrefetch, "take", take):
        yield observed


@contextmanager
def _measure_worker_turns(app_class, enabled):
    """Distinguish worker execution from scheduling and Tk delivery delay."""
    samples = {}
    if not enabled:
        yield samples
        return
    lock = Lock()
    original = app_class._start_ui_worker

    def add(label, seconds):
        with lock:
            samples.setdefault(label, []).append(seconds)

    @wraps(original)
    def start(app, key, worker, on_done, on_error=None, *, wait_on_close=False):
        label = next((prefix for prefix in ("project-load", "page-load", "review-render-",
                      "review-reference-index-") if key.startswith(prefix)), None)
        if label is None:
            return original(app, key, worker, on_done, on_error, wait_on_close=wait_on_close)
        label = label.rstrip("-")
        dispatched = perf_counter()
        finished = None

        def work():
            nonlocal finished
            begun = perf_counter()
            add(label + ".dispatch", begun - dispatched)
            try:
                return worker()
            finally:
                finished = perf_counter()
                add(label + ".work", finished - begun)

        def done(result):
            if finished is not None:
                add(label + ".delivery", perf_counter() - finished)
            # Delivery is queue latency, not the cost of installing a page or
            # painting its first editors. Report both separately.
            begun = perf_counter()
            try:
                return on_done(result)
            finally:
                add(label + ".callback", perf_counter() - begun)

        return original(app, key, work, done, on_error, wait_on_close=wait_on_close)

    with patch.object(app_class, "_start_ui_worker", start):
        yield samples


def _profile_targets(module):
    from picture_capture import models
    from picture_capture.ui import overlay_opacity, workspace_tools, tooltip_bindings
    from picture_capture.project import state_opening
    from picture_capture.profile import settings_model
    from picture_capture.crop import publish
    from picture_capture.ui import project_session_workflow, review_workspace_workflow, review_reference_workflow, review_crop_geometry
    from picture_capture.ui.startup_review_seed import StartupScanCapture, StartupReviewSeed
    from picture_capture.ui import appearance, review_crop_actions
    app = module.PictureCaptureApp
    review = module.ReviewWindow
    return [
        ("project_state_open", state_opening, "open_project_state"),
        ("project_inventory", models, "project_page_images"),
        ("project_settings_snapshot", settings_model, "read_project_settings_snapshot"),
        ("project_words_read", models, "read_noncomment_lines"),
        ("project_source_observation", project_session_workflow, "page_load_source_stamp"),
        ("project_pdic_read", project_session_workflow, "read_observed_pdic"),
        ("project_ppp_read", project_session_workflow, "read_observed_ppp"),
        ("project_section_prepare", project_session_workflow, "prepare_observed_sections"),
        ("project_section_adopt", project_session_workflow, "adopt_observed_sections"),
        ("project_optional_ocr", project_session_workflow, "read_optional_page_ocr"),
        ("project_switch_guard", project_session_workflow, "prepare_project_switch"),
        ("project_words_adopt", project_session_workflow, "adopt_project_words"),
        ("startup_scan_normalization", StartupScanCapture, "normalize"),
        ("main_build_ui", app, "_build_ui"),
        ("main_global_style", app, "_configure_global_appearance"),
        ("main_workspace_style", app, "_configure_main_workspace_styles"),
        ("main_apply_appearance", app, "_apply_current_appearance"),
        ("project_page_rows", project_session_workflow, "_populate_project_page_rows"),
        ("main_compact_page_mirror", workspace_tools, "refresh_compact_page_index"),
        ("project_fill_status", app, "_load_word_fill_status"),
        ("project_session_save", app, "_save_session_state"),
        ("project_layout_restore", app, "_restore_workspace_layout"),
        ("project_row_selection", app, "_set_page_list_selection"),
        ("project_crop_recovery", publish, "recover_incomplete_crop_publications"),
        ("project_scan_decode", project_session_workflow, "decode_observed_page"),
        ("project_display_resize", project_session_workflow, "prepare_page_display"),
        ("startup_seed_gray_proof", StartupScanCapture, "display_gray_proof"),
        ("startup_seed_snapshot", StartupScanCapture, "snapshot"),
        ("startup_seed_consume", StartupReviewSeed, "take"),
        ("project_page_commit", app, "load_page"),
        ("main_redraw", app, "redraw"),
        ("main_entry_overlay", app, "_draw_entry_overlay"),
        ("main_tooltip_bindings", tooltip_bindings, "bind_tooltip_events"),
        ("main_entry_sort", app, "_sort_entries_reading_order"),
        ("main_entry_ocr_restore", app, "_restore_entry_ocr_metadata"),
        ("main_alpha_line_raster", overlay_opacity, "render_supersampled_rgba"),
        ("main_geometry", app, "_get_cached_display_geometry"),
        ("main_display_photo", app, "_get_cached_display_photo"),
        ("main_quick_settings", app, "sync_quick_settings"),
        ("review_source_read", review_workspace_workflow, "_read_crop_source_bytes"),
        ("review_source_verify", review_workspace_workflow, "source_file_digest"),
        ("review_crop_geometry", review_crop_geometry, "_review_crop_context"),
        ("review_tk_rows", review, "render_rows"),
        ("review_tk_crop_photo", review, "_ordinary_review_photo"),
        ("dark_gray_theme", appearance, "_dark_grayscale_display_image"),
        # The Review owner has its own native function alias; profiling the
        # appearance module alone misses these direct proven-gray calls.
        *(([("review_owned_gray_theme", review_crop_actions, "_dark_grayscale_display_image")])
          if hasattr(review_crop_actions, "_dark_grayscale_display_image") else []),
        ("review_initial_layout", review, "_initialize_review_layout_and_rows"),
        ("review_crop_decode", review_workspace_workflow, "normalize_owned_decoder_rgb"),
        ("review_crop_resize", review_workspace_workflow, "resize_review_crop"),
        ("review_compact_crop_finish", review_workspace_workflow, "finish_compact_review_crop"),
        ("review_focus", review, "focus_index"),
        ("review_adjacent_dispatch", review, "_schedule_adjacent_preload"),
        ("reference_index_build", review_reference_workflow, "_build_reference_indices"),
        ("review_auto_simplify", review_workspace_workflow, "automatic_record"),
    ]


def _seed_pixel_bytes(app):
    """Read idle pixel allocation only; not whole-process RSS."""
    cached = vars(app).get("_startup_review_seed")
    pixels = getattr(cached[2], "_image", None) if cached is not None else None
    if pixels is None:
        return 0
    # Pillow RGB uses a four-byte pixel core, L uses one byte.
    return pixels.width * pixels.height * {"RGB": 4, "L": 1}[pixels.mode]


def _trial(project: Path, mode: str, reference_words: int, checkout: Path,
           import_root: Path | None = None, source_hash: str | None = None, *,
           profile_stages: bool = False, appearance_mode: str = "light",
           profile_theme_only: bool = False, expected_source_rgb: str | None = None) -> dict:
    home = Path(os.environ["HOME"]).resolve()
    if (not (project / FIXTURE_MARKER).is_file() or not (home / FIXTURE_MARKER).is_file()
            or project.resolve().parent != home.parent):
        raise ValueError("only a generated synthetic fixture and isolated trial home are permitted")
    if source_hash is None:
        raise ValueError("a parent-computed source digest is required")
    if expected_source_rgb is None:
        raise ValueError("a parent-computed independent RGB source witness is required")
    start = perf_counter()
    script_setup_seconds = start - _SCRIPT_ENTRY_NS / 1e9
    import picture_capture
    from picture_capture.bootstrap.application import build_application
    from gui_project_roundtrip_smoke import _drain_fixture_readers, _pump_until

    package_root = (import_root or checkout / "src").resolve()
    if not Path(picture_capture.__file__).resolve().is_relative_to(package_root):
        raise RuntimeError("benchmark did not import the specified package root")
    module = build_application()
    import_seconds = perf_counter() - start
    session_path = module.PictureCaptureApp._default_session_state_path()
    if not session_path.resolve().is_relative_to(home):
        raise RuntimeError("refusing to write outside the synthetic home")
    preparation_start = perf_counter()
    session_path.parent.mkdir(parents=True, exist_ok=True)
    session_path.write_text(json.dumps({
        "last_project": str(project), "last_page": "page-0000.png", "last_page_index": 0,
        "image_suffix": ".png", "view_zoom_percent": 35, "workspace_mode": MODES[mode],
        "appearance_mode": appearance_mode,
    }, ensure_ascii=False), encoding="utf-8")
    source = project / "page-0000.png"
    # Exclude the artificial session write from launch latency. The parent
    # already hashed the generated source, so do not pre-read it here.
    start += perf_counter() - preparation_start
    fit_times = []
    fit_name = "fit_page_width" if mode == "maximized" else "fit_page_height"
    fit = getattr(module.PictureCaptureApp, fit_name)

    def measured_fit(app, *args, **kwargs):
        then = perf_counter()
        try:
            return fit(app, *args, **kwargs)
        finally:
            fit_times.append(perf_counter() - then)

    targets = _profile_targets(module) if profile_stages or profile_theme_only else []
    if profile_theme_only:
        # Full profiling wraps resampler functions, intentionally disabling
        # the native identity proof. Isolate the painter diagnostic instead.
        targets = [target for target in targets
                   if target[0] in {"review_tk_crop_photo", "review_owned_gray_theme"}]
    with (patch.object(module.PictureCaptureApp, fit_name, measured_fit),
          _measure_stages(targets) as stages,
          _measure_worker_turns(module.PictureCaptureApp, profile_stages) as turns,
          _observe_startup_scan_take() as scan_takes):
        constructor_start = perf_counter()
        app = module.PictureCaptureApp()
        constructor_done = perf_counter()
        try:
            _pump_until(app, lambda: app.current_page == source and app.image is not None
                        and not app._ui_worker_key_active("project-load"),
                        seconds=35, description="automatic session restoration")
            ready = perf_counter()
            seed_bytes_at_ready = _seed_pixel_bytes(app)
            initial = len(app.entries)
            if mode != "normal":
                _pump_until(app, lambda: bool(fit_times), seconds=15, description="preset fit")
            # Use a visible, unoccupied fixture row. The same final geometry
            # must produce identical source coordinates on both revisions.
            click_x = round(app.view_scale * 400)
            click_y = next((round(app.view_scale * y) for y in (1410, 810, 450, 270)
                            if round(app.view_scale * y) < app.canvas.winfo_height()), None)
            if click_y is None or click_x >= app.canvas.winfo_width():
                raise RuntimeError("display is too small for a visible benchmark marker")
            initial_editors = tuple(weakref.ref(widget) for widget, _ in app.entry_editor_bindings)
            marker_dispatch = perf_counter()
            app.canvas.event_generate("<Button-1>", x=click_x, y=click_y, state=0)
            if len(app.entries) != initial + 1:
                raise RuntimeError("actual marker event did not create one marker")
            marker = perf_counter()
            live_editors = {id(widget) for widget, _ in app.entry_editor_bindings}
            retained_editors = sum(ref() is not None and id(ref()) in live_editors
                                   for ref in initial_editors)
            viewport = [app.canvas.winfo_width(), app.canvas.winfo_height()]
            review_click = perf_counter()
            next(b for b in app.workspace_header_shortcut_buttons if b.cget("text") == "校").invoke()
            review = app.review_window
            review_constructed = perf_counter()
            _pump_until(app, lambda: bool(review.vars and review.simplified_vars)
                        and len(review.vars) == initial + 1,
                        seconds=35, description="Review editors")
            editable = perf_counter()
            # Prove real Tk keyboard delivery, not merely widget construction.
            # The first row is a nonempty visible synthetic headword. Restore
            # its original text via the same key path before checking parity.
            editor = review.editors[0]
            original = review.vars[0].get()
            editor.focus_force()
            app.update()
            editor.selection_clear()
            editor.icursor("end")
            editor.event_generate("<KeyPress>", keysym="x")
            editor.event_generate("<KeyRelease>", keysym="x")
            if editor.get() != original + "x" or review.vars[0].get() != original + "x":
                raise RuntimeError("Review did not accept the first Tk keystroke")
            accepted = perf_counter()
            editor.event_generate("<KeyPress>", keysym="BackSpace")
            editor.event_generate("<KeyRelease>", keysym="BackSpace")
            if editor.get() != original or review.vars[0].get() != original:
                raise RuntimeError("Review did not restore the synthetic headword via Tk")
            _pump_until(app, lambda: len(review.word_keys) == reference_words,
                        seconds=35, description="reference index")
            indexed = perf_counter()
            # All pixel/source parity instrumentation is outside the timed
            # intervals, including the installed Tk main-canvas PhotoImage.
            from PIL import ImageTk
            with closing(ImageTk.getimage(app.photo)) as displayed:
                display_digest = hashlib.sha256()
                display_digest.update(str((displayed.size, displayed.mode)).encode("ascii"))
                display_digest.update(displayed.tobytes())
            rows = [(v.get(), e.x, e.y) for v, e in zip(review.vars, review._bound_row_entries())]
            if rows != [(e.word, e.x, e.y) for e in app._ordered_entries_reading_order()]:
                raise RuntimeError("Review rows differ from Main source coordinates")
            if not all(e.winfo_exists() and e.cget("state") == "normal" for e in review.editors):
                raise RuntimeError("Review did not create editable controls")
            digest = hashlib.sha256()
            for crop in review._review_display_crops:
                digest.update(str((crop.size, crop.mode)).encode("ascii"))
                digest.update(crop.tobytes())
            # Verify the actual themed Tk crop images, not only canonical
            # Pillow crops. Keep this readback outside the measured interval.
            if len(review.thumbnails) != len(review._review_display_crops) or len(review.thumbnails) != len(rows):
                raise RuntimeError("Review displayed crop/row cardinality changed")
            review_display_digest = hashlib.sha256()
            for photo in review.thumbnails:
                with closing(ImageTk.getimage(photo)) as displayed:
                    review_display_digest.update(str((displayed.size, displayed.mode)).encode("ascii"))
                    review_display_digest.update(displayed.tobytes())
            reference_digest = hashlib.sha256()
            # Hash outside the timed interval, including stable tie order
            # and exact occurrences rather than just index cardinality.
            for key in review.word_keys:
                reference_digest.update(key.encode("utf-8") + b"\0")
            for key, position in zip(review.sorted_word_keys, review.sorted_word_indices):
                reference_digest.update(key.encode("utf-8") + b"\0")
                reference_digest.update(int(position).to_bytes(8, "little"))
            if len(review.word_exact_index) != len(review.word_exact_indices):
                raise RuntimeError("reference index key sets are inconsistent")
            for key, positions in review.word_exact_indices.items():
                if review.word_exact_index[key] != positions[0]:
                    raise RuntimeError("reference exact first occurrence changed")
                reference_digest.update(key.encode("utf-8") + b"\0")
                reference_digest.update(len(positions).to_bytes(8, "little"))
                for position in positions:
                    reference_digest.update(int(position).to_bytes(8, "little"))
            if hashlib.sha256(source.read_bytes()).hexdigest() != source_hash:
                raise RuntimeError("benchmark source scan was modified")
            # Outside all timed phases; both arms must independently match the
            # same white-composited source, not merely agree with each other.
            canonical_rgb = _image_rgb_witness(app.image)
            if canonical_rgb != expected_source_rgb:
                raise RuntimeError("Independent canonical RGB source parity failed")
            import PIL
            import numpy
            return {
                "source_rgb_sha256": canonical_rgb,
                "runtime": {"executable": sys.executable, "prefix": sys.prefix,
                            "python": sys.version.split()[0], "pillow": PIL.__version__,
                            "numpy": numpy.__version__},
                "mode": mode, "appearance_mode": appearance_mode, "python": sys.version.split()[0],
                "tk": str(app.tk.call("package", "provide", "Tk")),
                "platform": platform.platform(),
                "package_root": str(package_root),
                "view_scale": app.view_scale, "viewport": viewport,
                "startup_scan_prefetch_attempts": len(scan_takes),
                "startup_scan_prefetch_adoptions": sum(scan_takes),
                "main_initial_editor_count": len(initial_editors),
                "main_retained_editor_count": retained_editors,
                "ready_seconds": ready - start,
                "startup_seed_pixel_bytes": seed_bytes_at_ready,
                "settled_marker_seconds": marker - start,
                "review_from_marker_seconds": editable - marker,
                "review_from_click_to_accepted_input_seconds": accepted - review_click,
                "startup_to_accepted_input_seconds": accepted - start,
                "startup_to_editable_seconds": editable - start,
                "startup_to_reference_index_seconds": indexed - start,
                "native_fit_seconds": fit_times,
                **({"inclusive_stage_seconds": {name: list(times) for name, times in {**stages, **turns}.items()}}
                   if profile_stages or profile_theme_only else {}),
                # Disjoint wall-clock intervals, not nested CPU attribution.
                "script_entry_ns": _SCRIPT_ENTRY_NS,
                "phase_seconds": {
                    "script_entry_to_application_import": script_setup_seconds,
                    "application_import": import_seconds,
                    "main_window_constructor": constructor_done - constructor_start,
                    "session_restore_after_constructor": ready - constructor_done,
                    "preset_settle_and_marker_setup": marker_dispatch - ready,
                    "first_marker_event": marker - marker_dispatch,
                    "review_window_invoke": review_constructed - review_click,
                    "review_rows_wait": editable - review_constructed,
                    "review_first_input": accepted - editable,
                    "remaining_reference_wait_and_restore": indexed - accepted,
                },
                "rows": rows, "crop_sha256": digest.hexdigest(), "source_sha256": source_hash,
                "main_display_sha256": display_digest.hexdigest(),
                "review_display_sha256": review_display_digest.hexdigest(),
                "review_crop_pixels": [crop.width * crop.height for crop in review._review_display_crops],
                "reference_sha256": reference_digest.hexdigest(),
            }
        finally:
            app.destroy()
            _drain_fixture_readers()


def _revision(checkout: Path) -> dict:
    try:
        head = subprocess.run(["git", "-C", str(checkout), "rev-parse", "HEAD"],
                              capture_output=True, text=True, check=True, timeout=10).stdout.strip()
        dirty = subprocess.run(["git", "-C", str(checkout), "status", "--porcelain"],
                               capture_output=True, text=True, check=True, timeout=10).stdout
        return {"commit": head, "dirty": bool(dirty.strip())}
    except (OSError, subprocess.SubprocessError):
        return {"commit": None, "dirty": None}


def _package_identity(root: Path, installed: bool) -> dict:
    """Fingerprint executable package sources, independent of checkout labels."""
    digest = hashlib.sha256()
    package = root / "picture_capture"
    for path in sorted(package.rglob("*.py"), key=lambda item: item.relative_to(package).as_posix()):
        digest.update(path.relative_to(package).as_posix().encode("utf-8") + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return {"kind": "installed" if installed else "source", "root": str(root),
            "python_source_sha256": digest.hexdigest()}


def _summarize(samples: list[dict], mode: str, labels, *, expected_repeats=None) -> dict:
    labels = tuple(labels)
    if not samples or not labels or len(set(labels)) != len(labels):
        raise RuntimeError("missing or ambiguous startup trial cases")
    if any(row.get("case") not in labels or row.get("mode", mode) != mode for row in samples):
        raise RuntimeError("unexpected startup trial case or mode")
    grouped = {label: [row for row in samples if row["case"] == label] for label in labels}
    if any(not rows or (expected_repeats is not None and len(rows) != expected_repeats)
           for rows in grouped.values()):
        raise RuntimeError("incomplete startup trial counts")

    def validate_seconds(value):
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            raise RuntimeError("invalid startup timing value")

    reference = samples[0]
    parity_keys = ("rows", "crop_sha256", "source_sha256", "main_display_sha256", "reference_sha256",
                   "view_scale", "viewport")
    # Older stored reports do not contain these new witnesses; fresh trials
    # always produce them. Mixed or mismatched witnesses invalidate comparison.
    for key in ("appearance_mode", "review_display_sha256", "review_crop_pixels", "source_rgb_sha256"):
        if any(key in row for row in samples):
            if not all(key in row for row in samples):
                raise RuntimeError(f"Output parity witness missing for {mode}: {key}")
            parity_keys += (key,)
    if not all(all(r[key] == reference[key] for key in parity_keys) for r in samples):
        raise RuntimeError(f"Output parity failed for {mode}; timing comparison is invalid")
    if any("runtime" in row for row in samples):
        for label, rows in grouped.items():
            if not all("runtime" in row for row in rows) or any(
                    row["runtime"] != rows[0]["runtime"] for row in rows):
                raise RuntimeError(f"Inconsistent runtime identity for {mode} {label}")
    metrics = ("ready_seconds", "settled_marker_seconds", "startup_to_editable_seconds",
               "review_from_marker_seconds", "startup_to_reference_index_seconds",
               "review_from_click_to_accepted_input_seconds", "startup_to_accepted_input_seconds")
    process_metrics = ("process_ready_seconds", "process_settled_marker_seconds",
                       "process_startup_to_accepted_input_seconds")
    if any(any(key in row for key in process_metrics) for row in samples):
        if not all(all(key in row for key in process_metrics) for row in samples):
            raise RuntimeError("inconsistent process timing fields across trials")
        metrics += process_metrics
    for row in samples:
        for key in metrics:
            validate_seconds(row.get(key))
    summary = {"exact_output_parity": True, "first_fresh_process": {
        label: {key: next(r[key] for r in samples if r["case"] == label) for key in metrics}
        for label in labels
    }, **{
        label: {key: statistics.median(r[key] for r in samples if r["case"] == label)
                for key in metrics} for label in labels
    }}
    if "process_startup_to_accepted_input_seconds" in metrics:
        # Preserve observed tail evidence even in small ABBA experiments.
        # Four repeats do not establish a population P95 or P99.
        summary["actionable_latency"] = {}
        for label, rows in grouped.items():
            times = [row["process_startup_to_accepted_input_seconds"] for row in rows]
            ordered = sorted(times)
            within = sum(value <= 1.0 for value in times)
            evidence = {"samples": len(times), "target_seconds": 1.0,
                        "within_target": within, "over_target": len(times) - within,
                        "max_seconds": ordered[-1], "min_seconds": ordered[0],
                        "first_within_target": times[0] <= 1.0}
            for percentile, minimum_samples in ((95, 20), (99, 100)):
                if len(times) >= minimum_samples:
                    evidence[f"observed_p{percentile}_seconds"] = ordered[
                        math.ceil(len(times) * percentile / 100) - 1]
            summary["actionable_latency"][label] = evidence
    prefetch_keys = ("startup_scan_prefetch_attempts", "startup_scan_prefetch_adoptions")
    if any(any(key in row for key in prefetch_keys) for row in samples):
        for row in samples:
            if (not all(type(row.get(key)) is int for key in prefetch_keys)
                    or not 0 <= row["startup_scan_prefetch_adoptions"]
                    <= row["startup_scan_prefetch_attempts"] <= 1):
                raise RuntimeError("invalid startup scan prefetch witness")
        summary["startup_scan_prefetch"] = {
            label: {"attempts": [row[prefetch_keys[0]] for row in rows],
                    "adoptions": [row[prefetch_keys[1]] for row in rows]}
            for label, rows in grouped.items()
        }
    editor_keys = ("main_initial_editor_count", "main_retained_editor_count")
    if any(any(key in row for key in editor_keys) for row in samples):
        for row in samples:
            if (not all(type(row.get(key)) is int for key in editor_keys)
                    or not 0 <= row["main_retained_editor_count"] <= row["main_initial_editor_count"]):
                raise RuntimeError("invalid native main editor retention witness")
        if len({row["main_initial_editor_count"] for row in samples}) != 1:
            raise RuntimeError("initial main editor count differs across trials")
        summary["main_editor_retention"] = {
            label: {"initial": rows[0]["main_initial_editor_count"],
                    "retained": [row["main_retained_editor_count"] for row in rows]}
            for label, rows in grouped.items()
        }
    if all("startup_seed_pixel_bytes" in row for row in samples):
        summary["startup_seed_pixel_bytes"] = {
            label: max(row["startup_seed_pixel_bytes"] for row in samples if row["case"] == label)
            for label in labels
        }
    if any("phase_seconds" in row for row in samples):
        if not all("phase_seconds" in row and row["phase_seconds"].keys() == reference.get("phase_seconds", {}).keys()
                   for row in samples):
            raise RuntimeError("inconsistent phase timing fields across trials")
        for row in samples:
            for value in row["phase_seconds"].values():
                validate_seconds(value)
        summary["phase_medians_seconds"] = {
            label: {
                name: statistics.median(row["phase_seconds"][name] for row in samples
                                        if row["case"] == label)
                for name in reference["phase_seconds"]
            }
            for label in labels
        }
    return summary


def _record_process_launch(record: dict, launch_ns: int) -> None:
    """Attach fresh-process timing using the shared CPython monotonic clock."""
    entry_ns = record.pop("script_entry_ns")
    if not isinstance(entry_ns, int) or not launch_ns <= entry_ns <= perf_counter_ns():
        raise RuntimeError("invalid child process launch timestamp")
    phase = record["phase_seconds"]
    phase["process_launch_to_script_entry"] = (entry_ns - launch_ns) / 1e9
    # Trial clocks omit synthetic session writing. Include launch and script
    # setup in actual actionable latency without including fixture creation.
    overhead = phase["process_launch_to_script_entry"] + phase.get("script_entry_to_application_import", 0)
    for key in ("ready_seconds", "settled_marker_seconds", "startup_to_accepted_input_seconds"):
        if key in record:
            record["process_" + key] = record[key] + overhead


def _run(args) -> dict:
    candidate = args.candidate.resolve()
    baseline = args.baseline.resolve() if args.baseline else None
    checkouts = {"candidate": candidate}
    if baseline is not None:
        checkouts = {"baseline": baseline, "candidate": candidate}
    import_roots = {
        label: (getattr(args, label + "_installed") or checkout / "src").resolve()
        for label, checkout in checkouts.items()
    }
    for root in import_roots.values():
        if not (root / "picture_capture" / "__init__.py").is_file():
            raise ValueError(f"Not a PictureCapture package root: {root}")
    package_identities = {label: _package_identity(root, getattr(args, label + "_installed") is not None)
                          for label, root in import_roots.items()}
    interpreters = {label: _trial_python(args, label) for label in checkouts}
    results = []
    summaries = {}
    with tempfile.TemporaryDirectory(prefix="pc-startup-benchmark-") as directory:
        base = Path(directory)
        fixture = base / "fixture"
        _fixture(fixture, args.pages, args.reference_words, args.scan_mode, args.reference_script, args.first_page_rows)
        source = fixture / "page-0000.png"
        source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
        expected_source_rgb = _fixture_rgb_witness(source)
        for mode in args.mode:
            if baseline is None:
                sequence = ["candidate"] * args.repeats
            else:
                sequence = []
                for i in range(args.repeats // 2):
                    sequence.extend(("baseline", "candidate", "candidate", "baseline")
                                    if i % 2 == 0 else
                                    ("candidate", "baseline", "baseline", "candidate"))
            for label in sequence:
                with tempfile.TemporaryDirectory(prefix="trial-", dir=base) as trial_path:
                    trial = Path(trial_path)
                    home = trial / "home"
                    home.mkdir()
                    (home / FIXTURE_MARKER).write_text("isolated synthetic trial", encoding="utf-8")
                    project = trial / "project"
                    shutil.copytree(fixture, project)
                    checkout = checkouts[label]
                    # Parent process owns all fixture creation and cleanup.
                    env = _isolated_environment(home, checkout, import_roots[label])
                    launch_ns = perf_counter_ns()
                    result = subprocess.run(
                        [interpreters[label], "-P", str(Path(__file__).resolve()), "--trial",
                         str(project), "--checkout", str(checkout), "--mode", mode,
                         "--reference-words", str(args.reference_words),
                         "--import-root", str(import_roots[label]), "--source-hash", source_hash,
                         "--expected-source-rgb", expected_source_rgb,
                         "--appearance-mode", args.appearance_mode,
                         *(["--profile-stages"] if args.profile_stages else []),
                         *(["--profile-theme-only"] if args.profile_theme_only else [])],
                        cwd=home, env=env,
                        capture_output=True, text=True, encoding="utf-8",
                        timeout=150,
                    )
                    if result.returncode:
                        raise RuntimeError(f"{mode} {label} trial failed:\n"
                                           f"{result.stdout[-4000:]}\n{result.stderr[-4000:]}")
                    # Runtime diagnostic prints can precede the final JSON.
                    record = json.loads(result.stdout.strip().splitlines()[-1])
                    if record.get("source_rgb_sha256") != expected_source_rgb or not isinstance(record.get("runtime"), dict):
                        raise RuntimeError(f"{mode} {label} missing independent source/runtime witness")
                    _record_process_launch(record, launch_ns)
                    record["case"] = label
                    results.append(record)
            samples = [r for r in results if r["mode"] == mode]
            summaries[mode] = _summarize(samples, mode, checkouts, expected_repeats=args.repeats)
    runtime_by_case = {}
    for row in results:
        previous = runtime_by_case.setdefault(row["case"], row["runtime"])
        if previous != row["runtime"]:
            raise RuntimeError(f"Inconsistent runtime across modes for {row['case']}")
    # Checkout lock digests are provenance, not proof that an arbitrary
    # supplied interpreter was installed from those bytes; runtime versions
    # above come from the actual timed child processes.
    lock_digests = {
        label: hashlib.sha256((checkout / "uv.lock").read_bytes()).hexdigest()
        if (checkout / "uv.lock").is_file() else None
        for label, checkout in checkouts.items()
    }
    return {"synthetic": True, "filesystem_cache": "fixture copied; not cold-disk",
            "scan_mode": args.scan_mode, "pages": args.pages, "image_size": [WIDTH, HEIGHT],
            "appearance_mode": args.appearance_mode, "first_page_rows": args.first_page_rows,
            "reference_words": args.reference_words, "reference_script": args.reference_script,
            "repeats_per_case": args.repeats,
            "revisions": {label: _revision(checkout) for label, checkout in checkouts.items()},
            "packages": package_identities,
            "comparison_environment": ("separate baseline runtime; end-to-end revision and runtime comparison"
                                       if args.baseline_python else "shared candidate runtime"),
            "runtime_by_case": runtime_by_case,
            "checkout_lock_sha256": lock_digests,
            "expected_source_rgb_sha256": expected_source_rgb,
            "summary": summaries, "trials": results}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--candidate", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--baseline-installed", type=Path, help="installed package root for baseline")
    parser.add_argument("--candidate-installed", type=Path, help="installed package root for candidate")
    parser.add_argument("--baseline-python", type=Path,
                        help="isolated historical Python runtime for baseline only; candidate uses this process")
    parser.add_argument("--scan-mode", choices=["RGB", "RGB-color", "1", "L", "LA", "RGBA", "P", "P-alpha"], default="RGB")
    parser.add_argument("--reference-script", choices=["basic-cjk", "rare-cjk"], default="basic-cjk")
    parser.add_argument("--mode", choices=MODES, action="append")
    parser.add_argument("--appearance-mode", choices=("light", "dark"), default="light")
    parser.add_argument("--first-page-rows", type=int, default=32)
    parser.add_argument("--pages", type=int, default=1000)
    parser.add_argument("--reference-words", type=int, default=360000)
    parser.add_argument("--repeats", type=int, default=4)
    parser.add_argument("--json", type=Path)
    parser.add_argument("--profile-stages", action="store_true", help="separate diagnostic; inclusive timings, not comparable to uninstrumented trials")
    parser.add_argument("--profile-theme-only", action="store_true",
                        help="profile the native Review painter without wrapping its resampler proof")
    parser.add_argument("--trial", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--checkout", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--import-root", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--source-hash", help=argparse.SUPPRESS)
    parser.add_argument("--expected-source-rgb", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.trial is not None:
        print(json.dumps(_trial(args.trial, args.mode[0], args.reference_words, args.checkout,
                                args.import_root, args.source_hash, profile_stages=args.profile_stages,
                                appearance_mode=args.appearance_mode, profile_theme_only=args.profile_theme_only,
                                expected_source_rgb=args.expected_source_rgb),
                         ensure_ascii=True))
        return 0
    args.mode = list(dict.fromkeys(args.mode or ["maximized"]))
    if args.baseline_installed and not args.baseline:
        parser.error("--baseline-installed requires --baseline for revision provenance")
    if args.baseline_python and not args.baseline:
        parser.error("--baseline-python requires --baseline for revision provenance")
    if args.pages < 1 or args.reference_words < 1 or args.repeats < 1:
        parser.error("pages, reference words and repeats must be positive")
    if args.baseline and args.repeats % 2:
        parser.error("comparison repeats must be even for balanced ABBA trials")
    report = _run(args)
    rendered = json.dumps(report, indent=2, ensure_ascii=False)
    if args.json:
        args.json.write_text(rendered + "\n", encoding="utf-8")
    print(json.dumps(report["summary"], indent=2, ensure_ascii=False))
    if args.profile_stages or args.profile_theme_only:
        for trial in report["trials"]:
            print("Inclusive stage diagnostic (not additive):", json.dumps({
                name: {"calls": len(times), "seconds": sum(times)}
                for name, times in trial["inclusive_stage_seconds"].items()
            }, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
