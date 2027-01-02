"""Project-local paired layout controls, with read-only current-page preview."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from PIL import Image, ImageTk

from ..io.formats import pdic_path, read_pdic
from ..ordinary.attribute_pair_config import config_snapshot, validated_import, save_config
from ..ordinary.attribute_pair_workflow import propose_attribute_pair_entries
from ..preprocess.analysis_image import normalize_page_rgb


def open_attribute_pair_dialog(app):
    if not app.project or app.current_page is None:
        app.status_var.set("请先打开词典页面")
        return
    if getattr(app,"_batch_active",False) or getattr(app,"_batch_finishing",False):
        app.status_var.set("批处理结束后再设置词条版式")
        return
    project=app.project
    root=Path(project.root)
    page=Path(app.current_page)
    index=app.current_index
    try:
        original=config_snapshot(root)
        state={"config":validated_import(original) if original is not None else None,
               "expected":original}
    except (OSError,ValueError,TypeError,KeyError,RuntimeError) as exc:
        messagebox.showerror("词条版式",str(exc),parent=app)
        return
    win=tk.Toplevel(app)
    win.title("词条版式 · 双图案（无OCR）")
    win.geometry("780x300")
    win.transient(app)
    status=tk.StringVar()
    threshold=tk.StringVar()
    tall=tk.BooleanVar()
    ttk.Label(win,text="从原图采集或导入项目专属双图案配置，先试匹配，再明确启用。\n"
        "普通画线仅新建PDIC；已有词条、人工分段及文字不会被覆盖。",
        wraplength=570,justify="left").pack(anchor="w",padx=12,pady=8)
    ttk.Label(win,textvariable=status,wraplength=570).pack(anchor="w",padx=12,pady=6)
    params=ttk.Frame(win);params.pack(fill="x",padx=12)
    ttk.Label(params,text="相似度").pack(side="left")
    ttk.Entry(params,textvariable=threshold,width=7).pack(side="left",padx=6)
    ttk.Checkbutton(params,text="超高词头+短编号寻隙",variable=tall).pack(side="left",padx=8)
    def guard():
        if (app.project is not project or app.current_page!=page
                or getattr(app,"_batch_active",False) or getattr(app,"_batch_finishing",False)):
            raise RuntimeError("项目、当前页或批处理状态变化，请重新打开")
    def sync():
        cfg=state["config"]
        status.set("尚未导入版式样本" if cfg is None else
                   ("已启用（当前窗口候选）" if cfg["enabled"] else "未启用（可只读预览）"))
        threshold.set(str(cfg["threshold"]) if cfg else ".76")
        tall.set(bool(cfg.get("tall_head_recovery",False)) if cfg else False)
    def value(enabled):
        if state["config"] is None:
            raise ValueError("请先导入双图案样本")
        cfg=deepcopy(state["config"])
        cfg.update(enabled=bool(enabled),threshold=float(threshold.get()),
                   tall_head_recovery=bool(tall.get()))
        import json
        return validated_import(json.dumps(cfg,allow_nan=False).encode("utf-8"))
    def import_profile():
        try:
            guard()
            name=filedialog.askopenfilename(parent=win,title="选择双图案配置JSON",
                                           filetypes=[("JSON","*.json")])
            if not name:
                return
            with Path(name).open("rb") as stream:
                config=validated_import(stream.read(65537))
            config["enabled"]=False
            state["config"]=config
            sync()
            status.set("已导入（尚未保存）；请先试匹配或启用")
        except (OSError,ValueError,TypeError,KeyError,RuntimeError) as exc:
            messagebox.showerror("导入版式",str(exc),parent=win)
    def capture_profile():
        try:
            guard()
            from .attribute_pair_capture import capture_attribute_pair_dialog
            candidate=capture_attribute_pair_dialog(win,page,deepcopy(app.settings),index)
            if candidate is None:
                return
            guard()
            # A sample is never implicitly published or enabled.
            state["config"]={"version":1,"enabled":False,"threshold":.76,"profile":candidate}
            sync()
            status.set("已从原图采集双图案（尚未保存）；请先试匹配")
        except (OSError,ValueError,TypeError,KeyError,RuntimeError) as exc:
            messagebox.showerror("采集版式",str(exc),parent=win)
    def save(enabled):
        try:
            guard()
            cfg=value(enabled)
            if enabled and not messagebox.askyesno("启用双图案",
                "仅用于当前项目固定直栏横排。普通画线将采用双图案策略，仅新建PDIC。启用？",parent=win):
                return
            save_config(root,cfg,expected=state["expected"])
            state["expected"]=config_snapshot(root)
            state["config"]=cfg
            sync()
            app.status_var.set("双图案词条版式已启用" if enabled else "已恢复旧版普通画线策略")
        except (OSError,ValueError,TypeError,KeyError,RuntimeError) as exc:
            messagebox.showerror("保存版式",str(exc),parent=win)
    def preview():
        try:
            guard()
            cfg=value(False)
            from ..bootstrap.worker import build_worker_services
            core=build_worker_services().processing._core
            with Image.open(page) as opened:
                image=normalize_page_rgb(opened)
            try:
                entries,geometry,report=propose_attribute_pair_entries(
                    image,app.settings,cfg,core=core,page_index=index,
                    sections=core.read_page_sections(page))
                scale=min(1.,900/image.width)
                with image.resize((max(1,round(image.width*scale)),max(1,round(image.height*scale))),
                                  Image.Resampling.LANCZOS) as reduced:
                    preview_image=reduced.copy()
            finally:
                image.close()
            existing=read_pdic(pdic_path(page))
            dialog=tk.Toplevel(win)
            dialog.title(f"{page.name} · 只读词条版式预览")
            dialog.geometry("980x820")
            ttk.Label(dialog,text=f"安全候选 {len(entries)} 条；待审核 {len(report['review'])} 条；"
                f"模板排除 {len(report['excluded'])} 条；已有磁盘PDIC {len(existing)} 条。\n"
                "绿：新版候选；橙：待审核；蓝：已有PDIC短线。原始标注不会被修改。").pack(anchor="w",padx=8)
            frame=ttk.Frame(dialog);frame.pack(fill="both",expand=True)
            canvas=tk.Canvas(frame,background="#eeeeee")
            vertical=ttk.Scrollbar(frame,orient="vertical",command=canvas.yview)
            horizontal=ttk.Scrollbar(frame,orient="horizontal",command=canvas.xview)
            canvas.configure(yscrollcommand=vertical.set,xscrollcommand=horizontal.set)
            canvas.grid(row=0,column=0,sticky="nsew")
            vertical.grid(row=0,column=1,sticky="ns")
            horizontal.grid(row=1,column=0,sticky="ew")
            frame.rowconfigure(0,weight=1);frame.columnconfigure(0,weight=1)
            try:
                photo=ImageTk.PhotoImage(preview_image,master=dialog)
                canvas.image=photo
                canvas.create_image(0,0,anchor="nw",image=photo)
                canvas.configure(scrollregion=(0,0,preview_image.width,preview_image.height))
            finally:
                preview_image.close()
            for entry in existing:
                canvas.create_line(entry.x*scale,entry.y*scale,
                    entry.x*scale+30,entry.y*scale,fill="#1762cf",width=2)
            for entry in entries:
                col=min(range(len(report["starts"])),key=lambda i:abs(report["starts"][i]-entry.x))
                canvas.create_line(entry.x*scale,entry.y*scale,
                    (entry.x+report["widths"][col])*scale,entry.y*scale,fill="#128c51",width=2)
            for row in report["review"]:
                h=row["hit"]
                canvas.create_line(h["x"]*scale,h["y"]*scale,
                    (h["x"]+report["widths"][h["column"]])*scale,h["y"]*scale,
                    fill="#c36a00",width=2,dash=(5,3))
            ttk.Button(dialog,text="关闭（不写入）",command=dialog.destroy).pack(pady=4)
        except (OSError,ValueError,TypeError,KeyError,RuntimeError) as exc:
            messagebox.showerror("试匹配",str(exc),parent=win)
    def audit_all():
        try:
            guard()
            cfg=value(False)
            if not messagebox.askyesno("全项目只读核对",
                f"核对全部 {len(project.images)} 页，包括已有PDIC；不写入任何画线。继续？",parent=win):
                return
            path=filedialog.asksaveasfilename(parent=win,title="保存只读核对报告",
                defaultextension=".zip",filetypes=[("ZIP","*.zip")])
            if not path:
                return
            from .attribute_pair_audit_batch import run_attribute_pair_audit
            if run_attribute_pair_audit(app,cfg,path):
                win.destroy()
        except (OSError,ValueError,TypeError,KeyError,RuntimeError) as exc:
            messagebox.showerror("全项目只读核对",str(exc),parent=win)
    row=ttk.Frame(win);row.pack(fill="x",padx=12,pady=14)
    for text,command in (("原图采集",capture_profile),("导入图案配置",import_profile),("当前页只读预览",preview),
                         ("保存并启用",lambda:save(True)),("停用",lambda:save(False))):
        ttk.Button(row,text=text,command=command).pack(side="left",padx=3,expand=True)
    ttk.Button(win,text="全项目只读核对并导出",command=audit_all).pack(anchor="w",padx=12,pady=4)
    ttk.Button(win,text="关闭",command=win.destroy).pack(anchor="e",padx=12)
    sync()
    win.grab_set()
