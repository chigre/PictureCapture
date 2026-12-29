"""Explicit project-local attribute-pair ordinary drawing.

No implicit auto-selection. Existing PDIC files are never replaced. A page
with unresolved separator proposals is review-only, not a partial success.
"""
from __future__ import annotations

from dataclasses import asdict
from contextlib import nullcontext
from copy import deepcopy
import json
import math
import os
from pathlib import Path
import tempfile

from ..models import Entry
from ..persistence.project_storage import (
    profile_path, note_page_artifact_edit, page_sections_path_for_image,
    page_sections_read_path_for_image,
)
from ..persistence.file_lock import exclusive_file_lock
from .attribute_pair_layout import (
    capture_attribute_pair_profile, match_attribute_pair_layout, refine_attribute_pair_separators,
    validate_attribute_pair_profile,
)

FILENAME = "attribute_pair_profile.json"


def read_attribute_pair_config(root):
    path = profile_path(Path(root)).with_name(FILENAME)
    try:
        with path.open("rb") as stream:
            raw = stream.read(65537)
    except FileNotFoundError:
        if path.is_symlink():
            raise
        return None
    if len(raw)>65536:
        raise ValueError("词条版式配置过大")
    value = json.loads(raw)
    if not isinstance(value,dict) or type(value.get("version")) is not int or value["version"]!=1 or type(value.get("enabled")) is not bool:
        raise ValueError("词条版式配置无效")
    if not value["enabled"]:
        return None
    threshold = value["threshold"]
    if isinstance(threshold,bool) or not isinstance(threshold,(int,float)) or not math.isfinite(threshold) or not .60<=threshold<=.99:
        raise ValueError("词条版式相似度无效")
    if type(value.get("tall_head_recovery",False)) is not bool:
        raise ValueError("超高词头精修选项无效")
    validate_attribute_pair_profile(value["profile"])
    return value


def attribute_pair_geometry(image, settings, *, core, page_index=0):
    """Share the exact live lane geometry between sample capture and drawing."""
    effective = core.effective_page_settings(settings,image.size,page_index)
    if (effective.layout_transform!="identity"
            or effective.layout_columns_policy!="fixed"
            or effective.layout_writing_mode!="horizontal-tb"
            or effective.layout_text_direction!="ltr"
            or effective.follow_column_deformation
            or effective.layout_mask_illustrations):
        raise ValueError("双图案词条版式暂仅支持固定直栏、横排及未启用插图掩膜的项目")
    geometry = core.derive_geometry(image,effective)
    starts=list(geometry.column_starts)
    widths=[min(int(effective.column_width),int(w)) for w in geometry.column_widths]
    if (not starts or len(starts)!=len(widths) or
            any(w<=0 or x<0 or x+w>image.width for x,w in zip(starts,widths)) or
            any(x+w>nx for x,w,nx in zip(starts,widths,starts[1:]))):
        raise ValueError("双图案词条分栏无效")
    return effective, geometry, starts, widths


def capture_page_attribute_profile(image, settings, *, core, page_index,
                                   first_box, second_box, anchor):
    """Create an unsaved sample from two real glyphs in one live lane."""
    _, geometry, starts, widths = attribute_pair_geometry(
        image, settings, core=core, page_index=page_index)
    return capture_attribute_profile_in_lanes(
        image, starts, widths, geometry.top, geometry.bottom,
        first_box=first_box, second_box=second_box, anchor=anchor)


def capture_attribute_profile_in_lanes(image, starts, widths, top, bottom, *,
                                       first_box, second_box, anchor):
    x, y = anchor
    if not top <= y < bottom:
        raise ValueError("起始线应位于当前页正文范围")
    lanes = [(left, width) for left,width in zip(starts,widths)
             if left <= x < left+width
             and all(left <= box[0] < box[2] <= left+width
                     and top <= box[1] < box[3] <= bottom
                     for box in (first_box,second_box))]
    if len(lanes)!=1:
        raise ValueError("两个图案和起始线必须位于同一正文栏")
    left,width = lanes[0]
    return capture_attribute_pair_profile(image,lane_left=left,lane_width=width,
        anchor_y=y,first_box=first_box,second_box=second_box)


