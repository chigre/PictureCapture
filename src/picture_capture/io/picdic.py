from __future__ import annotations

from collections import OrderedDict
from itertools import islice
from pathlib import Path, PureWindowsPath
from typing import Callable
import os
import stat as stat_module
import re
import zipfile
import uuid

from ..persistence.project_storage import qt_root
from ..runtime.environment import case_insensitive_child
from ..runtime.source_file_stamp import source_file_stamp


_LANGUAGE_NAMES = {
    "eng": "English", "en": "English",
    "spa": "Spanish", "es": "Spanish",
    "ita": "Italian", "it": "Italian",
    "fra": "French", "fr": "French",
    "por": "Portuguese", "pt": "Portuguese",
    "deu": "German", "de": "German",
    "chi_sim": "Chinese", "chi_tra": "Chinese", "ch": "Chinese",
}


def _safe_name(value: str) -> str:
    cleaned = re.sub(r"[^0-9A-Za-z._-]+", "_", value.strip())
    return cleaned.strip("._-") or "PictureDictionary"


def _manifest_crop_path(pww_dir: Path, filename: str) -> Path | None:
    """Resolve only a direct PWW image; reject traversal and escaping links."""
    if (
        not filename
        or filename in {".", ".."}
        or "/" in filename
        or chr(92) in filename
        or PureWindowsPath(filename).name != filename
    ):
        return None
    candidate = case_insensitive_child(pww_dir, filename) or (pww_dir / filename)
    if not candidate.is_file():
        return None
    try:
        if candidate.resolve().parent != pww_dir.resolve():
            return None
    except OSError:
        return None
    return candidate


def _language_name(ocr_language: str) -> str:
    first = next((part.strip() for part in ocr_language.split("+") if part.strip()), "eng")
    return _LANGUAGE_NAMES.get(first.casefold(), "English")


class PicDicBuildCancelled(RuntimeError):
    """Raised when a cooperative PicDic build stop is requested."""


def _publication_identity(path: Path):
    try:
        stat = path.lstat()
    except FileNotFoundError:
        return None
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_mode


def _verified_move(source: Path, target: Path, expected) -> None:
    if expected is None or _publication_identity(source) != expected or _publication_identity(target) is not None:
        raise RuntimeError(f"PicDic publication source or destination changed: {source.name}")
    os.replace(source, target)
    if _publication_identity(source) is not None or _publication_identity(target) != expected:
        raise RuntimeError(f"PicDic publication move could not be verified: {target.name}")


def _publish_picdic_pair(pairs) -> None:
    """Verify moves and restore only the previous files owned by this build."""
    records = [(stage, target, backup, _publication_identity(stage),
                _publication_identity(target)) for stage, target, backup in pairs]
    # Refuse directories, special targets, invalid stages or occupied backups
    # before moving either old output. Existing links may be replaced as links.
    for stage, target, backup, new, old in records:
        if new is None or not stat_module.S_ISREG(new[-1]):
            raise RuntimeError(f"PicDic staging file is not a regular file: {stage.name}")
        if old is not None and not (stat_module.S_ISREG(old[-1]) or stat_module.S_ISLNK(old[-1])):
            raise RuntimeError(f"PicDic output is not a regular file or link: {target.name}")
        if _publication_identity(backup) is not None:
            raise RuntimeError(f"PicDic backup already exists: {backup.name}")
    try:
        for stage, target, backup, new, old in records:
            if old is not None:
                _verified_move(target, backup, old)
        for stage, target, backup, new, old in records:
            _verified_move(stage, target, new)
        # Confirm both destinations before deleting either old backup.
        for stage, target, backup, new, old in records:
            if (_publication_identity(stage) is not None
                    or _publication_identity(target) != new
                    or _publication_identity(backup) != old):
                raise RuntimeError("PicDic pair could not be verified")
    except Exception as publication_error:
        rollback_errors = []
        for stage, target, backup, new, old in reversed(records):
            try:
                current = _publication_identity(target)
                saved = _publication_identity(backup)
                if current is not None and current == new and _publication_identity(stage) is None:
                    target.unlink()
                    current = _publication_identity(target)
                if current is None and old is not None and saved == old:
                    _verified_move(backup, target, old)
                if (_publication_identity(target) != old
                        or _publication_identity(backup) is not None):
                    raise RuntimeError(f"PicDic rollback could not be verified: {target.name}")
            except Exception as rollback_error:
                rollback_errors.append(rollback_error)
        if rollback_errors:
            failure = RuntimeError("PicDic publication failed and rollback is unconfirmed; inspect output and backup files")
            failure.publication_error = publication_error
            failure.rollback_errors = tuple(rollback_errors)
            raise failure from publication_error
        raise
    for stage, target, backup, new, old in records:
        if old is not None:
            if _publication_identity(backup) != old:
                raise RuntimeError(f"PicDic backup changed after publication: {backup.name}")
            backup.unlink()


