"""Project-local visual samples for automatic auxiliary and SECTION lines."""
from __future__ import annotations

import json
from pathlib import Path

from ..detection.dictionary_patterns import DEFAULT_THRESHOLD, MAX_SAMPLES, ROLES, role_thresholds, validate_pattern
from ..io.formats import write_text_atomic
from .file_lock import exclusive_file_lock

FILENAME = "picture_capture_dictionary_patterns.json"
_UNCHECKED = object()


def _snapshot(path):
    try:
        with path.open("rb") as stream:
            raw = stream.read(300_001)
    except FileNotFoundError:
        if path.is_symlink():
            raise
        return None
    if len(raw)>300_000:
        raise ValueError("图案配置文件过大")
    return raw


def _parse(raw):
    if raw is None:
        return [], DEFAULT_THRESHOLD
    data = json.loads(raw)
    if not isinstance(data,dict) or type(data.get("version")) is not int or data["version"] not in (1,2) or not isinstance(data.get("samples"),list):
        raise ValueError("图案配置格式无效")
    samples = data["samples"]
    threshold = data["threshold"] if data["version"] == 1 else data["thresholds"]
    normalized = role_thresholds(threshold)
    if data["version"] == 1 and isinstance(threshold,dict):
        raise ValueError("invalid v1 threshold")
    if data["version"] == 2 and not isinstance(threshold,dict):
        raise ValueError("invalid v2 thresholds")
    for sample in samples:
        validate_pattern(sample)
    if any(sum(s["role"]==r for s in samples)>MAX_SAMPLES for r in ROLES):
        raise ValueError("图案样本过多")
    return samples, normalized if data["version"] == 2 else normalized["auxiliary"]


def read_patterns(root: Path):
    return _parse(_snapshot(Path(root)/FILENAME))


def save_patterns(root: Path,samples,threshold,*,expected=_UNCHECKED):
    thresholds = role_thresholds(threshold)
    samples = list(samples)
    for sample in samples:
        validate_pattern(sample)
    if any(sum(s["role"]==r for s in samples)>MAX_SAMPLES for r in ROLES):
        raise ValueError("每类最多8个样本")
    # Preserve scalar v1 files for existing callers; explicit independent
    # settings use v2 even if the two chosen values happen to be identical.
    payload = ({"version":2,"thresholds":thresholds,"samples":samples}
               if isinstance(threshold,dict) else
               {"version":1,"threshold":thresholds["auxiliary"],"samples":samples})
    serialized = json.dumps(payload,ensure_ascii=False,indent=2,allow_nan=False)+"\n"
    if len(serialized.encode("utf-8"))>300_000:
        raise ValueError("图案配置文件过大")
    path = Path(root)/FILENAME
    with exclusive_file_lock(path.with_name(".dictionary-patterns.lock"),busy_message="图案配置正在保存",timeout=1.0):
        if expected is not _UNCHECKED and _parse(_snapshot(path)) != expected:
            raise RuntimeError("图案配置已被其他窗口修改，请重新打开")
        write_text_atomic(path,serialized)
        if _parse(_snapshot(path)) != _parse(serialized.encode("utf-8")):
            raise RuntimeError("图案配置写入未确认")
