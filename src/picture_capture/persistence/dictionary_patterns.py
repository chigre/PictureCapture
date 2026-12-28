"""Project-local visual samples for automatic auxiliary and SECTION lines."""
from __future__ import annotations

import json
from pathlib import Path

from ..detection.dictionary_patterns import DEFAULT_THRESHOLD, MAX_SAMPLES, ROLES, validate_pattern
from ..io.formats import write_text_atomic

FILENAME = "picture_capture_dictionary_patterns.json"


def read_patterns(root: Path):
    path = Path(root)/FILENAME
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return [], DEFAULT_THRESHOLD
    if len(raw)>300_000:
        raise ValueError("图案配置文件过大")
    data = json.loads(raw)
    if not isinstance(data,dict) or data.get("version")!=1 or not isinstance(data.get("samples"),list):
        raise ValueError("图案配置格式无效")
    samples = data["samples"]
    threshold = float(data["threshold"])
    if not 0.60<=threshold<=0.99:
        raise ValueError("图案相似度阈值无效")
    for sample in samples:
        validate_pattern(sample)
    if any(sum(s["role"]==r for s in samples)>MAX_SAMPLES for r in ROLES):
        raise ValueError("图案样本过多")
    return samples,threshold


def save_patterns(root: Path,samples,threshold):
    if not 0.60<=float(threshold)<=0.99:
        raise ValueError("相似度应在0.60至0.99之间")
    for sample in samples:
        validate_pattern(sample)
    if any(sum(s["role"]==r for s in samples)>MAX_SAMPLES for r in ROLES):
        raise ValueError("每类最多8个样本")
    write_text_atomic(Path(root)/FILENAME,json.dumps(
        {"version":1,"threshold":float(threshold),"samples":samples},
        ensure_ascii=False,indent=2,allow_nan=False)+"\n")
