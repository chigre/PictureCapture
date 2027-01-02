"""Recognize the owning page of a generated crop without globbing its stem."""
from __future__ import annotations

import os
import re
from pathlib import Path


_FAMILIES = ("_WW_", "_SW_", "_PIC_", "_UL_")


def stale_page_crops(folder: Path, page_stem: str, *families: str) -> list[Path]:
    """Match the final crop delimiter, since a scan name can itself contain one.

    List the directory once even when replacing multiple crop families.
    Keep names literal, including any glob metacharacters in a scan's stem.
    """
    stem = os.path.normcase(page_stem)
    tokens = tuple(os.path.normcase(token) for token in _FAMILIES)
    prefixes = tuple(stem + os.path.normcase(family) for family in families)
    matches = []
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                name = os.path.normcase(entry.name)
                if not name.endswith(".png") or not name.startswith(prefixes):
                    continue
                if max(name.rfind(token) for token in tokens) == len(stem):
                    matches.append(folder / entry.name)
    except (FileNotFoundError, NotADirectoryError):
        return []
    return matches


def hidden_crop_target_stem(target: Path, qt: Path) -> str | None:
    """Match a canonical crop, manifest or plan for a dot-prefixed source.

    This is narrower than stale file discovery: exact directory and format
    are required before recovery may touch an otherwise protected dotfile.
    """
    if target.parent.parent != qt or target.parent.resolve() != target.parent:
        return None
    if target.name.startswith((".crop-publish-", ".preprocess-publish-")) and target.name.endswith(
        (".pending.json", ".committed.json"),
    ):
        return None
    pattern = {
        "PSW": r"(?P<stem>\..+?)(?:_SW_(?:[0-9]{3,}|PAGE)\.png|\.PSWords)",
        "PWW": (r"(?P<stem>\..+?)(?:_WW_[0-9]{3,}(?:\((?:P|0-)?[0-9]+\))?\.png|"
                r"_PIC_[0-9]{3,}\.png|\.(?:PWWords|PWWWidths\.json|PPPictures))"),
        "PIC": (r"(?P<stem>\..+?)(?:_PIC_[0-9]{3,}\.png|"
                r"_WW_[0-9]{3,}\(P[0-9]+\)\.png|\.PPPictures)"),
        "PSW_UNLINED": r"(?P<stem>\..+?)(?:_UL_(?:[0-9]{3,}|PAGE)\.png|\.UnlinedLines)",
        "CropPlan": r"(?P<stem>\..+?)\.json",
    }.get(target.parent.name)
    if pattern is None:
        return None
    match = re.fullmatch(pattern, target.name)
    return match["stem"] if match else None
