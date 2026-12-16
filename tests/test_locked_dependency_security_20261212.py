"""Dependency audit: complete registry versions and fail-closed pagination."""
import runpy
from pathlib import Path

import pytest

audit = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/audit_locked_dependencies.py"))
pairs = audit["locked_registry_pairs"]
collect = audit["collect_findings"]


def test_lock_includes_all_platform_variants_but_not_local_project():
    lock = {"package": [
        {"name": "demo_pkg", "version": "1", "source": {"registry": "https://pypi.org/simple"}},
        {"name": "demo-pkg", "version": "1", "source": {"registry": "https://pypi.org/simple"}},
        {"name": "demo-pkg", "version": "2", "source": {"registry": "https://pypi.org/simple"}},
        {"name": "picture-capture-restored", "version": "0", "source": {"editable": "."}},
    ]}
    assert pairs(lock) == [("demo-pkg", "1"), ("demo-pkg", "2")]


def test_unsupported_source_requires_explicit_review():
    with pytest.raises(ValueError, match="separate audit"):
        pairs({"package": [{"name": "demo", "version": "1", "source": {"git": "url"}}]})


def test_paginated_osv_results_preserve_package_identity():
    calls = []
    def query(queries):
        calls.append(queries)
        if len(calls) == 1:
            return {"results": [{"vulns": [{"id": "A"}], "next_page_token": "next"}, {}]}
        assert queries == [{"package": {"name": "a", "ecosystem": "PyPI"}, "version": "1", "page_token": "next"}]
        return {"results": [{"vulns": [{"id": "B"}]}]}
    assert collect([("a", "1"), ("b", "2")], query) == [
        {"name": "a", "version": "1", "advisory": "A"},
        {"name": "a", "version": "1", "advisory": "B"},
    ]


def test_incomplete_response_is_not_clean():
    with pytest.raises(ValueError, match="Incomplete"):
        collect([("a", "1")], lambda _: {"results": []})


def test_repeated_page_token_is_not_clean():
    with pytest.raises(ValueError, match="pagination"):
        collect([("a", "1")], lambda _: {"results": [{"next_page_token": "same"}]})


@pytest.mark.parametrize("invalid", [{"error": "unavailable"}, {"vulns": None}, {"vulns": "wrong"}])
def test_osv_malformed_row_is_not_clean(invalid):
    with pytest.raises(ValueError, match="Malformed"):
        collect([("a", "1")], lambda _: {"results": [invalid]})


@pytest.mark.parametrize("token", [False, 0, [], {}, 123])
def test_malformed_pagination_token_is_not_clean(token):
    with pytest.raises(ValueError, match="pagination token"):
        collect([("a", "1")], lambda _: {"results": [{"next_page_token": token}]})


def test_report_digest_binds_exact_lock_bytes(tmp_path, monkeypatch):
    import hashlib
    import json
    import sys

    lock = tmp_path / "uv.lock"
    raw = b'[[package]]\nname = "a"\nversion = "1"\nsource = {registry = "https://pypi.org/simple"}\n'
    lock.write_bytes(raw)
    report = tmp_path / "report.json"
    main = audit["main"]
    monkeypatch.setitem(main.__globals__, "collect_findings", lambda pairs: [])
    monkeypatch.setattr(sys, "argv", ["audit", "--lock", str(lock), "--output", str(report)])
    assert main() == 0
    result = json.loads(report.read_text())
    assert result["lock_sha256"] == hashlib.sha256(raw).hexdigest()
    assert result["package_versions_checked"] == 1


@pytest.mark.parametrize("response", [
    None, [], {}, {"error": "unavailable"},
    {"results": [{}], "error": "unavailable"},
    {"results": [{}], "unexpected": True},
])
def test_malformed_osv_envelope_is_not_clean(response):
    with pytest.raises(ValueError, match="Malformed OSV response"):
        collect([("a", "1")], lambda _: response)


def test_malformed_osv_envelope_on_later_page_is_not_clean():
    responses = iter([
        {"results": [{"next_page_token": "next"}]},
        {"results": [{}], "error": "unavailable"},
    ])
    with pytest.raises(ValueError, match="Malformed OSV response"):
        collect([("a", "1")], lambda _: next(responses))


def test_malformed_osv_envelope_reports_error(tmp_path, monkeypatch):
    import json
    import sys

    lock = tmp_path / "uv.lock"
    lock.write_text('[[package]]\nname = "a"\nversion = "1"\nsource = {registry = "https://pypi.org/simple"}\n', encoding="utf-8")
    report = tmp_path / "report.json"
    main = audit["main"]
    monkeypatch.setitem(main.__globals__, "collect_findings", lambda pairs: collect(
        pairs, lambda _: {"results": [{}], "error": "unavailable"},
    ))
    monkeypatch.setattr(sys, "argv", ["audit", "--lock", str(lock), "--output", str(report)])
    assert main() == 2
    result = json.loads(report.read_text())
    assert result["status"] == "error"
    assert "findings" not in result
    assert result["package_versions_checked"] == 1
