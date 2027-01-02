"""The opt-in startup benchmark must isolate profiles and reject output drift."""
import importlib.util
from pathlib import Path

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "benchmark_saved_session_startup.py"
SPEC = importlib.util.spec_from_file_location("startup_benchmark_for_test", SCRIPT)
benchmark = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(benchmark)


def test_child_profile_is_isolated_without_mutating_parent_environment(tmp_path, monkeypatch):
    import os

    monkeypatch.setenv("HOME", "/original-home")
    monkeypatch.setenv("APPDATA", "/original-appdata")
    home, checkout = tmp_path / "home", tmp_path / "checkout"
    env = benchmark._isolated_environment(home, checkout)
    for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
                "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME"):
        assert Path(env[key]).is_relative_to(home)
    assert env["PYTHONPATH"].split(os.pathsep)[0] == str(checkout / "src")
    assert os.environ["HOME"] == "/original-home"
    assert os.environ["APPDATA"] == "/original-appdata"


def test_trial_refuses_unmarked_project_before_application_import(tmp_path, monkeypatch):
    home, project = tmp_path / "home", tmp_path / "project"
    home.mkdir()
    project.mkdir()
    monkeypatch.setenv("HOME", str(home))
    with pytest.raises(ValueError, match="synthetic fixture"):
        benchmark._trial(project, "maximized", 100, tmp_path)
    (project / benchmark.FIXTURE_MARKER).touch()
    with pytest.raises(ValueError, match="isolated trial home"):
        benchmark._trial(project, "maximized", 100, tmp_path)


@pytest.mark.parametrize("changed", ["rows", "crop_sha256", "source_sha256", "main_display_sha256",
                                     "reference_sha256", "view_scale", "viewport"])
def test_comparison_rejects_any_pixel_coordinate_reference_or_geometry_drift(changed):
    first = dict(case="baseline", rows=[("字", 1, 2)], crop_sha256="pixels",
                 source_sha256="source", main_display_sha256="main", reference_sha256="ref", view_scale=0.35,
                 viewport=[900, 600], ready_seconds=1, settled_marker_seconds=2,
                 startup_to_editable_seconds=3, review_from_marker_seconds=1,
                 startup_to_reference_index_seconds=4,
                 review_from_click_to_accepted_input_seconds=1.1, startup_to_accepted_input_seconds=3.1)
    second = {**first, "case": "candidate", "ready_seconds": 0.8}
    assert benchmark._summarize([first, second], "maximized", ("baseline", "candidate"))[
        "exact_output_parity"]
    second[changed] = "mismatch"
    with pytest.raises(RuntimeError, match="Output parity"):
        benchmark._summarize([first, second], "maximized", ("baseline", "candidate"))


def test_explicit_installed_package_root_and_source_fingerprint(tmp_path):
    import os

    installed = tmp_path / "installed"
    package = installed / "picture_capture"
    package.mkdir(parents=True)
    module = package / "__init__.py"
    module.write_text("version = 1", encoding="utf-8")
    env = benchmark._isolated_environment(tmp_path / "home", tmp_path / "checkout", installed)
    assert env["PYTHONPATH"].split(os.pathsep)[0] == str(installed)
    before = benchmark._package_identity(installed, True)
    assert before["kind"] == "installed" and before["root"] == str(installed)
    module.write_text("version = 2", encoding="utf-8")
    assert benchmark._package_identity(installed, True)["python_source_sha256"] != before["python_source_sha256"]


def test_phase_medians_use_all_trials_and_reject_missing_fields():
    first = dict(case="baseline", rows=[("字", 1, 2)], crop_sha256="pixels",
                 source_sha256="source", main_display_sha256="main", reference_sha256="ref", view_scale=0.35,
                 viewport=[900, 600], ready_seconds=1, settled_marker_seconds=2,
                 startup_to_editable_seconds=3, review_from_marker_seconds=1,
                 startup_to_reference_index_seconds=4,
                 review_from_click_to_accepted_input_seconds=1.1, startup_to_accepted_input_seconds=3.1)
    samples = [{**first, "case": label, "phase_seconds": {"application_import": value,
                                                          "process_launch_to_script_entry": value / 10}}
               for label, value in (("baseline", 2), ("candidate", 1), ("baseline", 4), ("candidate", 2))]
    summary = benchmark._summarize(samples, "maximized", ("baseline", "candidate"))
    assert summary["phase_medians_seconds"] == {
        "baseline": {"application_import": 3.0, "process_launch_to_script_entry": pytest.approx(0.3)},
        "candidate": {"application_import": 1.5, "process_launch_to_script_entry": pytest.approx(0.15)},
    }
    samples[-1]["phase_seconds"].pop("application_import")
    with pytest.raises(RuntimeError, match="inconsistent phase timing"):
        benchmark._summarize(samples, "maximized", ("baseline", "candidate"))


