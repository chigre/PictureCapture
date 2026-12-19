"""Audit only reviewed sources; never silently omit a non-registry dependency."""
from pathlib import Path
import runpy
import tomllib

import pytest

ROOT = Path(__file__).resolve().parents[1]
audit = runpy.run_path(str(ROOT / "scripts/audit_locked_dependencies.py"))
pairs = audit["locked_registry_pairs"]


def package(name, source, version="1.0"):
    return {"name": name, "version": version, "source": source}


def test_current_lock_inventory():
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    result = pairs(lock)
    assert len(result) == len(set(result))
    assert all(name != "picture-capture-restored" for name, _ in result)
    assert any(name == "paddlepaddle" for name, _ in result)
    assert any(name == "paddlepaddle-gpu" for name, _ in result)


def test_reviewed_registry_pairs_normalize_and_deduplicate():
    root = package("picture-capture-restored", {"editable": "."})
    rows = [root, package("A_B", {"registry": "https://pypi.org/simple"}),
            package("a-b", {"registry": "https://pypi.org/simple"})]
    for profile in ("cu118", "cu126", "cu129"):
        rows.append(package("paddlepaddle-gpu", {"registry": f"https://www.paddlepaddle.org.cn/packages/stable/{profile}/"}))
    rows.append(package("paddlepaddle", {"registry": "https://www.paddlepaddle.org.cn/packages/stable/cpu/"}))
    assert pairs({"package": rows}) == [("a-b", "1.0"), ("paddlepaddle", "1.0"), ("paddlepaddle-gpu", "1.0")]


@pytest.mark.parametrize("row", [
    package("unreviewed", {"editable": "."}),
    package("unreviewed", {"directory": "vendor"}),
    package("unreviewed", {"virtual": "."}),
    package("picture-capture-restored", {"editable": "../other"}),
    package("picture-capture-restored", {"editable": ".", "git": "https://example.invalid/repo"}),
    package("sample", {"registry": "https://example.invalid/simple"}),
    package("sample", {"registry": "https://pypi.org/simple", "directory": "vendor"}),
    package("sample", {"registry": "https://www.paddlepaddle.org.cn/packages/stable/cpu/"}),
    package("paddlepaddle", {"registry": "https://www.paddlepaddle.org.cn/packages/stable/cu118/"}),
    package("paddlepaddle-gpu", {"registry": "https://www.paddlepaddle.org.cn/packages/stable/cpu/"}),
    package("sample", {"registry": "http://pypi.org/simple"}),
    package("invalid/name", {"registry": "https://pypi.org/simple"}),
])
def test_unreviewed_source_or_identity_is_rejected(row):
    known = package("known", {"registry": "https://pypi.org/simple"})
    with pytest.raises(ValueError):
        pairs({"package": [known, row]})
