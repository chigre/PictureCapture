"""Dedicated create-only GUI route for explicitly enabled paired layouts."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path

from PIL import Image
from tkinter import messagebox

from ..io.formats import pdic_path
from ..preprocess.analysis_image import normalize_page_rgb
from ..ordinary.attribute_pair_workflow import (
    read_attribute_pair_config, draw_attribute_pair_page, page_input_revision,
)


def run_attribute_pair_batch(app, indices, config):
    project=app.project
    settings=deepcopy(app.settings)
    frozen=deepcopy(config)
    pages=tuple(project.images)
    current=app.current_index
    # Do not discard unsaved text or lines on the active page. Existing
    # PDIC and any active editor state are protected, including empty files.
    protected_current=bool(getattr(app,"entries",()) or
        getattr(app,"_deferred_save_snapshot",None) is not None or
        getattr(app,"review_window",None) is not None)
    chosen=[]
    for i in dict.fromkeys(indices):
        target=pdic_path(pages[i])
        if (i==current and protected_current) or target.exists() or target.is_symlink():
            continue
        chosen.append(i)
    if not chosen:
        app.status_var.set("双图案画线：没有可新建PDIC的页面；已有标注不覆盖")
        return False
    if not messagebox.askyesno("双图案词条画线",
        f"仅新建 {len(chosen)} 页PDIC；保护或跳过 {len(set(indices))-len(chosen)} 页。\n"
        "不使用OCR或GPU预分析，待审核页整页不写入。继续？",parent=app):
        return False
    page_tokens={i:app.pages_tuple(i) for i in chosen}
    def worker(index,_position,_total):
        page=pages[index]
        try:
            if read_attribute_pair_config(project.root)!=frozen:
                raise RuntimeError("版式配置已变更，停止本页；不会退回旧画线")
            from ..bootstrap.worker import build_worker_services
            services=build_worker_services()
            before=page_input_revision(page)
            with Image.open(page) as opened:
                image=normalize_page_rgb(opened)
            try:
                if before!=page_input_revision(page):
                    raise RuntimeError("扫描图在读取时改变")
                count=draw_attribute_pair_page(page,image,settings,page_tokens[index],
                                                index,frozen,services=services,
                                                expected_input=before,verify_config=True)
            finally:
                image.close()
            return {"index":index,"count":count,"status":"published"}
        except (OSError,ValueError,TypeError,KeyError,RuntimeError) as exc:
            return {"index":index,"status":"review_required","error":str(exc)}
    def done(completed,total,stopped,results,error):
        successful=[r for r in results if r.get("status")=="published"]
        review=[r for r in results if r.get("status")!="published"]
        # Re-read only if the formerly empty active page actually changed.
        # Never flush stale empty in-memory entries over a new PDIC.
        if app.project is project and current in chosen and pdic_path(pages[current]).exists():
            app.load_page(current,skip_current_save=True)
        app.status_var.set(f"双图案画线：处理 {completed}/{total} 页，"
            f"新建 {len(successful)} 页，待审核 {len(review)} 页；已有PDIC不覆盖")
        if review:
            messagebox.showwarning("双图案画线待审核",
                "\n".join(f"{pages[r['index']].name}: {r['error']}" for r in review[:12])
                + ("\n……" if len(review)>12 else ""),parent=app)
    return app._start_batch_task("双图案词条画线",chosen,worker,done,
        item_label=lambda i:pages[i].name,foreground_page_edit=False,
        allow_page_navigation=False,allow_pdic_edits=False,flush_deferred_save=False)
