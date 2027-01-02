"""Read-only learning from the original training-v3 ZIP, without extraction.

Use original source page indices (including parity), exact saved PDIC bytes,
and exported settings. Standard training-v3 does not preserve Section
sidecars; the resulting candidate is strictly an exploratory review model.
"""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import tempfile
import zipfile

from PIL import Image

from ..io.formats import parse_pdic_bytes
from ..models import AppSettings
from ..preprocess.analysis_image import normalize_page_rgb
from .adaptive_bundle import strict_json
from .adaptive_learning_session import ProjectLearningSession,MIN_PAGES,MAX_PAGES,_sha,split_confirmed_pages

MAX_JSON=8*1024*1024
MAX_IMAGE=64*1024*1024
MAX_PDIC=4*1024*1024
MAX_MEMBERS=100000
MAX_PIXELS=50_000_000


def _revision(path):
    s=path.stat()
    return s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns


def _member(z,name,prefix,limit):
    if not isinstance(name,str) or "\\" in name:
        raise ValueError("invalid archive member")
    parts=PurePosixPath(name).parts
    if (len(parts)!=2 or parts[0]!=prefix or any(p in (".","..","/") for p in parts)
            or "/".join(parts)!=name):
        raise ValueError("unexpected archive member path")
    info=z.getinfo(name)
    if info.is_dir() or info.file_size>limit:
        raise ValueError("archive member exceeds size limit")
    with z.open(info) as stream:
        data=stream.read(limit+1)
    if len(data)>limit or len(data)!=info.file_size:
        raise ValueError("invalid archive member size")
    return data


def read_manifest(path):
    with zipfile.ZipFile(path) as z:
        names=z.namelist()
        if len(names)>MAX_MEMBERS or len(names)!=len(set(names)):
            raise ValueError("archive contains duplicate names or too many members")
        info=z.getinfo("dataset_manifest.json")
        if info.file_size>MAX_JSON:
            raise ValueError("manifest exceeds size limit")
        with z.open(info) as stream:
            manifest=strict_json(stream.read(MAX_JSON+1),limit=MAX_JSON)
    if not isinstance(manifest,dict) or manifest.get("format")!="picture-capture-training-v3":
        raise ValueError("需要 PictureCapture training-v3 ZIP")
    records=manifest["page_records"]
    if (not isinstance(records,list) or not MIN_PAGES<=len(records)<=MAX_MEMBERS
            or manifest.get("page_count")!=len(records)):
        raise ValueError("invalid training page count")
    if any(not isinstance(r,dict) or not {"page","image","annotation"}.issubset(r) for r in records):
        raise ValueError("invalid training page record")
    names=[r["page"] for r in records]
    if any(not isinstance(n,str) or not n or "/" in n or "\\" in n or n in (".","..")
           for n in names) or len(names)!=len(set(names)):
        raise ValueError("duplicate or invalid page name")
    return manifest


def representative_archive_indices(manifest):
    size=len(manifest["page_records"])
    target=min(18,size,MAX_PAGES)
    if target<MIN_PAGES:
        raise ValueError("not enough confirmed archive pages")
    return [round(i*(size-1)/(target-1)) for i in range(target)]