def _picdic_source_stamp(path: Path) -> tuple[int, ...]:
    with path.open("rb") as stream:
        return source_file_stamp(stream)


def _check_picdic_source(path: Path, expected: tuple[int, ...]) -> None:
    if _picdic_source_stamp(path) != expected:
        raise RuntimeError(f"PicDic 来源文件已变化：{path.name}；请重新制作。")


def build_picdic_package(
    root: Path, ocr_language: str = "eng", *, should_stop: Callable[[], bool] | None = None,
) -> tuple[Path, Path, int, int]:
    """Build a GoldenDict/ABBYY DSL picture dictionary from PWW crops.

    The whole-entry crop manifests are treated as the source of truth. Top-of-page
    continuation pieces (``_上页末词条_``) are attached to the previous real
    headword so multi-page entries remain continuous.
    """
    pww_dir = qt_root(root) / "PWW"
    if not pww_dir.is_dir():
        raise RuntimeError("尚未找到项目数据目录中的 PWW；请先执行“词条切图”。")
    manifests = sorted((path for path in pww_dir.iterdir() if path.is_file() and path.suffix.casefold() == ".pwwords"), key=lambda path: path.name.casefold())
    if not manifests:
        raise RuntimeError("项目数据目录的 PWW 中没有 .PWWords 清单；请先执行“词条切图”。")

    def check_stop() -> None:
        if should_stop is not None and should_stop():
            raise PicDicBuildCancelled("PicDic 制作已停止")

    entries: "OrderedDict[str, list[str]]" = OrderedDict()
    last_word = ""
    used_files: dict[str, Path] = {}
    missing: list[str] = []
    manifest_stamps: dict[Path, tuple[int, ...]] = {}
    crop_stamps: dict[str, tuple[int, ...]] = {}
    for manifest in manifests:
        check_stop()
        with manifest.open("rb") as stream:
            stamp = source_file_stamp(stream)
            manifest_text = stream.read().decode("utf-8-sig")
            if source_file_stamp(stream) != stamp:
                raise RuntimeError(f"PicDic 来源文件已变化：{manifest.name}；请重新制作。")
        manifest_stamps[manifest] = stamp
        for raw in manifest_text.splitlines():
            check_stop()
            if not raw.strip():
                continue
            parts = raw.split("|", 3)
            if len(parts) < 4:
                continue
            _page, _index, word, filename = parts
            word = word.strip()
            filename = filename.strip()
            if not filename:
                continue
            if word == "_上页末词条_":
                word = last_word
            if not word:
                continue
            last_word = word
            image_path = _manifest_crop_path(pww_dir, filename)
            if image_path is None:
                missing.append(filename)
                continue
            entries.setdefault(word, []).append(filename)
            if filename not in used_files:
                used_files[filename] = image_path
                crop_stamps[filename] = _picdic_source_stamp(image_path)
            elif used_files[filename] != image_path:
                raise RuntimeError(f"PicDic 图片路径已变化：{filename}；请重新制作。")

    if not entries:
        detail = f"；缺失图片 {len(missing)} 张" if missing else ""
        raise RuntimeError(f"没有可用于 PicDic 的词条切图{detail}。")
    if missing:
        # A partial image set must not replace a previously complete dictionary.
        # Report a bounded sample; retain the old outputs and all crop files.
        examples = "、".join(dict.fromkeys(missing[:5]))
        raise RuntimeError(
            f"PicDic 制作已停止：切图清单中有 {len(missing)} 条图片引用无法解析"
            f"（例如：{examples}）。请重新切图或检查 PWW 文件后再制作。"
        )

    output_dir = qt_root(root) / "PicDic"
    output_dir.mkdir(parents=True, exist_ok=True)
    base = f"PicDic_{_safe_name(root.name)}"
    dsl_path = output_dir / f"{base}.dsl"
    zip_path = output_dir / f"{base}.dsl.files.zip"
    language = _language_name(ocr_language)

    token = uuid.uuid4().hex
    temp_dsl = dsl_path.with_name(f".{dsl_path.name}.{token}.tmp")
    temp_zip = zip_path.with_name(f".{zip_path.name}.{token}.tmp")
    backup_dsl = dsl_path.with_name(f".{dsl_path.name}.{token}.bak")
    backup_zip = zip_path.with_name(f".{zip_path.name}.{token}.bak")
    unique_files = list(used_files)
    try:
        check_stop()
        def dsl_lines():
            yield f'#NAME "{base}"'
            yield f'#INDEX_LANGUAGE "{language}"'
            yield f'#CONTENTS_LANGUAGE "{language}"'
            yield ""
            for word, filenames in entries.items():
                check_stop()
                # Preserve the exact DSL separator and escaping contract.
                yield word.replace("\\", "\\\\")
                for filename in filenames:
                    yield f"    [s]{filename}[/s]"
                yield ""

        with temp_dsl.open("w", encoding="utf-8-sig") as stream:
            lines = dsl_lines()
            first = True
            while chunk := list(islice(lines, 1024)):
                if not first:
                    stream.write("\n")
                stream.write("\n".join(chunk))
                first = False
        with zipfile.ZipFile(temp_zip, "w", compression=zipfile.ZIP_STORED) as archive:
            for filename in unique_files:
                check_stop()
                image_path = used_files[filename]
                if _manifest_crop_path(pww_dir, filename) != image_path:
                    raise RuntimeError(f"PicDic 图片路径已变化：{filename}；请重新制作。")
                _check_picdic_source(image_path, crop_stamps[filename])
                archive.write(image_path, arcname=filename)
                _check_picdic_source(image_path, crop_stamps[filename])
        # Recheck the manifest set and all sources before publishing either
        # output. A change after an earlier ZIP member was written is unsafe.
        current_manifests = {path for path in pww_dir.iterdir()
                             if path.is_file() and path.suffix.casefold() == ".pwwords"}
        if current_manifests != set(manifest_stamps):
            raise RuntimeError("PicDic 切图清单集合已变化；请重新制作。")
        for manifest, stamp in manifest_stamps.items():
            check_stop()
            _check_picdic_source(manifest, stamp)
        for filename, image_path in used_files.items():
            check_stop()
            if _manifest_crop_path(pww_dir, filename) != image_path:
                raise RuntimeError(f"PicDic 图片路径已变化：{filename}；请重新制作。")
            _check_picdic_source(image_path, crop_stamps[filename])
        check_stop()
        _publish_picdic_pair((
            (temp_dsl, dsl_path, backup_dsl),
            (temp_zip, zip_path, backup_zip),
        ))
    finally:
        temp_dsl.unlink(missing_ok=True)
        temp_zip.unlink(missing_ok=True)

    return dsl_path, zip_path, len(entries), len(unique_files)
