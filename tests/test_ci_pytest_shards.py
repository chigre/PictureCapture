"""Process-isolated Windows CI retains coverage and failure semantics."""
from pathlib import Path
import subprocess
import sys

import pytest

_RUNNER = Path(__file__).resolve().parents[1] / "scripts" / "ci_pytest_shards.py"


@pytest.mark.parametrize("fail", [False, True])
def test_sharded_execution_runs_all_ids_and_propagates_failures(tmp_path, fail):
    for index in range(3):
        source = (
            "import os\nfrom pathlib import Path\nimport pytest\n\n"
            "@pytest.mark.parametrize('case', [0, 1, 2])\n"
            "def test_payload(case):\n"
            f"    Path(f'{index}-{{case}}').write_text(str(os.getpid()))\n"
            f"    assert not ({fail} and {index} == 0 and case == 0)\n"
        )
        (tmp_path / f"test_module_{index}.py").write_text(source, encoding="utf-8")
    result = subprocess.run([sys.executable, str(_RUNNER)], cwd=tmp_path,
                            capture_output=True, text=True, check=False, timeout=45)
    assert result.returncode == int(fail), result.stdout + result.stderr
    assert "Verified 9 pytest test IDs started exactly once" in result.stdout
    if fail:
        assert "Pytest shard failures (shard, exit code): [(1, 1)]" in result.stderr
    owners = []
    for index in range(3):
        pids = {(tmp_path / f"{index}-{case}").read_text() for case in range(3)}
        assert len(pids) == 1  # No test module split across processes.
        owners.extend(pids)
    assert len(set(owners)) == 3
