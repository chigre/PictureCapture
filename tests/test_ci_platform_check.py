"""Locked OCR profile resolution must cover supported platforms, not hardware."""
from __future__ import annotations

import importlib
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def check(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("ci_platform_check")


@pytest.mark.parametrize(
    ("system", "machine", "extras"),
    [
        ("Windows", "AMD64", ["ocr-cpu", "ocr-gpu-cu129", "ocr-gpu-cu126", "ocr-gpu-cu118"]),
        ("Linux", "x86_64", ["ocr-cpu", "ocr-gpu-cu129", "ocr-gpu-cu126", "ocr-gpu-cu118"]),
        ("Linux", "aarch64", ["ocr-cpu"]),
        ("Darwin", "arm64", ["ocr-cpu"]),
        ("Darwin", "x86_64", []),
    ],
)
def test_all_supported_locked_profiles_are_dry_run(check, monkeypatch, system, machine, extras):
    support = check.platform_support(system, machine)
    monkeypatch.setattr(check, "platform_support", lambda: support)
    commands = []

    def run(command, *, check):
        assert check is False
        commands.append(command)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(check.subprocess, "run", run)
    assert check.main() == 0
    assert commands == [
        ["uv", "sync", "--locked", "--no-dev", "--extra", extra, "--dry-run"]
        for extra in extras
    ]


def test_failed_gpu_profile_fails_platform_gate(check, monkeypatch):
    support = check.platform_support("Windows", "AMD64")
    monkeypatch.setattr(check, "platform_support", lambda: support)
    commands = []

    def run(command, *, check):
        commands.append(command)
        return SimpleNamespace(returncode=7 if "ocr-gpu-cu126" in command else 0)

    monkeypatch.setattr(check.subprocess, "run", run)
    assert check.main() == 7
    assert [command[command.index("--extra") + 1] for command in commands] == [
        "ocr-cpu", "ocr-gpu-cu129", "ocr-gpu-cu126"
    ]
