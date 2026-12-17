"""Recognize the owning page of a generated crop without globbing its stem."""
from __future__ import annotations

import os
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
