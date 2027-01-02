"""Explicit project configuration import and disable, without PDIC mutation."""
from __future__ import annotations

import json
import math
from pathlib import Path

from ..io.formats import write_text_atomic
from ..persistence.file_lock import exclusive_file_lock
from ..persistence.project_storage import profile_path
from .attribute_pair_layout import validate_attribute_pair_profile
from .attribute_pair_workflow import FILENAME


def config_path(root):
    return profile_path(Path(root)).with_name(FILENAME)


def config_snapshot(root):
    path=config_path(root)
    try:
        with path.open("rb") as stream:
            raw=stream.read(65537)
    except FileNotFoundError:
        if path.is_symlink():
            raise
        return None
    if len(raw)>65536:
        raise ValueError("词条版式配置过大")
    return raw


def validated_import(raw):
    """Accept a V3 bare visual profile or a full opt-in configuration."""
    if len(raw)>65536:
        raise ValueError("词条版式配置过大")
    value=json.loads(raw)
    if not isinstance(value,dict):
        raise ValueError("词条版式配置无效")
    if "samples" in value:
        value={"version":1,"enabled":True,"threshold":.76,"profile":value}
    if (type(value.get("version")) is not int or value["version"]!=1
            or type(value.get("enabled")) is not bool
            or type(value.get("tall_head_recovery",False)) is not bool):
        raise ValueError("词条版式配置无效")
    threshold=value.get("threshold")
    if (isinstance(threshold,bool) or not isinstance(threshold,(int,float))
            or not math.isfinite(threshold) or not .60<=threshold<=.99):
        raise ValueError("词条版式相似度无效")
    validate_attribute_pair_profile(value["profile"])
    return value


def save_config(root, value, *, expected):
    """Publish explicit user choice under a cross-process compare-and-save."""
    path=config_path(root)
    payload=json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+"\n"
    validated_import(payload.encode("utf-8"))
    with exclusive_file_lock(path.with_name(".attribute-pair-config.lock"),
                             busy_message="词条版式配置正在修改",timeout=1.0):
        if config_snapshot(root)!=expected:
            raise RuntimeError("词条版式配置已在其他窗口修改，请重新打开")
        write_text_atomic(path,payload)
