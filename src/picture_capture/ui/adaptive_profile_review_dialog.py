"""Desktop entry point for importing adaptive models and whole-project review."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import tkinter as tk
from tkinter import filedialog,messagebox,ttk

from ..profile.adaptive_bundle import create_bundle
from ..profile.adaptive_import import MAX_REPORT_BYTES,import_models
from ..profile.adaptive_project_audit import audit_adaptive_page,write_adaptive_review
from ..profile.adaptive_study_io import list_review_versions,save_review_version


def run_adaptive_project_review(app,bundle,destination):
    project=app.project
    pages=tuple(project.images)
    settings=deepcopy(app.settings)
    frozen=deepcopy(bundle)
    destination=Path(destination).resolve()
    root=Path(project.root).resolve()
    if destination==root or root in destination.parents:
        raise ValueError("请将报告保存到词典项目以外的位置")
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("报告已存在，请选择新文件名")
    if not pages:
        raise ValueError("项目没有页面")
    def worker(index,_position,_total):
        try:
            from ..bootstrap.worker import build_worker_services
            core=build_worker_services().processing._core
            return audit_adaptive_page(pages[index],settings,frozen,core=core,page_index=index)
        except (OSError,ValueError,TypeError,KeyError,RuntimeError,OverflowError) as exc:
            return {"page":Path(pages[index]).name,"index":index,"status":"error","error":str(exc)}
    def done(completed,total,stopped,results,error):
        try:
            complete=write_adaptive_review(destination,results,requested=len(pages),bundle=frozen,
                                           stopped=stopped,batch_error=error)
            app.status_var.set(f"智能Profile核对 {completed}/{total} 页；"
                               f"{'完整' if complete else '部分完成'}；原PDIC未写入")
            messagebox.showinfo("智能Profile只读核对",
                f"报告：{destination}\n解压打开 index.html。原有标注保留。",parent=app)
        except (OSError,ValueError,TypeError,KeyError,RuntimeError) as exc:
            app.status_var.set("智能Profile报告保存失败；原PDIC未写入")
            messagebox.showerror("智能Profile报告",str(exc),parent=app)
    return app._start_batch_task("智能Profile只读核对",list(range(len(pages))),worker,done,
        item_label=lambda i:Path(pages[i]).name,foreground_page_edit=False,
        allow_page_navigation=False,allow_pdic_edits=False,
        refresh_page_quality=False,flush_deferred_save=False)


def open_adaptive_profile_review(app):
    project=app.project
    if not project or not project.images:
        app.status_var.set("请先打开词典项目")
        return
    if getattr(app,"_batch_active",False) or getattr(app,"_batch_finishing",False):
        app.status_var.set("批处理结束后再打开智能Profile核对")
        return
    win=tk.Toplevel(app)
    win.title("智能Profile · 多模型只读核对")
    win.geometry("860x460")
    win.transient(app)
    state={}
    ttk.Label(win,text="导入学习报告或未启用的双图案配置；同一项目可以组合多个模型。"
              "\n核对只读取磁盘PDIC，不改变当前未保存编辑，不启用新画线策略。"
              "\n报告中的统计仅表示与保存标注的一致性，其他词典的规则不能直接视为有效。",
              wraplength=800,justify="left").pack(anchor="w",padx=10,pady=10)
    table=ttk.Treeview(win,columns=("kind","evidence","id"),show="headings",selectmode="extended")
    for col,label,width in (("kind","模型类型",150),("evidence","导入的验证摘要",460),("id","内容标识",180)):
        table.heading(col,text=label);table.column(col,width=width)
    table.pack(fill="both",expand=True,padx=10,pady=4)
    status=tk.StringVar(value="尚未导入候选模型")
    ttk.Label(win,textvariable=status,wraplength=800).pack(anchor="w",padx=10)
    def guard():
        if (app.project is not project or getattr(app,"_batch_active",False)
                or getattr(app,"_batch_finishing",False)):
            raise RuntimeError("项目或批处理状态变化，请重新打开")
    def refresh():
        table.delete(*table.get_children())
        for model in state.values():
            stats=model["origin"].get("evaluation")
            desc=json.dumps(stats,ensure_ascii=False) if stats is not None else "未附完整验证证据"
            table.insert("","end",iid=model["id"],values=(model["kind"],desc,model["id"].split(":")[-1][:16]))
        status.set(f"{len(state)} 个候选模型；全部仅审核，不自动启用")
    def load():
        try:
            guard()
            files=filedialog.askopenfilenames(parent=win,title="选择学习报告或模型组合",
                                             filetypes=[("JSON","*.json")])
            if not files:
                return
            draft=dict(state)
            for name in files:
                with Path(name).open("rb") as stream:
                    raw=stream.read(MAX_REPORT_BYTES+1)
                for model in import_models(raw):
                    old=draft.get(model["id"])
                    if old is not None and old!=model:
                        raise ValueError("相同模型有不同来源记录，请先移除旧记录")
                    draft[model["id"]]=model
            create_bundle(draft.values())
            state.clear();state.update(draft)
            refresh()
        except (OSError,ValueError,TypeError,KeyError,RuntimeError,OverflowError) as exc:
            messagebox.showerror("导入智能Profile",str(exc),parent=win)
    def remove():
        for key in table.selection():
            state.pop(key,None)
        refresh()
    def save_version():
        try:
            guard()
            bundle=create_bundle(state.values())
            if not messagebox.askyesno("保存审核版本","保存为新的独立候选版本，不启用画线、不覆盖旧配置？",parent=win):
                return
            path=save_review_version(project.root,bundle)
            status.set("已保存只读版本 "+path.stem[:16])
        except (OSError,ValueError,TypeError,KeyError,RuntimeError) as exc:
            messagebox.showerror("保存审核版本",str(exc),parent=win)
    def load_version():
        try:
            guard()
            records=list_review_versions(project.root)
            valid=[r for r in records if r["status"]=="ok"]
            if not valid:
                messagebox.showinfo("审核版本库","没有有效候选版本",parent=win)
                return
            picker=tk.Toplevel(win)
            picker.title("选择历史只读版本")
            picker.geometry("760x380")
            picker.transient(win)
            box=tk.Listbox(picker,exportselection=False)
            box.pack(fill="both",expand=True,padx=8,pady=8)
            for record in valid:
                bundle=record["bundle"]
                box.insert("end",bundle["sha256"][:16]+" · "+", ".join(m["kind"] for m in bundle["models"]))
            ttk.Label(picker,text=f"有效版本 {len(valid)}；无效版本 {len(records)-len(valid)}").pack()
            def choose():
                selection=box.curselection()
                if not selection:
                    return
                try:
                    guard()
                    if state and not messagebox.askyesno("加载历史版本","替换当前未保存的审核模型列表？原配置不变。",parent=picker):
                        return
                    bundle=valid[selection[0]]["bundle"]
                    state.clear();state.update({m["id"]:m for m in bundle["models"]})
                    refresh()
                    picker.destroy()
                except (OSError,ValueError,RuntimeError) as exc:
                    messagebox.showerror("加载审核版本",str(exc),parent=picker)
            ttk.Button(picker,text="加载至审核列表",command=choose).pack(pady=5)
            picker.grab_set()
            win.wait_window(picker)
            if win.winfo_exists():
                win.grab_set()
        except (OSError,ValueError,TypeError,KeyError,RuntimeError) as exc:
            messagebox.showerror("历史版本库",str(exc),parent=win)
    def run():
        try:
            guard()
            bundle=create_bundle(state.values())
            if not messagebox.askyesno("全项目只读核对",
                f"使用 {len(state)} 个模型核对全部 {len(project.images)} 页；不改动PDIC。继续？",parent=win):
                return
            path=filedialog.asksaveasfilename(parent=win,title="保存智能Profile核对",
                                              defaultextension=".zip",filetypes=[("ZIP","*.zip")])
            if not path:
                return
            if run_adaptive_project_review(app,bundle,path):
                win.destroy()
        except (OSError,ValueError,TypeError,KeyError,RuntimeError) as exc:
            messagebox.showerror("智能Profile核对",str(exc),parent=win)
    buttons=ttk.Frame(win);buttons.pack(fill="x",padx=10,pady=10)
    for label,command in (("导入学习报告",load),("移除选中模型",remove),
                          ("保存候选版本",save_version),("加载历史版本",load_version),
                          ("全项目只读核对",run),("关闭",win.destroy)):
        ttk.Button(buttons,text=label,command=command).pack(side="left",padx=5)
    win.grab_set()
