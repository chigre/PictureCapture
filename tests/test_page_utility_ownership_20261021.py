"""Issue #562: Lexicon/text and page utility owners are physical and importable."""
from __future__ import annotations

import ast
import importlib
import importlib.util
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parents[1]
ROOT = BASE / "src" / "picture_capture"
OWNERS = {
    "ocr_page_resume": "ocr.page_resume",
    "coordinate_space": "geometry.coordinate_space",
    "layout_transform": "geometry.layout_transform",
    "page_list_helpers": "project.page_list_helpers",
    "page_word_mapping": "proofreading.page_word_mapping",
    "pdic_restore": "proofreading.pdic_restore",
    "auxiliary_crop_partition": "crop.auxiliary_partition",
}

def _retired_relative_root_import(path: Path, item: ast.ImportFrom, retired: str) -> bool:
    if item.level <= 0 or (item.module or "") != retired:
        return False
    try:
        relative_dir = path.parent.relative_to(ROOT)
    except ValueError:
        # Non-package tests/scripts are not authorized to import removed helpers.
        return True
    package_parts = ("picture_capture", *relative_dir.parts)
    if item.level > len(package_parts):
        return True
    target = package_parts[:len(package_parts) - (item.level - 1)] + (retired,)
    return target == ("picture_capture", retired)


@pytest.mark.parametrize("retired, target", sorted(OWNERS.items()))
def test_page_utilities_have_one_canonical_owner(retired: str, target: str) -> None:
    assert not (ROOT / f"{retired}.py").exists()
    assert (ROOT / (target.replace(".", "/") + ".py")).is_file()
    assert importlib.util.find_spec("picture_capture." + retired) is None
    assert importlib.util.find_spec("picture_capture." + target) is not None


def test_no_retired_python_imports_in_source_tests_or_scripts() -> None:
    """One AST walk; retain the distinct lexicon/text and page utility rules."""
    lexical_absolute = {"picture_capture." + old for old in LEXICON_OWNERS}
    for parent in (BASE / "src", BASE / "tests", BASE / "scripts"):
        for path in parent.rglob("*.py"):
            # Lexicon previously scanned only src/picture_capture, tests, scripts.
            lexical_scope = parent != BASE / "src" or ROOT in path.parents
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for item in ast.walk(tree):
                if isinstance(item, ast.Import):
                    assert not any(n.name == "picture_capture." + retired or
                                   n.name.startswith("picture_capture." + retired + ".")
                                   for n in item.names for retired in OWNERS), (path, item.lineno)
                    if lexical_scope:
                        for imported in item.names:
                            assert imported.name not in lexical_absolute, (path, item.lineno, imported.name)
                elif isinstance(item, ast.ImportFrom):
                    mod = item.module or ""
                    assert not any(mod == "picture_capture." + retired or
                                   mod.startswith("picture_capture." + retired + ".") or
                                   _retired_relative_root_import(path, item, retired)
                                   for retired in OWNERS), (path, item.lineno)
                    if mod in ("", "picture_capture"):
                        assert not any(n.name in OWNERS for n in item.names), (path, item.lineno)
                        if lexical_scope:
                            for imported in item.names:
                                assert imported.name not in LEXICON_OWNERS, (path, item.lineno, imported.name)
                    if lexical_scope:
                        if mod in LEXICON_OWNERS:
                            # Same-package relative imports remain canonical.
                            assert (path.parent == ROOT / "lexicon" and item.level == 1
                                    and mod in {"reference_index", "cc_cedict"}), (path, item.lineno, mod)
                        assert mod not in lexical_absolute, (path, item.lineno, mod)


def test_preserve_high_risk_root_entrypoints() -> None:
    assert (ROOT / "app.py").is_file()
    assert not (ROOT / "processing_core.py").exists()
    assert (ROOT / "processing_core" / "__init__.py").is_file()
    assert importlib.util.find_spec("picture_capture.processing_core") is not None


def test_layout_rows_cache_is_physically_owned_by_layout_package() -> None:
    assert not (ROOT / "layout_rows_cache.py").exists()
    assert (ROOT / "layout" / "rows_cache.py").is_file()
    assert importlib.util.find_spec("picture_capture.layout_rows_cache") is None
    assert importlib.util.find_spec("picture_capture.layout.rows_cache") is not None


def test_storage_root_entrypoints_have_physical_persistence_owners() -> None:
    for name in ("project_storage", "page_sections"):
        assert not (ROOT / (name + ".py")).exists()
        assert (ROOT / "persistence" / (name + ".py")).is_file()
        assert importlib.util.find_spec("picture_capture." + name) is None
        assert importlib.util.find_spec("picture_capture.persistence." + name) is not None


LEXICON_OWNERS = {
    "cc_cedict": "lexicon/cc_cedict.py",
    "chinese_simplify": "lexicon/chinese_simplify.py",
    "collation": "lexicon/collation.py",
    "network_lookup": "lexicon/network_lookup.py",
    "latin_glued_pos_headwords": "lexicon/latin_glued_pos_headwords.py",
    "reference_index": "lexicon/reference_index.py",
    "text_encoding": "text/encoding.py"
}


@pytest.mark.parametrize("former, current", sorted(LEXICON_OWNERS.items()))
def test_no_root_shim_and_canonical_owner(former: str, current: str) -> None:
    assert not (ROOT / (former + ".py")).exists()
    assert (ROOT / current).is_file()
    assert importlib.util.find_spec("picture_capture." + former) is None
    module = "picture_capture." + current.removesuffix(".py").replace("/", ".")
    assert importlib.util.find_spec(module) is not None


def test_package_initializers_do_not_start_network_or_ocr() -> None:
    for package in ("lexicon", "text"):
        init = (ROOT / package / "__init__.py").read_text(encoding="utf-8")
        assert "from . import" not in init
        assert "urlopen(" not in init
        assert "PaddleOCR(" not in init


def test_lexical_public_helpers_resolve_without_legacy_root_imports() -> None:
    reference = importlib.import_module("picture_capture.lexicon.reference_index")
    collation = importlib.import_module("picture_capture.lexicon.collation")
    text = importlib.import_module("picture_capture.text.encoding")
    assert callable(reference.contains_cjk)
    assert callable(collation.collation_key)
    assert callable(text.decode_text_bytes)
