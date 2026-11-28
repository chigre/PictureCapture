from __future__ import annotations

"""Filesystem roots and transactional promotion for preprocessing outputs."""

from collections import Counter
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Callable, ContextManager, Iterable
from uuid import uuid4

from PIL import Image

from ..persistence.file_lock import exclusive_file_lock
from ..persistence.file_publication import publish_file_transaction, recover_journal
from ..persistence.project_storage import image_preprocess_output_root
from .export_proof import (
    content_digest, record_export_proof, require_source_digest, verify_export_proof,
)
from .persistence import check_analysis_source_current

if TYPE_CHECKING:
    from ..models import AppSettings
    from .models import OutputCanvasInfo, PreprocessAnalysis


def preview_output_root(project_root: Path) -> Path:
    path = image_preprocess_output_root(project_root) / "previews"
    path.mkdir(parents=True, exist_ok=True)
    return path


def processed_output_root(project_root: Path) -> Path:
    path = image_preprocess_output_root(project_root) / "processed"
    path.mkdir(parents=True, exist_ok=True)
    return path


def preprocess_companion_paths(
    output: Path, pages: Iterable[Path], *, suffix: str,
) -> dict[Path, Path]:
    """Preserve established names and distinguish pages sharing a stem."""
    pages = list(pages)
    stems = Counter(page.stem.casefold() for page in pages)
    return {
        page: (
            output / "by-source" / f"{page.name}{suffix}"
            if stems[page.stem.casefold()] > 1 else output / f"{page.stem}{suffix}"
        )
        for page in pages
    }


def _journal_directory(output_root: Path) -> Path:
    directory = output_root / ".preprocess-publications"
    if not directory.resolve().is_relative_to(output_root.resolve()):
        raise ValueError(f"预处理恢复目录不在输出目录内：{directory}")
    return directory


def _publication_lock(directory: Path) -> ContextManager[None]:
    return exclusive_file_lock(
        directory / "publish.lock",
        busy_message="预处理导出正在由其他进程发布",
    )


def _recover_publications(directory: Path, output_root: Path) -> None:
    for state in ("pending", "committed"):
        for journal in sorted(directory.glob(f".preprocess-publish-*.{state}.json")):
            recover_journal(journal, allowed_root=output_root)


def recover_incomplete_preprocess_publications(project_root: Path) -> None:
    """Repair a previous interrupted export before a project is used."""
    output_root = image_preprocess_output_root(project_root, create=False)
    directory = _journal_directory(output_root)
    # A failed or interrupted promotion can leave original scans outside the
    # root. Do not open an incomplete page list as an ordinary project.
    root = Path(project_root)
    if any((root / name).exists() for name in (
        ".__preprocess_before__.staging", ".__preprocess_working__.staging",
    )):
        with _publication_lock(directory):
            if any((root / name).exists() for name in (
                ".__preprocess_before__.staging", ".__preprocess_working__.staging",
            )):
                raise RuntimeError(
                    f"发现未完成的预处理切换：{root}。请检查暂存目录及原图备份，"
                    "恢复原图后再打开项目；请勿删除暂存目录。"
                )
    if not any(directory.glob(".preprocess-publish-*.json")):
        return
    with _publication_lock(directory):
        _recover_publications(directory, output_root)


def publish_processed_page(
    project_root: Path,
    page: Path,
    analysis: PreprocessAnalysis,
    image_path: Path,
    diagnostic_path: Path,
    *,
    canvas: OutputCanvasInfo,
    settings: AppSettings,
    save_image: Callable,
    save_diagnostic: Callable,
) -> None:
    """Publish the rendered image and its diagnostic as one recoverable page."""
    output_root = image_preprocess_output_root(project_root, create=False)
    directory = _journal_directory(output_root)
    boundary = output_root.resolve()
    for target in (image_path, diagnostic_path):
        if not target.parent.resolve().is_relative_to(boundary):
            raise ValueError(f"预处理导出文件不在输出目录内：{target}")
    token = uuid4().hex
    staged_image = image_path.with_name(f".preprocess-image-{token}{image_path.suffix}")
    staged_diagnostic = diagnostic_path.with_name(f".preprocess-report-{token}.json")
    try:
        source_digest = content_digest(page)
        if analysis._source_digest is None or analysis._source_digest.hex() != source_digest:
            raise OSError("预处理期间源图已变化或分析缺少内容指纹，请重新分析")
        save_image(page, analysis, staged_image, canvas=canvas)
        save_diagnostic(
            page, analysis, staged_diagnostic, output_path=image_path,
            canvas=canvas, settings=settings,
        )
        record_export_proof(staged_diagnostic, page, staged_image, source_digest)
        with _publication_lock(directory):
            _recover_publications(directory, output_root)
            for target in (image_path, diagnostic_path):
                if target.is_symlink() or (target.exists() and not target.is_file()):
                    raise OSError(f"预处理导出目标不是普通文件：{target}")
            # Rendering and diagnostic serialization may take time. Check the
            # source again before replacing either published file.
            check_analysis_source_current(analysis, page)
            require_source_digest(page, source_digest)
            publish_file_transaction(
                [(staged_image, image_path), (staged_diagnostic, diagnostic_path)],
                namespace="preprocess",
                rollback_failure="预处理导出失败，且回滚旧文件时发生错误；已保留隐藏 .bak 恢复副本。",
                journal_directory=directory,
                defer_committed_cleanup=True,
            )
    finally:
        staged_image.unlink(missing_ok=True)
        staged_diagnostic.unlink(missing_ok=True)


