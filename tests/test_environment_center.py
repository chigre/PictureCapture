from __future__ import annotations

from pathlib import Path

import pytest

from picture_capture.ui.environment_center import (
    _apt_language_package,
    ocr_installer_path,
    source_checkout_root,
    tesseract_install_plan,
)


def which_from(names: set[str]):
    def fake(name: str):
        return f"/usr/bin/{name}" if name in names else None
    return fake


def test_windows_tesseract_plan_prefers_winget():
    plan = tesseract_install_plan(
        "spa+eng",
        system="Windows",
        which=which_from({"winget"}),
    )
    assert plan.manager == "winget"
    assert plan.commands == ("winget install --id tesseract-ocr.tesseract -e",)
    assert "spa + eng" in plan.note


def test_macos_tesseract_plan_adds_language_formula_when_needed():
    plan = tesseract_install_plan(
        "spa+eng",
        system="Darwin",
        which=which_from({"brew"}),
    )
    assert plan.manager == "Homebrew"
    assert plan.commands == ("brew install tesseract", "brew install tesseract-lang")

    english_only = tesseract_install_plan(
        "eng",
        system="Darwin",
        which=which_from({"brew"}),
    )
    assert english_only.commands == ("brew install tesseract",)


def test_apt_plan_maps_tesseract_language_names():
    assert _apt_language_package("chi_sim") == "tesseract-ocr-chi-sim"
    assert _apt_language_package("jpn_vert") == "tesseract-ocr-jpn-vert"
    plan = tesseract_install_plan(
        "spa+eng",
        system="Linux",
        which=which_from({"apt"}),
    )
    assert plan.manager == "apt"
    assert plan.commands == (
        "sudo apt install tesseract-ocr tesseract-ocr-spa tesseract-ocr-eng",
    )


def test_unknown_linux_manager_does_not_guess_package_names():
    plan = tesseract_install_plan("spa", system="Linux", which=which_from(set()))
    assert plan.commands == ()
    assert "发行版" in plan.note


def test_ocr_installer_path_is_platform_specific(tmp_path: Path):
    win = tmp_path / "install_ocr_windows.bat"
    linux = tmp_path / "install_ocr_linux.sh"
    mac = tmp_path / "install_ocr_macos.command"
    for path in (win, linux, mac):
        path.write_text("", encoding="utf-8")

    assert ocr_installer_path(tmp_path, "Windows") == win
    assert ocr_installer_path(tmp_path, "Linux") == linux
    assert ocr_installer_path(tmp_path, "Darwin") == mac
    assert ocr_installer_path(tmp_path, "Plan9") is None


def test_source_checkout_root_does_not_assume_site_packages_depth(tmp_path: Path):
    root = tmp_path / "Picture Capture $test"
    package = root / "src" / "picture_capture"
    package.mkdir(parents=True)
    (root / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    scripts = root / "scripts"
    scripts.mkdir()
    (scripts / "ocr_setup.py").write_text("", encoding="utf-8")
    module = package / "ui" / "environment_center.py"
    module.parent.mkdir(parents=True)
    module.write_text("", encoding="utf-8")
    assert source_checkout_root(module) == root

    installed = tmp_path / "site-packages" / "picture_capture" / "ui" / "environment_center.py"
    installed.parent.mkdir(parents=True)
    installed.write_text("", encoding="utf-8")
    assert source_checkout_root(installed) is None


def test_linux_installer_command_uses_shell_quoting():
    source = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "picture_capture"
        / "ui"
        / "environment_center.py"
    ).read_text(encoding="utf-8")
    assert "shlex.quote(str(root))" in source
    assert "shlex.quote(script.name)" in source


def test_deferred_inference_status_imports_quality_owner(monkeypatch):
    """Exercise the Tk callback without creating a GUI window or GPU model."""
    from types import SimpleNamespace
    from picture_capture.quality import inference_monitor
    from picture_capture.ui.environment_center import EnvironmentCenterWindow

    displayed = []
    label = SimpleNamespace(configure=lambda **kwargs: displayed.append(kwargs["text"]))
    monkeypatch.setattr(inference_monitor, "recent_model_events", lambda _: [])
    fake = SimpleNamespace(_status_labels={"inference": label})

    EnvironmentCenterWindow._refresh_inference_status(fake)

    assert displayed and "模型初始化" in displayed[0]


def test_deferred_performance_reports_imports_quality_owner(tmp_path, monkeypatch):
    """Opening the report directory must resolve the moved UI owner's parent."""
    from types import SimpleNamespace
    from picture_capture.quality import draw_performance_profile
    from picture_capture.ui import environment_center as env

    monkeypatch.setattr(draw_performance_profile, "_directory", lambda: tmp_path)
    launched = []
    if env.os.name == "nt":
        monkeypatch.setattr(env.os, "startfile", lambda path: launched.append(path))
    else:
        monkeypatch.setattr(env.subprocess, "Popen", lambda argv: launched.append(argv))
    env.EnvironmentCenterWindow._open_draw_performance_reports(SimpleNamespace())

    assert (tmp_path / "reports").is_dir()
    assert launched


@pytest.mark.parametrize(
    "system,manager,language,expected",
    [
        ("Darwin", "brew", "spa+eng", "brew install tesseract-lang"),
        ("Linux", "apt", "chi_sim+eng+eng", "sudo apt install tesseract-ocr-chi-sim tesseract-ocr-eng"),
        ("Linux", "dnf", "spa", None),
        ("Windows", "winget", "eng", None),
    ],
)
def test_language_help_does_not_build_unused_install_plan(monkeypatch, system, manager, language, expected):
    from types import SimpleNamespace
    from picture_capture.ui import environment_center as env

    copied, opened, dialogs = [], [], []

    def unexpected(*args):
        raise AssertionError("language help must not build an unused installation plan")

    monkeypatch.setattr(env, "tesseract_install_plan", unexpected)
    monkeypatch.setattr(env, "resolved_tesseract_language", lambda _: language)
    monkeypatch.setattr(env.platform, "system", lambda: system)
    monkeypatch.setattr(env.shutil, "which", lambda name: name if name == manager else None)
    monkeypatch.setattr(env.messagebox, "askyesno", lambda *args, **kwargs: dialogs.append(args) or True)
    monkeypatch.setattr(env.webbrowser, "open", opened.append)
    window = SimpleNamespace(app=SimpleNamespace(settings=object()), _copy=copied.append)

    env.EnvironmentCenterWindow._show_tesseract_language_help(window)

    assert copied == ([expected] if expected else [])
    assert len(dialogs) == 1
    assert opened == [env.TESSDATA_FAST_URL]
    if expected is None:
        assert language + ".traineddata" in dialogs[0][1]