def propose_attribute_pair_entries(image, settings, config, *, core,
                                   page_index=0, sections=None):
    """Use live fixed-column Profile geometry and ordinary exclusion rules."""
    effective,geometry,starts,widths=attribute_pair_geometry(
        image,settings,core=core,page_index=page_index)
    hits=match_attribute_pair_layout(
        image,starts,widths,config["profile"],threshold=config["threshold"],
        bottom=int(geometry.bottom),
    )
    proposals=refine_attribute_pair_separators(
        image,hits,widths,config["profile"],
        allow_tall_head_recovery=config.get("tall_head_recovery",False),
    )
    entries,review,excluded=[],[],[]
    def allowed(x,y):
        return (geometry.top<=y<geometry.bottom
                and core.entry_allowed_by_page_template(x,y,image.size,effective,page_index)
                and (not sections or core.v_is_inside_sections(
                    y,sections,geometry.top,geometry.bottom)))
    for proposal in proposals:
        h=proposal.hit
        row=asdict(proposal)
        if not allowed(h.x,h.y):
            excluded.append(row)
            continue
        y=proposal.separator_y
        if y is None or not allowed(h.x,y):
            review.append(row)
            continue
        entries.append(Entry(word="",x=h.x,y=y))
    entries=core.sort_entries_reading_order(entries,geometry,sections)
    return entries,geometry,{"mode":"attribute_pair","starts":starts,"widths":widths,
        "candidates":len(hits),"safe":len(entries),"review":review,"excluded":excluded,
        "proposals":[asdict(q) for q in proposals]}


def _file_revision(path):
    """Cheap revision witness including replacement and restored mtime."""
    path = Path(path)
    try:
        stat = path.stat()
    except FileNotFoundError:
        if path.is_symlink():
            raise
        return None
    return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)


def page_input_revision(page):
    page = Path(page)
    source = _file_revision(page)
    if source is None:
        raise FileNotFoundError(page)
    canonical = page_sections_path_for_image(page)
    read_path = page_sections_read_path_for_image(page)
    return (source, str(canonical), _file_revision(canonical),
            str(read_path), _file_revision(read_path))


def _require_page_revision(page, expected):
    if expected is not None and page_input_revision(page) != expected:
        raise RuntimeError("扫描图或Section在检测期间改变，整页未写入")


def publish_new_pdic(path, payload, *, verify=None):
    """Atomic create-only publication; never replace an existing target.

    Hard-link the fully fsynced temporary file on the same filesystem.
    If the filesystem lacks hard links, fail closed. No overwrite fallback.
    """
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    journal=path.with_name(f".{path.name}.r3-inflight.json")
    try:
        journal.lstat()
    except FileNotFoundError:
        pass
    else:
        raise RuntimeError("未解决的R3事务，拒绝写入")
    temp=None
    try:
        with tempfile.NamedTemporaryFile("wb",dir=path.parent,prefix=".attribute-pair-",delete=False) as stream:
            temp=Path(stream.name)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        if verify is not None:
            verify()
        os.link(temp,path)
        if path.read_bytes()!=payload:
            raise RuntimeError("新PDIC写入未确认")
        note_page_artifact_edit(path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def draw_attribute_pair_page(page, image, settings, pages, page_index, config, *, services,
                             expected_input=None, verify_config=False):
    """Production ordinary worker's opt-in branch: create new safe pages only."""
    core=services.processing._core
    formats=services.formats
    pdic=core.pdic_path_for_image(page)
    try:
        pdic.lstat()
    except FileNotFoundError:
        pass
    else:
        raise RuntimeError("双图案模式保护已有PDIC；请先在项目副本试跑，原标注不会被覆盖")
    _require_page_revision(page,expected_input)
    sections=core.read_page_sections(page)
    frozen=deepcopy(config)
    entries,_,report=propose_attribute_pair_entries(
        image,settings,frozen,core=core,page_index=page_index,sections=sections)
    if report["review"] or not entries:
        raise RuntimeError(f"双图案模式需人工复核：安全候选 {len(entries)} 条，待审核 {len(report['review'])} 条；整页未写入")
    payload=formats.native_text_bytes(formats.serialize_pdic_text(entries,image.width,pages))
    root=Path(page).parent
    config_path=profile_path(root).with_name(FILENAME)
    def verify():
        _require_page_revision(page,expected_input)
        if verify_config and (profile_path(root).with_name(FILENAME)!=config_path
                              or read_attribute_pair_config(root)!=frozen):
            raise RuntimeError("版式配置在检测期间改变，整页未写入")
    # Serialize with the project's cooperating config writer only during the
    # final compare-and-publish, not the expensive pixel matching. The
    # create-only hard link independently protects any concurrent PDIC writer.
    scope=exclusive_file_lock(config_path.with_name(".attribute-pair-config.lock"),
                              busy_message="词条版式配置正在修改",timeout=1.0) if verify_config else nullcontext()
    with scope:
        publish_new_pdic(pdic,payload,verify=verify)
    # Baseline is recorded only after successful create-only publication.
    services.save_automatic_baseline(pdic,entries,image.width,pages)
    return len(entries)