def promote_processed_pages(
    project_root: Path,
    pages: Iterable[Path],
    *,
    backup_dirname: str = "__before__",
) -> tuple[Path, tuple[Path, ...]]:
    """Promote only the supplied processed pages to project working images.

    Promotion is intentionally range-based: a dictionary project may preprocess
    its multi-column body pages while leaving covers, tables, appendices or other
    layouts untouched. Original scans accumulate in __before__ across separate
    promotion batches. A filename already present in __before__ is never
    overwritten, which also prevents accidental repeated preprocessing of the
    same page from destroying the first-generation source scan.
    """
    root = Path(project_root).expanduser().resolve()
    page_list = [Path(page).expanduser().resolve() for page in pages]
    if not page_list:
        raise ValueError("所选范围没有可提升为工作图片的页面")
    for page in page_list:
        if page.parent != root:
            raise ValueError(f"工作页面不在项目根目录：{page}")
        if not page.is_file():
            raise FileNotFoundError(page)

    if len(set(page_list)) != len(page_list):
        raise ValueError("所选工作页面重复")
    output_root = image_preprocess_output_root(root, create=False)
    directory = _journal_directory(output_root)
    with _publication_lock(directory):
        _recover_publications(directory, output_root)
        return _promote_verified_pages(root, page_list, backup_dirname=backup_dirname)


def _promote_verified_pages(
    root: Path, page_list: list[Path], *, backup_dirname: str,
) -> tuple[Path, tuple[Path, ...]]:
    processed_root = processed_output_root(root)
    missing = [
        page.name
        for page in page_list
        if not (processed_root / page.name).is_file()
    ]
    if missing:
        sample = "、".join(missing[:8])
        suffix = "…" if len(missing) > 8 else ""
        raise RuntimeError(
            "所选范围的预处理导出不完整；请先对当前所选范围执行"
            "【导出预处理图片】。"
            f"缺少：{sample}{suffix}"
        )

    backup = root / str(backup_dirname or "__before__")
    if backup.exists() and not backup.is_dir():
        raise RuntimeError(f"原图备份路径不是文件夹：{backup}")
    conflicts = [
        page.name for page in page_list if (backup / page.name).exists()
    ]
    if conflicts:
        sample = "、".join(conflicts[:8])
        suffix = "…" if len(conflicts) > 8 else ""
        raise RuntimeError(
            "__before__ 中已存在这些页面的首代原图，不能覆盖："
            f"{sample}{suffix}。这些页面可能已经设为工作图片；"
            "如需重做，请先从原图恢复后再重新预处理。"
        )

    backup_stage = root / ".__preprocess_before__.staging"
    new_stage = root / ".__preprocess_working__.staging"
    if backup_stage.exists() or new_stage.exists():
        raise RuntimeError(
            "发现上次未完成的预处理切换暂存目录；请先检查项目目录后再重试。"
        )

    backup_preexisted = backup.exists()
    moved_originals: list[tuple[Path, Path]] = []
    finalized_backups: list[tuple[Path, Path]] = []
    published: list[Path] = []
    try:
        new_stage.mkdir()
        source_digests: dict[Path, str] = {}

        # Copy + decode-verify every selected processed image before touching any
        # corresponding working image.
        for page in page_list:
            source = processed_root / page.name
            staged = new_stage / page.name
            shutil.copy2(source, staged)
            with Image.open(staged) as opened:
                opened.verify()
            source_digests[page] = verify_export_proof(processed_root.parent / "meta", page, staged)

        # Preflight the entire batch before creating any original backup.
        for page in page_list:
            require_source_digest(page, source_digests[page])
        backup_stage.mkdir()

        # Temporarily remove only the selected originals from the project root.
        for page in page_list:
            stored = backup_stage / page.name
            page.replace(stored)
            moved_originals.append((page, stored))
            require_source_digest(stored, source_digests[page])

        # Publish processed pages under the same filenames. Unselected project
        # pages remain exactly where they are and are not modified.
        for page in page_list:
            staged = new_stage / page.name
            target = root / page.name
            staged.replace(target)
            published.append(target)

        # Merge this batch's originals into the persistent backup folder only
        # after all processed working pages have been published successfully.
        backup.mkdir(exist_ok=True)
        for original, staged_backup in moved_originals:
            final_backup = backup / original.name
            staged_backup.replace(final_backup)
            finalized_backups.append((original, final_backup))

        shutil.rmtree(backup_stage, ignore_errors=True)
        shutil.rmtree(new_stage, ignore_errors=True)
        return backup, tuple(published)
    except Exception as failure:
        # Restore originals atomically over our own published working images.
        # Never unlink a working image before its original is recoverable.
        recovery_failures: list[Path] = []
        finalized = dict(finalized_backups)
        for original, staged_backup in reversed(moved_originals):
            stored = finalized.get(original, staged_backup)
            try:
                if original.exists() and original not in published:
                    raise FileExistsError(original)
                stored.replace(original)
            except OSError:
                recovery_failures.append(stored)

        # An incomplete rollback must retain every surviving original and
        # the staging directory as a marker that blocks subsequent promotion.
        if recovery_failures:
            locations = "、".join(str(path) for path in recovery_failures)
            raise RuntimeError(
                f"预处理切换失败，且原图恢复未完成；请勿删除暂存目录。"
                f"原图恢复位置：{locations}"
            ) from failure

        shutil.rmtree(backup_stage, ignore_errors=True)
        shutil.rmtree(new_stage, ignore_errors=True)
        if not backup_preexisted and backup.exists():
            try:
                if not any(backup.iterdir()):
                    backup.rmdir()
            except OSError:
                pass
        raise
