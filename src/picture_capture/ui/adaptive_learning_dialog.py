"""Desktop learning wizard for explicitly confirmed, saved project pages."""
from __future__ import annotations

from pathlib import Path
import tkinter as tk
from tkinter import ttk,filedialog,messagebox

from ..io.formats import pdic_path
from ..profile.adaptive_learning_session import (
    MIN_PAGES,MAX_PAGES,ProjectLearningSession,split_confirmed_pages,
)
from ..profile.adaptive_sampling import parity_counts, representative_page_indices
from ..profile.adaptive_study_io import export_learning_study


def run_project_learning(app,selected,destination,*,tall_head_recovery=False):
    project=app.project
    root=Path(project.root).resolve()
    target=Path(destination).resolve()
    if target==root or root in target.parents:
        raise ValueError("请选择项目之外的报告位置")
    if target.exists() or target.is_symlink():
        raise FileExistsError("报告已存在")
    session=ProjectLearningSession(project.images,selected,app.settings,
                                   tall_head_recovery=tall_head_recovery)
    return _run_learning_session(app,session,target)


def _run_learning_session(app,session,target):
    stages={"preflight":"核验已保存样本","sample":"采集视觉结构","discover":"学习结构",
            "calibrate":"比较候选模型","freeze":"冻结校准结果","holdout":"留出页验证","finish":"核验快照"}
    def label(task):
        stage,index=task
        return stages[stage]+(" · "+session.pages[index].name if index is not None else "")
    def worker(task,_position,_total):
        return session.step(task)
    def done(completed,total,stopped,results,error):
        try:
            study=session.report(stopped=stopped,error=error)
            export_learning_study(target,study)
            bundle=study["recommended_bundle"]
            status=("已生成待审核模型" if bundle else "不推荐新模型，保留原Profile")
            if not study["complete"]:
                status="学习未完成，未生成推荐模型"
            app.status_var.set(f"智能Profile：{status}；原标注与活动配置未修改")
            layout=study.get("layout_evidence",{})
            groups=layout.get("discovery_groups",[])
            layout_note=(f"\n发现 {len(groups)} 个探索性版式组；详见报告。"
                         if groups else "")
            messagebox.showinfo("智能Profile学习结果",
                f"{status}{layout_note}\n报告：{target}\n解压查看 index.html；"
                "\n如有 recommended_bundle.json，可导入智能Profile只读核对。",
                parent=app)
        except (OSError,ValueError,TypeError,KeyError,RuntimeError) as exc:
            app.status_var.set("智能Profile报告保存失败；原配置未修改")
            messagebox.showerror("智能Profile学习报告",str(exc),parent=app)
    return app._start_batch_task("智能Profile学习",session.tasks(),worker,done,
        item_label=label,foreground_page_edit=False,allow_page_navigation=False,
        allow_pdic_edits=False,refresh_page_quality=False,flush_deferred_save=False)