def test_process_launch_timestamp_uses_actual_child_clock():
    import subprocess
    import sys
    from time import perf_counter_ns

    launch = perf_counter_ns()
    result = subprocess.run([sys.executable, "-c", "import runpy,sys; print(runpy.run_path(sys.argv[1])['_SCRIPT_ENTRY_NS'])", str(SCRIPT)],
                            capture_output=True, text=True, check=True, timeout=15)
    record = {"script_entry_ns": int(result.stdout.strip()), "phase_seconds": {}}
    benchmark._record_process_launch(record, launch)
    assert 0 < record["phase_seconds"]["process_launch_to_script_entry"] < 15
    assert "script_entry_ns" not in record
    with pytest.raises(RuntimeError, match="invalid child process"):
        benchmark._record_process_launch({"script_entry_ns": launch - 1, "phase_seconds": {}}, launch)


def test_process_latency_includes_launch_and_script_setup_without_double_counting():
    from time import perf_counter_ns
    now = perf_counter_ns()
    sample = {"script_entry_ns": now - 100_000_000,
              "phase_seconds": {"script_entry_to_application_import": 0.04},
              "ready_seconds": 1.0, "settled_marker_seconds": 1.1,
              "startup_to_accepted_input_seconds": 1.6}
    benchmark._record_process_launch(sample, now - 120_000_000)
    assert sample["process_ready_seconds"] == pytest.approx(1.06)
    assert sample["process_settled_marker_seconds"] == pytest.approx(1.16)
    assert sample["process_startup_to_accepted_input_seconds"] == pytest.approx(1.66)
    assert sample["ready_seconds"] == 1.0


def test_stage_profile_restores_functions_and_counts_failures():
    from types import SimpleNamespace
    def original(value):
        if value < 0:
            raise ValueError("injected")
        return value + 1
    owner = SimpleNamespace(operation=original)
    with benchmark._measure_stages([("phase", owner, "operation")]) as stages:
        assert owner.operation(2) == 3
        with pytest.raises(ValueError, match="injected"):
            owner.operation(-1)
        assert len(stages["phase"]) == 2
        assert all(value >= 0 for value in stages["phase"])
    assert owner.operation is original


@pytest.mark.parametrize("mode,expected", [("RGB", 400), ("L", 100), (None, 0)])
def test_seed_pixel_bytes_reports_allocation_not_whole_process_rss(mode, expected):
    from types import SimpleNamespace
    from PIL import Image
    app = SimpleNamespace()
    assert benchmark._seed_pixel_bytes(app) == 0
    if mode is not None:
        with Image.new(mode, (10, 10)) as pixels:
            app._startup_review_seed = (None, None, SimpleNamespace(_image=pixels))
            assert benchmark._seed_pixel_bytes(app) == expected
    else:
        app._startup_review_seed = (None, None, SimpleNamespace(_image=None))
        assert benchmark._seed_pixel_bytes(app) == expected


def test_worker_stage_profile_separates_dispatch_work_and_delivery(monkeypatch):
    clock = [10.0]
    monkeypatch.setattr(benchmark, "perf_counter", lambda: clock[0])
    jobs = []
    class App:
        def _start_ui_worker(self, key, worker, done, error=None, *, wait_on_close=False):
            jobs.append((key, worker, done, error, wait_on_close))
            return 7
    app = App()
    original = App._start_ui_worker
    delivered = []
    def worker():
        clock[0] += 0.25
        return "result"
    def on_done(result):
        delivered.append(result)
        clock[0] += 0.075
        return "committed"
    with benchmark._measure_worker_turns(App, True) as stages:
        assert app._start_ui_worker("review-render-123", worker, on_done, wait_on_close=True) == 7
        clock[0] += 0.1
        result = jobs[0][1]()
        clock[0] += 0.05
        assert jobs[0][2](result) == "committed"
        assert stages == {"review-render.dispatch": [pytest.approx(0.1)],
                          "review-render.work": [pytest.approx(0.25)],
                          "review-render.delivery": [pytest.approx(0.05)],
                          "review-render.callback": [pytest.approx(0.075)]}
        assert delivered == ["result"] and jobs[0][-1]
    assert App._start_ui_worker is original


