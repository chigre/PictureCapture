from __future__ import annotations

"""Training archive publication with cancellation and atomic final replacement.

Own the v2/v3 shared ZIP publisher. The historical training_export public
module re-exports the very same exception type and callable. Restore their
original module path for third-party pickle compatibility without an import
cycle: their implementations physically live in this import-light package.
"""

from pathlib import Path
from typing import Callable
import json
import stat
import uuid
import zipfile


class TrainingExportCancelled(RuntimeError):
    """Raised when a training-package build is cooperatively stopped."""


def _archive_identity(path: Path) -> tuple[int, ...] | None:
    try:
        stat = path.lstat()
    except FileNotFoundError:
        return None
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def _staging_file_identity(path: Path) -> tuple[int, ...]:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or path.is_junction():
        raise OSError(f"训练标记包源文件不是普通文件：{path.name}")
    # Exclude atime: reading an otherwise unchanged file can update it.
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _staging_files(root: Path, check_stop: Callable[[], None]) -> list[Path]:
    """Inventory regular files without following links or hiding scan errors."""
    files: list[Path] = []
    directories = [root]
    while directories:
        check_stop()
        directory = directories.pop()
        for path in directory.iterdir():
            check_stop()
            info = path.lstat()
            if path.is_junction() or stat.S_ISLNK(info.st_mode):
                raise OSError(f"训练标记包 staging 不允许链接：{path.name}")
            if stat.S_ISDIR(info.st_mode):
                directories.append(path)
            elif stat.S_ISREG(info.st_mode):
                files.append(path)
            else:
                raise OSError(f"训练标记包源文件不是普通文件：{path.name}")
    return sorted(files, key=lambda p: p.as_posix().casefold())


def _validate_training_manifest(archive: zipfile.ZipFile, *, required: bool) -> None:
    """Verify known dataset manifests against the actual archived members."""
    try:
        manifest = json.loads(archive.read("dataset_manifest.json"))
    except KeyError:
        if required:
            raise ValueError("训练标记包缺少 dataset_manifest.json") from None
        return  # The historical API also accepts generic staging directories.
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("训练标记包清单 JSON 无效") from exc
    if not isinstance(manifest, dict) or manifest.get("format") not in (
        "picture-capture-training-v2", "picture-capture-training-v3",
    ):
        return

    def invalid(detail: str) -> None:
        raise ValueError(f"训练标记包清单不完整或不一致：{detail}")

    members = [item.filename for item in archive.infolist() if not item.is_dir()]
    available = set(members)
    if len(available) != len(members):
        invalid("ZIP 中存在重复文件名")
    records = manifest.get("page_records")
    count = manifest.get("page_count")
    if not isinstance(records, list) or type(count) is not int or count != len(records):
        invalid("页面数量与记录不一致")
    contexts = manifest.get("project_context_files")
    if not isinstance(contexts, list):
        invalid("项目上下文列表无效")

    def require_member(ref) -> None:
        if not isinstance(ref, str) or not ref or ref not in available:
            invalid(f"缺少引用文件：{ref!s}")

    for ref in contexts:
        require_member(ref)
    page_names: set[str] = set()
    page_files: set[str] = set()
    total_truth = 0
    for record in records:
        if not isinstance(record, dict):
            invalid("页面记录无效")
        page = record.get("page")
        if not isinstance(page, str) or not page or page in page_names:
            invalid("页面名称为空或重复")
        page_names.add(page)
        fields = ["image", "annotation"]
        if "unified_layout_diagnostic_json" in record:
            fields.append("unified_layout_diagnostic_json")
        for field in fields:
            ref = record.get(field)
            require_member(ref)
            if ref in page_files:
                invalid(f"页面文件被重复引用：{ref}")
            page_files.add(ref)
        truth = record.get("ground_truth_count")
        if type(truth) is not int or truth < 0:
            invalid("页面标注数量无效")
        total_truth += truth
    declared = manifest.get("ground_truth_line_count")
    if type(declared) is not int or declared != total_truth:
        invalid("标注总数与页面记录不一致")


def make_training_zip(
    staging_root: Path,
    zip_path: Path,
    *,
    should_stop: Callable[[], bool] | None = None,
) -> Path:
    """Create the training ZIP off to the side and publish it only when complete."""
    staging_root = Path(staging_root)
    zip_path = Path(zip_path)
    if not staging_root.is_dir():
        raise ValueError("训练标记包 staging 目录不存在或不是目录")
    # Output inside staging can archive the previous ZIP, and a caller may
    # then recursively grow its training package on each export.
    if (zip_path.parent.resolve() / zip_path.name).is_relative_to(staging_root.resolve()):
        raise ValueError("训练标记包输出路径不能位于 staging 目录内")
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    temp_zip = zip_path.with_name(f".{zip_path.name}.{uuid.uuid4().hex}.tmp")

    def check_stop() -> None:
        if should_stop is not None and should_stop():
            raise TrainingExportCancelled("训练标记包导出已停止")

    try:
        temp_zip.unlink(missing_ok=True)
        manifest_expected = (staging_root / "dataset_manifest.json").is_file()
        paths = _staging_files(staging_root, check_stop)
        archived_versions: list[tuple[Path, tuple[int, ...]]] = []
        check_stop()
        with zipfile.ZipFile(
            temp_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6,
        ) as zf:
            for path in paths:
                check_stop()
                before = _staging_file_identity(path)
                relative = path.relative_to(staging_root)
                # PNG/JPEG scans are already compressed. Keep their exact
                # bytes and CRC without spending CPU re-deflating them; JSON
                # diagnostics and every other member retain level-6 DEFLATE.
                compressed_scan = (relative.parts[0] == "images"
                                   and path.suffix.lower() in {".png", ".jpg", ".jpeg"})
                zf.write(path, arcname=relative.as_posix(),
                         compress_type=zipfile.ZIP_STORED if compressed_scan else zipfile.ZIP_DEFLATED)
                if _staging_file_identity(path) != before:
                    raise OSError(f"训练标记包源文件在归档期间发生变化：{path.name}")
                archived_versions.append((path, before))
        check_stop()
        # Read the finished archive, not live staging paths, before publication.
        del zf
        with zipfile.ZipFile(temp_zip, "r") as completed:
            _validate_training_manifest(completed, required=manifest_expected)
        check_stop()
        # A later member may take long enough for an earlier archived file
        # to change. Recheck all archived sources before final publication.
        if set(_staging_files(staging_root, check_stop)) != set(paths):
            raise OSError("训练标记包 staging 文件列表在归档期间发生变化")
        for path, version in archived_versions:
            check_stop()
            if _staging_file_identity(path) != version:
                raise OSError(f"训练标记包源文件在归档后发生变化：{path.name}")
        expected = _archive_identity(temp_zip)
        if expected is None:
            raise RuntimeError("训练标记包临时文件不存在")
        temp_zip.replace(zip_path)
        if _archive_identity(temp_zip) is not None or _archive_identity(zip_path) != expected:
            raise RuntimeError("训练标记包发布无法确认；请检查输出文件")
    except BaseException:
        try:
            temp_zip.unlink(missing_ok=True)
        except OSError:
            # A denied cleanup must not replace the original failure.
            pass
        raise
    return zip_path

# Keep pickled exception / function references valid at their historical public
# names. training_export re-exports these exact objects without a wrapper.
TrainingExportCancelled.__module__ = "picture_capture.training_export"
make_training_zip.__module__ = "picture_capture.training_export"