def open_adaptive_learning(app):
    project=app.project
    if not project or not project.images:
        app.status_var.set("请先打开词典项目")
        return
    if getattr(app,"_batch_active",False) or getattr(app,"_batch_finishing",False):
        app.status_var.set("批处理结束后再学习")
        return
    pages=tuple(project.images)
    # Listing an on-disk PDIC is not evidence that its content has been
    # manually checked. The user must select and confirm the actual pages.
    eligible=[]
    for i,page in enumerate(pages):
        path=pdic_path(page)
        try:
            if path.is_file() and path.stat().st_size>0:
                eligible.append(i)
        except OSError:
            continue
    if len(eligible)<MIN_PAGES:
        messagebox.showinfo("智能Profile学习",f"需要至少 {MIN_PAGES} 张已校对且保存PDIC的页面。",parent=app)
        return
    win=tk.Toplevel(app)
    win.title("智能Profile学习 · 已校对页面")
    win.geometry("760x650")
    win.transient(app)
    ttk.Label(win,text=f"选择 {MIN_PAGES}–{MAX_PAGES} 张确认已校对并保存的正文页面。"
        "\n程序会自动划分学习、校准与留出页，比较单图案、双图案及其组合。"
        "\n发现不同墨迹结构时，可尝试分组学习；只有校准与留出覆盖充分才推荐混合模型。"
        "\n此版本仅适用于横排从左至右的固定直栏、不含插图掩膜的视觉图案学习。"
        "\n已有PDIC不代表已经人工确认；请不要选择尚未核对的页面。",
        wraplength=720,justify="left").pack(anchor="w",padx=12,pady=8)
    frame=ttk.Frame(win);frame.pack(fill="both",expand=True,padx=12,pady=6)
    box=tk.Listbox(frame,selectmode="extended",exportselection=False)
    bar=ttk.Scrollbar(frame,orient="vertical",command=box.yview)
    box.configure(yscrollcommand=bar.set)
    box.pack(side="left",fill="both",expand=True);bar.pack(side="right",fill="y")
    for index in eligible:
        box.insert("end",f"{index+1:05d}   {Path(pages[index]).name}")
    summary=tk.StringVar(value="尚未选择")
    confirmed=tk.BooleanVar(value=False)
    tall=tk.BooleanVar(value=False)
    def chosen():
        return [eligible[pos] for pos in box.curselection()]
    def update(_event=None):
        selected=chosen()
        confirmed.set(False)
        try:
            split=split_confirmed_pages(selected,len(pages))
            coverage=parity_counts(split,{i:i for i in selected})
            summary.set("已选 "+str(len(selected))+" 页；学习/校准/留出："+
                        "/".join(str(len(v)) for v in split.values())+
                        "；各组奇/偶页数："+"、".join(f"{v['even']}/{v['odd']}" for v in coverage.values()))
        except ValueError:
            summary.set(f"已选 {len(selected)} 页；需要 {MIN_PAGES}–{MAX_PAGES} 页")
    box.bind("<<ListboxSelect>>",update)
    def suggest():
        suggested=set(representative_page_indices(eligible))
        box.selection_clear(0,"end")
        for pos,index in enumerate(eligible):
            if index in suggested:
                box.selection_set(pos)
        update()
    row=ttk.Frame(win);row.pack(fill="x",padx=12)
    ttk.Button(row,text="按奇偶页均衡选样（仍须确认）",command=suggest).pack(side="left")
    ttk.Label(row,textvariable=summary).pack(side="right")
    ttk.Checkbutton(win,text="我确认选中页面的磁盘PDIC已经人工校对，且没有未保存修改",
                    variable=confirmed).pack(anchor="w",padx=12,pady=7)
    ttk.Checkbutton(win,text="允许双图案模型使用超高词头的扩展寻隙（可选）",
                    variable=tall).pack(anchor="w",padx=12)
    def run():
        try:
            if app.project is not project or tuple(project.images)!=pages:
                raise RuntimeError("项目或页面列表已改变")
            if getattr(app,"_batch_active",False) or getattr(app,"_batch_finishing",False):
                raise RuntimeError("其他批处理正在运行")
            selected=chosen()
            split_confirmed_pages(selected,len(pages))
            if not confirmed.get():
                raise ValueError("请先确认所选页确实已人工校对")
            if getattr(app,"_deferred_save_snapshot",None) is not None:
                raise RuntimeError("存在未完成的页面保存，请先保存并重新确认样本")
            path=filedialog.asksaveasfilename(parent=win,title="保存独立学习报告",
                defaultextension=".zip",filetypes=[("ZIP","*.zip")])
            if not path:
                return
            if run_project_learning(app,selected,path,tall_head_recovery=tall.get()):
                win.destroy()
        except (OSError,ValueError,TypeError,KeyError,RuntimeError) as exc:
            messagebox.showerror("智能Profile学习",str(exc),parent=win)
    buttons=ttk.Frame(win);buttons.pack(fill="x",padx=12,pady=12)
    ttk.Button(buttons,text="开始学习与验证",command=run).pack(side="left",padx=4)
    ttk.Button(buttons,text="关闭",command=win.destroy).pack(side="right",padx=4)
    win.grab_set()


def open_adaptive_archive_learning(app):
    """Choose an existing verified training ZIP; do not restore a project."""
    if getattr(app,"_batch_active",False) or getattr(app,"_batch_finishing",False):
        app.status_var.set("批处理结束后再学习")
        return
    try:
        from ..profile.adaptive_archive_learning import ArchiveLearningSession
        import zipfile
        source=filedialog.askopenfilename(parent=app,title="选择已人工确认的 training-v3 ZIP",
                                           filetypes=[("ZIP","*.zip")])
        if not source:
            return
        session=ArchiveLearningSession(source)
        selected=sorted(i for group in session.splits.values() for i in group)
        labels="\n".join(f"{stage}："+"、".join(session.pages[i].name for i in indices)
                         for stage,indices in session.splits.items())
        if not messagebox.askyesno("训练包学习",
            f"均匀选取 {len(selected)} 张归档页面，按原始页号划分；确认标注确实经过人工校对？\n"
            "本操作只读取ZIP；使用归档时的原始页号及Profile配置。"
            "\n旧版训练包不含可回放的Section文件，因此结果仅作探索性审核。\n\n"
            +labels,parent=app):
            return
        if messagebox.askyesno("超高词头寻隙","允许双图案模型使用扩展寻隙？",parent=app):
            session.tall_head_recovery=True
        name=filedialog.asksaveasfilename(parent=app,title="保存训练包学习报告",
            defaultextension=".zip",filetypes=[("ZIP","*.zip")])
        if not name:
            return
        target=Path(name).resolve()
        if target.exists() or target.is_symlink():
            raise FileExistsError("报告已存在，请使用新文件名")
        if app.project:
            root=Path(app.project.root).resolve()
            if target==root or root in target.parents:
                raise ValueError("请选择当前词典项目之外的位置")
        _run_learning_session(app,session,target)
    except (OSError,ValueError,TypeError,KeyError,RuntimeError,zipfile.BadZipFile) as exc:
        messagebox.showerror("训练包学习",str(exc),parent=app)