def test_transparent_indexed_benchmark_fixture_preserves_scan_pixels(tmp_path, monkeypatch):
    from PIL import Image
    from picture_capture.preprocess.page_pixels import normalize_page_rgb
    monkeypatch.setattr(benchmark, "WIDTH", 600)
    monkeypatch.setattr(benchmark, "HEIGHT", 900)
    indexed, rgb = tmp_path / "indexed", tmp_path / "rgb"
    benchmark._fixture(indexed, 1, 5, "P")
    benchmark._fixture(rgb, 1, 5, "RGB")
    with Image.open(indexed / "page-0000.png") as source, Image.open(rgb / "page-0000.png") as expected:
        assert source.mode == "P" and type(source.info["transparency"]) is int
        with normalize_page_rgb(source) as actual:
            assert actual.size == expected.size
            assert actual.tobytes() == expected.tobytes()


def test_multi_opacity_indexed_benchmark_fixture_has_exact_white_composite(tmp_path, monkeypatch):
    from PIL import Image, ImageOps
    from picture_capture.preprocess.page_pixels import normalize_page_rgb
    monkeypatch.setattr(benchmark, "WIDTH", 600)
    monkeypatch.setattr(benchmark, "HEIGHT", 900)
    project = tmp_path / "alpha"
    benchmark._fixture(project, 1, 5, "P-alpha")
    with Image.open(project / "page-0000.png") as source:
        assert source.mode == "P"
        # Pillow releases use either info["transparency"] or an RGBA
        # palette. Verify the decoded alpha at each declared fixture color.
        with ImageOps.exif_transpose(source) as oriented, oriented.convert("RGBA") as overlay:
            assert overlay.getpixel((0, 0)) == (255, 255, 255, 0)
            assert overlay.getpixel((80, 180)) == (25, 25, 25, 128)
            assert overlay.getpixel((400, 180)) == (50, 50, 50, 192)
            with Image.new("RGB", overlay.size, "white") as expected:
                expected.paste(overlay, (0, 0), overlay)
                with normalize_page_rgb(source) as actual:
                    assert actual.size == expected.size and actual.tobytes() == expected.tobytes()
                assert expected.getpixel((0, 0)) == (255, 255, 255)
                assert expected.getpixel((80, 180)) == (140, 140, 140)
                assert expected.getpixel((400, 180)) == (101, 101, 101)


def test_rare_cjk_fixture_uses_supplementary_headwords_in_source_and_reference(tmp_path, monkeypatch):
    from picture_capture.io.formats import pdic_path
    from picture_capture.text.encoding import read_noncomment_text_lines
    monkeypatch.setattr(benchmark, "WIDTH", 600)
    monkeypatch.setattr(benchmark, "HEIGHT", 900)
    project = tmp_path / "rare"
    benchmark._fixture(project, 1, 64, "L", reference_script="rare-cjk")
    words = read_noncomment_text_lines(project / "wordslist.txt")
    assert words == [f"啁𠯩{i:06d}" for i in range(64)]
    # The classification sidecar contains the exact first-page source
    # headword identities; ensure the fixture does not benchmark only a
    # reference list detached from the actual proofreading rows.
    import json
    from picture_capture.proofreading.classification import classification_sidecar_path
    sidecar = classification_sidecar_path(pdic_path(project / "page-0000.png"))
    records = json.loads(sidecar.read_text(encoding="utf-8"))["entries"]
    assert [entry["word"] for entry in records] == words[:32]

def _latency_sample(case="candidate", latency=0.9, mode="maximized"):
    return dict(case=case, mode=mode, rows=[("字", 1, 2)], crop_sha256="pixels",
                source_sha256="source", main_display_sha256="main", reference_sha256="ref",
                view_scale=.35, viewport=[900, 600], ready_seconds=.2,
                settled_marker_seconds=.3, startup_to_editable_seconds=.4,
                review_from_marker_seconds=.1, startup_to_reference_index_seconds=.5,
                review_from_click_to_accepted_input_seconds=.1, startup_to_accepted_input_seconds=.5,
                process_ready_seconds=.3, process_settled_marker_seconds=.4,
                process_startup_to_accepted_input_seconds=latency,
                phase_seconds={"application_import": .1})


