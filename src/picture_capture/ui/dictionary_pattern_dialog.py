"""Capture visual patterns from the actual current scanned page."""
from __future__ import annotations

from pathlib import Path
import tkinter as tk
from tkinter import messagebox, ttk

from PIL import Image, ImageTk

from ..detection.dictionary_patterns import MAX_SAMPLES, make_pattern
from ..persistence.dictionary_patterns import read_patterns, save_patterns
from ..preprocess.analysis_image import normalize_page_rgb
from ..processing import derive_geometry
from ..profile.semantics import effective_page_settings, page_template_analysis_image


def open_dictionary_pattern_dialog(app):
    project = app.project
    if not project or app.current_page is None:
        app.status_var.set("请先打开词典扫描页")
        return
    if getattr(app,"_batch_active",False) or getattr(app,"_batch_finishing",False):
        app.status_var.set("请先结束批处理再修改图案样本")
        return
    root = Path(project.root)
    canonical = None
    try:
        samples,threshold = read_patterns(root)
        with Image.open(app.current_page) as opened:
            source = normalize_page_rgb(opened)
        with source:
            settings = effective_page_settings(app.settings,source.size,app.current_index)
            analysis = page_template_analysis_image(source,settings,app.current_index)
            try:
                geometry = derive_geometry(analysis,settings)
            finally:
                if analysis is not source:
                    analysis.close()
            canonical = geometry.transform.canonical_image_for_analysis(source)
    except (OSError,ValueError,TypeError,KeyError,RuntimeError) as exc:
        if canonical is not None:
            canonical.close()
        messagebox.showerror("图案设置",str(exc),parent=app)
        return

    win = tk.Toplevel(app)
    win.title("自动画线 · 图案样本（无需OCR）")
    win.geometry("950x760")
    win.transient(app)
    top = ttk.Frame(win)
    top.pack(fill="x")
    ttk.Label(top,text="框选一个完整标题字形（画/畫 或 部），不要包含旁边正文。").pack(anchor="w")
    status = tk.StringVar()
    role = tk.StringVar(value="auxiliary")
    ttk.Radiobutton(top,text="画/畫 → 辅助线",variable=role,value="auxiliary").pack(side="left")
    ttk.Radiobutton(top,text="部 → Section线",variable=role,value="section").pack(side="left")
    ttk.Label(top,text="相似度").pack(side="left",padx=(12,2))
    threshold_var=tk.StringVar(value=str(threshold))
    ttk.Entry(top,textvariable=threshold_var,width=6).pack(side="left")
    host=ttk.Frame(win)
    host.pack(fill="both",expand=True)
    canvas=tk.Canvas(host,background="#eeeeee")
    xbar=ttk.Scrollbar(host,orient="horizontal",command=canvas.xview)
    ybar=ttk.Scrollbar(host,orient="vertical",command=canvas.yview)
    canvas.configure(xscrollcommand=xbar.set,yscrollcommand=ybar.set)
    canvas.grid(row=0,column=0,sticky="nsew")
    ybar.grid(row=0,column=1,sticky="ns")
    xbar.grid(row=1,column=0,sticky="ew")
    host.rowconfigure(0,weight=1)
    host.columnconfigure(0,weight=1)
    bottom=ttk.Frame(win)
    bottom.pack(fill="x")
    ttk.Label(win,textvariable=status,wraplength=850).pack(fill="x")
    state={"scale":min(1.,900/canonical.width),"rect":None,"box":None,"start":None}
    def update_status():
        status.set(f"辅助线样本 {sum(s['role']=='auxiliary' for s in samples)} 个；"
                   f"Section样本 {sum(s['role']=='section' for s in samples)} 个。"
                   "保存后可直接批量匹配，不调用OCR。")
    def render(scale):
        state.update(scale=scale,box=None,start=None,rect=None)
        w,h=max(1,round(canonical.width*scale)),max(1,round(canonical.height*scale))
        with canonical.resize((w,h),Image.Resampling.LANCZOS) as resized:
            state["photo"]=ImageTk.PhotoImage(resized,master=win)
        canvas.delete("all")
        canvas.create_image(0,0,anchor="nw",image=state["photo"])
        canvas.configure(scrollregion=(0,0,w,h))
    def point(event):
        return canvas.canvasx(event.x),canvas.canvasy(event.y)
    def press(event):
        if state["rect"] is not None:
            canvas.delete(state["rect"])
        x,y=point(event)
        state.update(start=(x,y),box=None,rect=canvas.create_rectangle(x,y,x,y,outline="red",width=2))
    def drag(event):
        if state["start"] is not None:
            canvas.coords(state["rect"],*state["start"],*point(event))
    def release(event):
        if state["start"] is None:
            return
        drag(event)
        x,y=point(event)
        x0,y0=state["start"]
        scale=state["scale"]
        state["box"]=(max(0,round(min(x,x0)/scale)),max(0,round(min(y,y0)/scale)),
                      min(canonical.width,round(max(x,x0)/scale)),min(canonical.height,round(max(y,y0)/scale)))
        state["start"]=None
    def save(add=False,clear=False):
        try:
            if app.project is not project or getattr(app,"_batch_active",False):
                raise ValueError("项目或批处理状态已变化，请重新打开图案设置")
            new=list(samples)
            current_role=role.get()
            if add:
                if state["box"] is None:
                    raise ValueError("请先用鼠标框选字形")
                if sum(s["role"]==current_role for s in new)>=MAX_SAMPLES:
                    raise ValueError("此类样本已达8个，请先清空或更换")
                with canonical.crop(state["box"]) as crop:
                    new.append(make_pattern(crop,canonical.width,current_role))
            if clear:
                if not messagebox.askyesno("清空样本","清空当前类型的所有图案样本？",parent=win):
                    return
                new=[s for s in new if s["role"]!=current_role]
            save_patterns(root,new,float(threshold_var.get()))
            samples[:]=new
            update_status()
        except (OSError,ValueError,TypeError,KeyError,RuntimeError) as exc:
            messagebox.showerror("图案设置",str(exc),parent=win)
    ttk.Button(bottom,text="适应宽度",command=lambda:render(min(1.,max(100,canvas.winfo_width())/canonical.width))).pack(side="left")
    ttk.Button(bottom,text="50%",command=lambda:render(.5)).pack(side="left")
    ttk.Button(bottom,text="100%",command=lambda:render(1.)).pack(side="left")
    ttk.Button(bottom,text="添加框选样本",command=lambda:save(add=True)).pack(side="left",padx=5)
    ttk.Button(bottom,text="保存相似度",command=save).pack(side="left")
    ttk.Button(bottom,text="清空当前类型",command=lambda:save(clear=True)).pack(side="left")
    def close():
        canonical.close()
        win.destroy()
    ttk.Button(bottom,text="关闭",command=close).pack(side="right")
    win.protocol("WM_DELETE_WINDOW",close)
    canvas.bind("<ButtonPress-1>",press)
    canvas.bind("<B1-Motion>",drag)
    canvas.bind("<ButtonRelease-1>",release)
    render(state["scale"])
    update_status()
    win.grab_set()
