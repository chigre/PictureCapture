"""Whole-project read-only visual layout audit, including already annotated pages."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from tkinter import messagebox

from ..ordinary.attribute_pair_audit import audit_attribute_page, write_attribute_audit


def run_attribute_pair_audit(app, config, destination):
    project=app.project
    pages=tuple(project.images)
    settings=deepcopy(app.settings)
    frozen=deepcopy(config)
    destination=Path(destination).resolve()
    root=Path(project.root).resolve()
    if destination==root or root in destination.parents:
        raise ValueError("核对报告请选择词典项目外的位置")
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("报告文件已存在，请使用新文件名")
    if not pages:
        raise ValueError("项目没有可核对页面")
    def worker(index,_position,_total):
        page=pages[index]
        try:
            from ..bootstrap.worker import build_worker_services
            core=build_worker_services().processing._core
            return audit_attribute_page(page,settings,frozen,core=core,page_index=index)
        except (OSError,ValueError,TypeError,KeyError,RuntimeError,OverflowError) as exc:
            return {"index":index,"page":Path(page).name,"status":"error","error":str(exc)}
    def done(completed,total,stopped,results,error):
        try:
            complete=write_attribute_audit(destination,results,requested=len(pages),
                                           config=frozen,stopped=stopped,batch_error=error)
            app.status_var.set(f"双图案只读核对：{completed}/{total} 页；报告{'完整' if complete else '部分完成'}；未写入PDIC")
            messagebox.showinfo("只读核对报告",
                f"已保存 {destination}；解压打开 index.html 查看逐页差异。\n原有独立标注必须保留。",parent=app)
        except (OSError,ValueError,TypeError,RuntimeError) as exc:
            app.status_var.set("只读核对报告保存失败；未写入PDIC")
            messagebox.showerror("只读核对报告",str(exc),parent=app)
    return app._start_batch_task("双图案词条只读核对",list(range(len(pages))),worker,done,
        item_label=lambda i:Path(pages[i]).name,foreground_page_edit=False,
        allow_page_navigation=False,allow_pdic_edits=False,
        refresh_page_quality=False,flush_deferred_save=False)