def test_actionable_latency_retains_first_outlier_and_inclusive_target():
    import copy
    samples = [_latency_sample(label, latency) for label, latency in (
        ("baseline", 1.2), ("candidate", 1.509), ("candidate", .9), ("baseline", 1.1),
        ("candidate", 1), ("baseline", .8), ("baseline", .9), ("candidate", .8))]
    before = copy.deepcopy(samples)
    report = benchmark._summarize(samples, "maximized", ("baseline", "candidate"),
                                  expected_repeats=4)
    assert report["candidate"]["process_startup_to_accepted_input_seconds"] == pytest.approx(.95)
    assert report["first_fresh_process"]["candidate"]["process_startup_to_accepted_input_seconds"] == 1.509
    assert report["exact_output_parity"]
    assert report["actionable_latency"]["candidate"] == dict(
        samples=4, target_seconds=1.0, within_target=3, over_target=1,
        max_seconds=1.509, min_seconds=.8, first_within_target=False)
    assert samples == before


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -float("inf"), -.1, True, "0.9", None])
@pytest.mark.parametrize("key", ["process_startup_to_accepted_input_seconds", "ready_seconds", "phase_seconds"])
def test_startup_summary_rejects_invalid_timing_values(bad, key):
    row = _latency_sample()
    if key == "phase_seconds":
        row[key]["application_import"] = bad
    else:
        row[key] = bad
    with pytest.raises(RuntimeError, match="invalid startup timing"):
        benchmark._summarize([row], "maximized", ("candidate",))


@pytest.mark.parametrize("n", [1, 4, 19, 20, 99, 100, 101])
def test_startup_summary_observed_quantiles_require_sufficient_samples(n):
    import math
    rows = [_latency_sample(latency=i / 100) for i in range(n)]
    evidence = benchmark._summarize(rows, "maximized", ("candidate",),
                                    expected_repeats=n)["actionable_latency"]["candidate"]
    assert evidence["samples"] == n
    assert evidence["max_seconds"] == (n - 1) / 100
    for percentile, minimum in ((95, 20), (99, 100)):
        key = f"observed_p{percentile}_seconds"
        if n >= minimum:
            assert evidence[key] == (math.ceil(n * percentile / 100) - 1) / 100
        else:
            assert key not in evidence


def test_startup_summary_rejects_incomplete_or_unexpected_trials():
    for samples, labels, repeats in (
        ([], ("candidate",), None),
        ([_latency_sample()], ("baseline", "candidate"), None),
        ([_latency_sample(), _latency_sample("alien")], ("candidate",), None),
        ([_latency_sample(mode="compact")], ("candidate",), None),
        ([_latency_sample()], ("candidate",), 2),
        ([_latency_sample()], ("candidate", "candidate"), None),
    ):
        with pytest.raises(RuntimeError):
            benchmark._summarize(samples, "maximized", labels, expected_repeats=repeats)


def test_startup_summary_without_process_measurement_makes_no_target_claim():
    row = {k: v for k, v in _latency_sample().items() if not k.startswith("process_")}
    assert "actionable_latency" not in benchmark._summarize([row], "maximized", ("candidate",))


def test_startup_summary_rejects_missing_process_or_phase_measurements():
    baseline, candidate = _latency_sample("baseline"), _latency_sample()
    del candidate["process_ready_seconds"]
    with pytest.raises(RuntimeError, match="inconsistent process timing"):
        benchmark._summarize([baseline, candidate], "maximized", ("baseline", "candidate"))
    candidate = _latency_sample()
    candidate["phase_seconds"] = {}
    with pytest.raises(RuntimeError, match="inconsistent phase timing"):
        benchmark._summarize([baseline, candidate], "maximized", ("baseline", "candidate"))


@pytest.mark.parametrize("key", ["appearance_mode", "review_display_sha256", "review_crop_pixels"])
def test_new_theme_witness_drift_or_missing_invalidates_comparison(key):
    first = dict(case="baseline", rows=[("字", 1, 2)], crop_sha256="pixels",
                 source_sha256="source", main_display_sha256="main", reference_sha256="ref",
                 view_scale=0.35, viewport=[900, 600], ready_seconds=1,
                 settled_marker_seconds=2, startup_to_editable_seconds=3,
                 review_from_marker_seconds=1, startup_to_reference_index_seconds=4,
                 review_from_click_to_accepted_input_seconds=1.1, startup_to_accepted_input_seconds=3.1,
                 appearance_mode="dark", review_display_sha256="theme", review_crop_pixels=[20000])
    second = {**first, "case": "candidate"}
    assert benchmark._summarize([first, second], "maximized", ("baseline", "candidate"))["exact_output_parity"]
    second[key] = "changed"
    with pytest.raises(RuntimeError, match="Output parity"):
        benchmark._summarize([first, second], "maximized", ("baseline", "candidate"))
    del second[key]
    with pytest.raises(RuntimeError, match="Output parity"):
        benchmark._summarize([first, second], "maximized", ("baseline", "candidate"))