class ArchiveLearningSession(ProjectLearningSession):
    def __init__(self,path,selected=None,*,tall_head_recovery=False):
        self.archive=Path(path)
        self.archive_revision=_revision(self.archive)
        manifest=read_manifest(self.archive)
        if _revision(self.archive)!=self.archive_revision:
            raise RuntimeError("training archive changed during inspection")
        self.records=tuple(manifest["page_records"])
        self.archive_sha256=None
        self.original_indices={}
        if selected is None:
            selected=representative_archive_indices(manifest)
        selected=list(selected)
        # Validate the bounded selection before opening members. Read only
        # selected annotation metadata, never select on labels or model scores.
        split_confirmed_pages(selected,len(self.records))
        with zipfile.ZipFile(self.archive) as z:
            source_indices={i:self._annotation(z,i)["page_index"] for i in selected}
        self._assert_revision()
        # AppSettings migration logic is shared with ordinary project loading.
        # Only the tiny manifest settings JSON is written to a temporary dir.
        with tempfile.TemporaryDirectory(prefix="pc-adaptive-settings-") as tmp:
            target=Path(tmp)/"settings.json"
            target.write_text(json.dumps(manifest["settings"],allow_nan=False),encoding="utf-8")
            settings=AppSettings.from_json(target)
        super().__init__([r["page"] for r in self.records],selected,settings,
                         tall_head_recovery=tall_head_recovery,source_indices=source_indices)

    def _assert_revision(self):
        if _revision(self.archive)!=self.archive_revision:
            raise RuntimeError("training archive changed during learning")

    def _annotation(self,z,index):
        record=self.records[index]
        annotation=strict_json(_member(z,record["annotation"],"annotations",MAX_JSON),limit=MAX_JSON)
        if (not isinstance(annotation,dict) or annotation.get("annotation_status")!="human_verified_saved_pdic"
                or annotation["page"]!=record["page"]
                or annotation["image"]["file"]!=record["image"]):
            raise ValueError("training page is not a confirmed annotation or image reference differs")
        original=annotation["page_index"]
        if type(original) is not int or original<0:
            raise ValueError("missing original page index")
        if annotation["layout"]["transform_used_internally"]!="identity":
            raise ValueError("unsupported archived writing direction")
        paths=annotation["layout"]["source_column_paths_xy"]
        if not paths or any(not p or any(x!=p[0][0] for x,y in p) for p in paths):
            raise ValueError("unsupported archived curved/missing column paths")
        return annotation

    def _preflight(self,index):
        self._assert_revision()
        if self.archive_sha256 is None:
            with self.archive.open("rb") as stream:
                self.archive_sha256=hashlib.file_digest(stream,"sha256").hexdigest()
        with zipfile.ZipFile(self.archive) as z:
            annotation=self._annotation(z,index)
            pdic=_member(z,annotation["artifacts"]["pdic"],"artifacts",MAX_PDIC)
        original=annotation["page_index"]
        if original!=self.source_indices[index] or original in self.original_indices.values():
            raise ValueError("changed or duplicate original page index")
        self.original_indices[index]=original
        self._assert_revision()
        self.preflight[index]=(_sha(pdic),original)

    def source_page_index(self,index):
        return self.original_indices[index]

    @contextmanager
    def _read(self,index):
        self._assert_revision()
        record=self.records[index]
        with zipfile.ZipFile(self.archive) as z:
            annotation=self._annotation(z,index)
            raw=_member(z,record["image"],"images",MAX_IMAGE)
            pdic=_member(z,annotation["artifacts"]["pdic"],"artifacts",MAX_PDIC)
        pdic_hash,source_hash=_sha(pdic),_sha(raw)
        if self.preflight.get(index)!=(pdic_hash,annotation["page_index"]):
            raise RuntimeError("archive annotation changed since preflight")
        if source_hash in self.hashes and self.hashes[source_hash]!=index:
            raise ValueError("duplicate source image across study pages")
        self.hashes[source_hash]=index
        revision={"index":index,"page":record["page"],"image_sha256":source_hash,
                  "pdic_sha256":pdic_hash}
        with Image.open(io.BytesIO(raw)) as opened:
            if (getattr(opened,"n_frames",1)!=1 or opened.width*opened.height>MAX_PIXELS or opened.size!=(
                    annotation["image"]["width"],annotation["image"]["height"])):
                raise ValueError("archived image has multiple frames, size differs or exceeds pixel budget")
            image=normalize_page_rgb(opened)
        try:
            entries=parse_pdic_bytes(Path(annotation["artifacts"]["pdic"]),pdic)
            expected=[(r["source_x"],r["source_y"],r.get("word","")) for r in annotation["ground_truth_lines"]]
            actual=[(e.x,e.y,e.word) for e in entries]
            if (not entries or actual!=expected
                    or len({(e.x,e.y) for e in entries})!=len(entries)
                    or any(not 0<=e.x<image.width or not 0<=e.y<image.height for e in entries)):
                raise ValueError("saved PDIC differs from exported labels or has invalid coordinates")
            yield image,entries,[],revision
        finally:
            image.close()
        self._assert_revision()
        self.snapshots[index]=(revision,self.archive_revision,record["image"])

    def verify_sources(self):
        self._assert_revision()
        with self.archive.open("rb") as stream:
            actual=hashlib.file_digest(stream,"sha256").hexdigest()
        if actual!=self.archive_sha256:
            raise RuntimeError("archive bytes changed")
        self._assert_revision()

    def source_description(self):
        return {"kind":"training_v3_archive","archive_sha256":self.archive_sha256,
                "original_page_indices":dict(self.original_indices),
                "section_replay":False,
                "reference_semantics":"Archived saved PDIC and original page indices; Section sidecars not replayed; review only."}
