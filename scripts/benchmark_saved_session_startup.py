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
application in each fresh Python process; they exclude fixture creation and
interpreter process spawning. No GPU, real scan, or real-user performance
claim is implied.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
from time import perf_counter
from unittest.mock import patch

MODES = {"maximized": "最大", "compact": "紧凑", "minimal": "极简", "normal": "正常"}
WIDTH, HEIGHT = 3240, 4750
FIXTURE_MARKER = ".pc-synthetic-startup-benchmark"


def _fixture(root: Path, pages: int, reference_words: int) -> None:
    from PIL import Image, ImageDraw
    from picture_capture import __version__
    from picture_capture.io.formats import pdic_path, write_pdic
    from picture_capture.models import AppSettings, Entry
    from picture_capture.persistence.project_storage import ensure_project_storage, settings_path
    from picture_capture.proofreading.classification import SIDECAR_FORMAT, classification_sidecar_path

    root.mkdir()
    first = root / "page-0000.png"
    with Image.new("RGB", (WIDTH, HEIGHT), "white") as image:
        draw = ImageDraw.Draw(image)
        for j in range(32):
            y = 180 + 120 * j
            draw.rectangle((80, y, 250, y + 24), fill=(25, 25, 25))
            draw.rectangle((400, y, 2500, y + 12), fill=(50, 50, 50))
        image.save(first)
    ensure_project_storage(root, __version__)
    AppSettings(
        columns=1, layout_writing_mode="horizontal-tb", layout_columns_policy="fixed",
        manual_x=80, column_width=2600, start_y=100, character_height=26,
        row_padding=5, review_network_lookup_enabled=False,
        wordslist_path="wordslist.txt",
    ).to_json(settings_path(root))
    with (root / "wordslist.txt").open("w", encoding="utf-8", newline="\n") as stream:
        for j in range(reference_words):
            stream.write(f"字典詞{j:06d}\n")
    for i in range(pages):
        stem = f"page-{i:04d}"
        page = first if i == 0 else root / f"{stem}.png"
        if i:
            shutil.copyfile(first, page)
        rows = (
            [Entry(f"字典詞{j:06d}", 80, 180 + 120 * j) for j in range(32)]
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


def _isolated_environment(home: Path, checkout: Path) -> dict[str, str]:
    env = dict(os.environ)
    env.update({
        "HOME": str(home), "USERPROFILE": str(home),
        "APPDATA": str(home / "AppData" / "Roaming"),
        "LOCALAPPDATA": str(home / "AppData" / "Local"),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_DATA_HOME": str(home / ".local" / "share"),
        "XDG_CACHE_HOME": str(home / ".cache"),
        "PYTHONPATH": os.pathsep.join((str(checkout / "src"), str(Path(__file__).resolve().parent))),
        "PYTHONIOENCODING": "utf-8",
    })
    return env


def _trial(project: Path, mode: str, reference_words: int, checkout: Path) -> dict:
    home = Path(os.environ["HOME"]).resolve()
    if (not (project / FIXTURE_MARKER).is_file() or not (home / FIXTURE_MARKER).is_file()
            or project.resolve().parent != home.parent):
        raise ValueError("only a generated synthetic fixture and isolated trial home are permitted")
    start = perf_counter()
    import picture_capture
    from picture_capture.bootstrap.application import build_application
    from gui_project_roundtrip_smoke import _drain_fixture_readers, _pump_until

    if not Path(picture_capture.__file__).resolve().is_relative_to(checkout / "src"):
        raise RuntimeError("benchmark did not import the specified checkout")
    module = build_application()
    session_path = module.PictureCaptureApp._default_session_state_path()
    if not session_path.resolve().is_relative_to(home):
        raise RuntimeError("refusing to write outside the synthetic home")
    session_path.parent.mkdir(parents=True, exist_ok=True)
    session_path.write_text(json.dumps({
        "last_project": str(project), "last_page": "page-0000.png", "last_page_index": 0,
        "image_suffix": ".png", "view_zoom_percent": 35, "workspace_mode": MODES[mode],
        "appearance_mode": "light",
    }, ensure_ascii=False), encoding="utf-8")
    source = project / "page-0000.png"
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    fit_times = []
    fit_name = "fit_page_width" if mode == "maximized" else "fit_page_height"
    fit = getattr(module.PictureCaptureApp, fit_name)

    def measured_fit(app, *args, **kwargs):
        then = perf_counter()
        try:
            return fit(app, *args, **kwargs)
        finally:
            fit_times.append(perf_counter() - then)

    with patch.object(module.PictureCaptureApp, fit_name, measured_fit):
        app = module.PictureCaptureApp()
        try:
            _pump_until(app, lambda: app.current_page == source and app.image is not None
                        and not app._ui_worker_key_active("project-load"),
                        seconds=35, description="automatic session restoration")
            ready = perf_counter()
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
            app.canvas.event_generate("<Button-1>", x=click_x, y=click_y, state=0)
            if len(app.entries) != initial + 1:
                raise RuntimeError("actual marker event did not create one marker")
            marker = perf_counter()
            viewport = [app.canvas.winfo_width(), app.canvas.winfo_height()]
            next(b for b in app.workspace_header_shortcut_buttons if b.cget("text") == "校").invoke()
            review = app.review_window
            _pump_until(app, lambda: bool(review.vars and review.simplified_vars)
                        and len(review.vars) == initial + 1,
                        seconds=35, description="Review editors")
            editable = perf_counter()
            rows = [(v.get(), e.x, e.y) for v, e in zip(review.vars, review._bound_row_entries())]
            if rows != [(e.word, e.x, e.y) for e in app._ordered_entries_reading_order()]:
                raise RuntimeError("Review rows differ from Main source coordinates")
            if not all(e.winfo_exists() and e.cget("state") == "normal" for e in review.editors):
                raise RuntimeError("Review did not create editable controls")
            digest = hashlib.sha256()
            for crop in review._review_display_crops:
                digest.update(str((crop.size, crop.mode)).encode("ascii"))
                digest.update(crop.tobytes())
            _pump_until(app, lambda: len(review.word_keys) == reference_words,
                        seconds=35, description="reference index")
            indexed = perf_counter()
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
            return {
                "mode": mode, "python": sys.version.split()[0],
                "tk": str(app.tk.call("package", "provide", "Tk")),
                "platform": platform.platform(),
                "view_scale": app.view_scale, "viewport": viewport,
                "ready_seconds": ready - start,
                "settled_marker_seconds": marker - start,
                "review_from_marker_seconds": editable - marker,
                "startup_to_editable_seconds": editable - start,
                "startup_to_reference_index_seconds": indexed - start,
                "native_fit_seconds": fit_times,
                "rows": rows, "crop_sha256": digest.hexdigest(), "source_sha256": source_hash,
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


def _summarize(samples: list[dict], mode: str, labels) -> dict:
    reference = samples[0]
    parity_keys = ("rows", "crop_sha256", "source_sha256", "reference_sha256",
                   "view_scale", "viewport")
    if not all(all(r[key] == reference[key] for key in parity_keys) for r in samples):
        raise RuntimeError(f"Output parity failed for {mode}; timing comparison is invalid")
    metrics = ("ready_seconds", "settled_marker_seconds", "startup_to_editable_seconds",
               "review_from_marker_seconds", "startup_to_reference_index_seconds")
    return {"exact_output_parity": True, **{
        label: {key: statistics.median(r[key] for r in samples if r["case"] == label)
                for key in metrics} for label in labels
    }}


def _run(args) -> dict:
    candidate = args.candidate.resolve()
    baseline = args.baseline.resolve() if args.baseline else None
    checkouts = {"candidate": candidate}
    if baseline is not None:
        checkouts = {"baseline": baseline, "candidate": candidate}
    for checkout in checkouts.values():
        if not (checkout / "src" / "picture_capture").is_dir():
            raise ValueError(f"Not a PictureCapture source checkout: {checkout}")
    results = []
    summaries = {}
    with tempfile.TemporaryDirectory(prefix="pc-startup-benchmark-") as directory:
        base = Path(directory)
        fixture = base / "fixture"
        _fixture(fixture, args.pages, args.reference_words)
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
                    result = subprocess.run(
                        [sys.executable, "-P", str(Path(__file__).resolve()), "--trial",
                         str(project), "--checkout", str(checkout), "--mode", mode,
                         "--reference-words", str(args.reference_words)],
                        cwd=home, env=_isolated_environment(home, checkout),
                        capture_output=True, text=True, encoding="utf-8",
                        timeout=150,
                    )
                    if result.returncode:
                        raise RuntimeError(f"{mode} {label} trial failed:\n"
                                           f"{result.stdout[-4000:]}\n{result.stderr[-4000:]}")
                    # Runtime diagnostic prints can precede the final JSON.
                    record = json.loads(result.stdout.strip().splitlines()[-1])
                    record["case"] = label
                    results.append(record)
            samples = [r for r in results if r["mode"] == mode]
            summaries[mode] = _summarize(samples, mode, checkouts)
    return {"synthetic": True, "pages": args.pages, "image_size": [WIDTH, HEIGHT],
            "reference_words": args.reference_words, "repeats_per_case": args.repeats,
            "revisions": {label: _revision(checkout) for label, checkout in checkouts.items()},
            "summary": summaries, "trials": results}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--candidate", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--mode", choices=MODES, action="append")
    parser.add_argument("--pages", type=int, default=1000)
    parser.add_argument("--reference-words", type=int, default=360000)
    parser.add_argument("--repeats", type=int, default=4)
    parser.add_argument("--json", type=Path)
    parser.add_argument("--trial", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--checkout", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.trial is not None:
        print(json.dumps(_trial(args.trial, args.mode[0], args.reference_words, args.checkout),
                         ensure_ascii=True))
        return 0
    args.mode = list(dict.fromkeys(args.mode or ["maximized"]))
    if args.pages < 1 or args.reference_words < 1 or args.repeats < 1:
        parser.error("pages, reference words and repeats must be positive")
    if args.baseline and args.repeats % 2:
        parser.error("comparison repeats must be even for balanced ABBA trials")
    report = _run(args)
    rendered = json.dumps(report, indent=2, ensure_ascii=False)
    if args.json:
        args.json.write_text(rendered + "\n", encoding="utf-8")
    print(json.dumps(report["summary"], indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