def test_startup_retention_witness_allows_different_native_widget_reuse():
    baseline, candidate = _latency_sample("baseline"), _latency_sample("candidate")
    baseline.update(main_initial_editor_count=128, main_retained_editor_count=0)
    candidate.update(main_initial_editor_count=128, main_retained_editor_count=128)
    summary = benchmark._summarize([baseline, candidate], "maximized", ("baseline", "candidate"))
    assert summary["exact_output_parity"]
    assert summary["main_editor_retention"] == {
        "baseline": {"initial": 128, "retained": [0]},
        "candidate": {"initial": 128, "retained": [128]},
    }


@pytest.mark.parametrize("bad", [-1, 129, True, None])
def test_startup_rejects_invalid_native_retention_count(bad):
    row = _latency_sample()
    row.update(main_initial_editor_count=128, main_retained_editor_count=bad)
    with pytest.raises(RuntimeError, match="retention"):
        benchmark._summarize([row], "maximized", ("candidate",))



def test_startup_summary_reports_actual_optional_scan_adoption():
    baseline, candidate = _latency_sample("baseline"), _latency_sample("candidate")
    baseline.update(startup_scan_prefetch_attempts=0, startup_scan_prefetch_adoptions=0)
    candidate.update(startup_scan_prefetch_attempts=1, startup_scan_prefetch_adoptions=1)
    summary = benchmark._summarize([baseline, candidate], "maximized", ("baseline", "candidate"))
    assert summary["exact_output_parity"]
    assert summary["startup_scan_prefetch"] == {
        "baseline": {"attempts": [0], "adoptions": [0]},
        "candidate": {"attempts": [1], "adoptions": [1]},
    }


@pytest.mark.parametrize("attempts,adoptions", [(0, 1), (2, 1), (True, 0), (1, -1)])
def test_startup_summary_rejects_invalid_prefetch_witness(attempts, adoptions):
    row = _latency_sample()
    row.update(startup_scan_prefetch_attempts=attempts, startup_scan_prefetch_adoptions=adoptions)
    with pytest.raises(RuntimeError, match="prefetch"):
        benchmark._summarize([row], "maximized", ("candidate",))


def test_baseline_python_keeps_venv_path_and_candidate_interpreter(tmp_path):
    import sys
    from types import SimpleNamespace
    env_python = tmp_path / "baseline-venv" / "bin" / "python"
    env_python.parent.mkdir(parents=True)
    try:
        env_python.symlink_to(sys.executable)
    except (OSError, NotImplementedError):
        env_python.touch()
    args = SimpleNamespace(baseline_python=env_python)
    assert benchmark._trial_python(args, "baseline") == str(env_python.absolute())
    assert benchmark._trial_python(args, "candidate") == sys.executable
    args.baseline_python = tmp_path / "missing"
    with pytest.raises(ValueError, match="missing"):
        benchmark._trial_python(args, "baseline")
    args.baseline_python = None
    assert benchmark._trial_python(args, "baseline") == sys.executable


def test_independent_rgb_source_witness_handles_alpha_and_rejects_drift(tmp_path):
    from PIL import Image
    scan = tmp_path / "indexed.png"
    with Image.new("P", (3, 1)) as im:
        im.putpalette([10, 20, 30, 0, 0, 255, 17, 31, 47])
        im.putdata([0, 1, 2])
        im.save(scan, transparency=bytes([0, 128]))
    with Image.new("RGB", (3, 1)) as expected:
        expected.putdata([(255, 255, 255), (127, 127, 255), (17, 31, 47)])
        assert benchmark._fixture_rgb_witness(scan) == benchmark._image_rgb_witness(expected)
        expected.putpixel((0, 0), (10, 20, 30))
        assert benchmark._fixture_rgb_witness(scan) != benchmark._image_rgb_witness(expected)


