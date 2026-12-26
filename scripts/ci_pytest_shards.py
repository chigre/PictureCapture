"""Run the complete pytest suite in three fresh, sequential interpreters.

Used by Windows CI after intermittent Tcl initialization failures appeared in
different modules of the long-lived pytest process. No retries or new skips.
The orchestrator checks every collected node actually started exactly once.
"""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

import pytest

_SHARDS = 3


class Shard:
    def __init__(self, index: int):
        self.index = index
        self.collected: list[str] = []
        self.started: list[str] = []

    @pytest.hookimpl(trylast=True)
    def pytest_collection_modifyitems(self, config, items):
        self.collected = [item.nodeid for item in items]
        keep, deselect = [], []
        offset = 0
        # Preserve test-file lifecycles and relative order within each shard.
        # Assign each whole module by its midpoint in the complete collection.
        owners = {}
        for path, count in Counter(item.path for item in items).items():
            owners[path] = (offset + count // 2) * _SHARDS // len(items)
            offset += count
        for item in items:
            (keep if owners[item.path] == self.index else deselect).append(item)
        if deselect:
            items[:] = keep
            config.hook.pytest_deselected(items=deselect)

    def pytest_runtest_logstart(self, nodeid):
        self.started.append(nodeid)


def _worker(index: int, report: Path) -> int:
    shard = Shard(index)
    code = pytest.main([], plugins=[shard])
    report.write_text(json.dumps({
        "collected": shard.collected, "started": shard.started,
    }), encoding="utf-8")
    return int(code)


def _verify_coverage(reports: list[dict[str, list[str]]]) -> int:
    expected = Counter(reports[0]["collected"])
    if not expected or max(expected.values()) != 1:
        raise ValueError("Full pytest collection is empty or contains duplicate node IDs.")
    if any(Counter(report["collected"]) != expected for report in reports[1:]):
        raise ValueError("Pytest shards did not collect the same complete suite.")
    observed = Counter(node for report in reports for node in report["started"])
    if observed != expected:
        missing = sorted((expected - observed).elements())
        extra = sorted((observed - expected).elements())
        raise ValueError(f"Incomplete pytest execution: missing={len(missing)} {missing[:5]!r}, "
                         f"extra={len(extra)} {extra[:5]!r}.")
    return len(expected)


def _run() -> int:
    script = Path(__file__).resolve()
    failures, reports = [], []
    with TemporaryDirectory(prefix="pc-pytest-shards-") as folder:
        for index in range(_SHARDS):
            report = Path(folder) / f"shard-{index}.json"
            print(f"=== Pytest shard {index + 1}/{_SHARDS} (fresh process) ===", flush=True)
            process = subprocess.run(
                [sys.executable, str(script), "--worker", str(index), str(report)],
                check=False,
            )
            if process.returncode:
                failures.append((index + 1, process.returncode))
            try:
                reports.append(json.loads(report.read_text(encoding="utf-8")))
            except (OSError, ValueError) as exc:
                print(f"Missing/invalid pytest shard {index + 1} report: {exc}", file=sys.stderr)

    if failures:
        print(f"Pytest shard failures (shard, exit code): {failures}", file=sys.stderr)
    if len(reports) != _SHARDS:
        return 1
    try:
        total = _verify_coverage(reports)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"Verified {total} pytest test IDs started exactly once across {_SHARDS} shards.")
    return 1 if failures else 0


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--worker":
        index = int(sys.argv[2])
        if not 0 <= index < _SHARDS:
            raise SystemExit("Invalid pytest shard index.")
        raise SystemExit(_worker(index, Path(sys.argv[3])))
    if len(sys.argv) != 1:
        raise SystemExit("Usage: python scripts/ci_pytest_shards.py")
    raise SystemExit(_run())