def test_shared_parity_still_requires_stable_independent_runtime_witnesses():
    a = {**_latency_sample("baseline"), "source_rgb_sha256": "oracle",
         "runtime": {"pillow": "13.0"}}
    b = {**_latency_sample("candidate"), "source_rgb_sha256": "oracle",
         "runtime": {"pillow": "13.1"}}
    assert benchmark._summarize([a, b], "maximized", ("baseline", "candidate"))["exact_output_parity"]
    with pytest.raises(RuntimeError, match="Output parity"):
        benchmark._summarize([a, {**b, "source_rgb_sha256": "wrong"}], "maximized", ("baseline", "candidate"))
    with pytest.raises(RuntimeError, match="Inconsistent runtime identity"):
        benchmark._summarize([a, b, {**a, "runtime": {"pillow": "13.1"}}],
                             "maximized", ("baseline", "candidate"))


def test_real_trial_command_uses_separate_baseline_runtime_and_oracle(tmp_path, monkeypatch):
    import json
    import sys
    from types import SimpleNamespace
    candidate, baseline = tmp_path / "candidate", tmp_path / "baseline"
    for checkout in (candidate, baseline):
        package = checkout / "src" / "picture_capture"
        package.mkdir(parents=True)
        (package / "__init__.py").touch()
    py = tmp_path / "old-python"
    py.touch()
    calls = []
    def fixture(root, *_):
        from PIL import Image
        root.mkdir()
        with Image.new("RGB", (2, 2), "white") as im:
            im.save(root / "page-0000.png")
    def run(command, **kwargs):
        if command[0] == "git":
            return SimpleNamespace(stdout="", returncode=0)
        label = "baseline" if command[0] == str(py) else "candidate"
        calls.append((label, command[0]))
        assert kwargs["env"]["PYTHONPATH"].split(__import__("os").pathsep)[0] == str(
            (baseline if label == "baseline" else candidate) / "src")
        oracle = command[command.index("--expected-source-rgb") + 1]
        row = {**_latency_sample(label), "source_rgb_sha256": oracle,
               "runtime": {"pillow": "13.0" if label == "baseline" else "13.1"}}
        return SimpleNamespace(returncode=0, stdout=json.dumps(row), stderr="")
    monkeypatch.setattr(benchmark, "_fixture", fixture)
    monkeypatch.setattr(benchmark.subprocess, "run", run)
    monkeypatch.setattr(benchmark, "_record_process_launch", lambda *_: None)
    args = SimpleNamespace(candidate=candidate, baseline=baseline, baseline_python=py,
                           baseline_installed=None, candidate_installed=None, pages=1,
                           reference_words=1, scan_mode="P-alpha", reference_script="basic-cjk",
                           first_page_rows=1, mode=["maximized"], repeats=2,
                           appearance_mode="light", profile_stages=False, profile_theme_only=False)
    report = benchmark._run(args)
    assert calls == [("baseline", str(py)), ("candidate", sys.executable),
                     ("candidate", sys.executable), ("baseline", str(py))]
    assert report["runtime_by_case"] == {"baseline": {"pillow": "13.0"},
                                         "candidate": {"pillow": "13.1"}}
    assert report["comparison_environment"].startswith("separate baseline runtime")
    assert report["summary"]["maximized"]["exact_output_parity"]


def test_alpha_workflow_retains_frozen_source_and_isolates_its_locked_runtime():
    workflow = (SCRIPT.parents[1] / ".github" / "workflows" / "startup-readiness-diagnostic.yml").read_text()
    assert "ref: 66a86ff87904f4e90215104dde45407699cd98c4" in workflow
    install = workflow.split("- name: Install isolated historical alpha baseline runtime", 1)[1].split(
        "- name: Exact-parent startup comparison", 1)[0]
    assert "working-directory: alpha-baseline" in install
    assert "UV_PROJECT_ENVIRONMENT: ${{ github.workspace }}/alpha-baseline/.venv" in install
    assert "uv sync --locked --python 3.13 --group dev --no-install-project" in install
    compare = workflow.split("- name: Exact-parent startup comparison", 1)[1].split("- name:", 1)[0]
    assert "working-directory: candidate" in compare
    assert "uv run --locked --no-sync python scripts/benchmark_saved_session_startup.py" in compare
    assert "--baseline ../alpha-baseline --baseline-python ../alpha-baseline/.venv/bin/python" in compare
    assert "--scan-mode P-alpha --mode maximized --mode compact --repeats 4" in compare
