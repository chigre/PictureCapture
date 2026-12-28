"""Capture visual patterns from the actual current scanned page."""
from __future__ import annotations

from pathlib import Path
import tkinter as tk
from tkinter import messagebox, ttk

from PIL import Image, ImageTk

from ..detection.dictionary_patterns import MAX_SAMPLES, make_pattern, match_dictionary_patterns, role_thresholds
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
    position_var = tk.BooleanVar(value=True)
    ttk.Checkbutton(top,text="参考样本栏内位置",variable=position_var).pack(side="left",padx=6)
    threshold_vars = {}
    for kind,label in (("auxiliary","辅助线阈值"),("section","Section阈值")):
        ttk.Label(top,text=label).pack(side="left",padx=(8,2))
        threshold_vars[kind]=tk.StringVar(value=str(role_thresholds(threshold)[kind]))
        ttk.Entry(top,textvariable=threshold_vars[kind],width=5).pack(side="left")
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
    sample_panel = ttk.Frame(host)
    sample_panel.grid(row=0,column=2,sticky="ns",padx=5)
    ttk.Label(sample_panel,text="已保存样本").pack(anchor="w")
    sample_list = tk.Listbox(sample_panel,width=23,height=12,exportselection=False)
    sample_list.pack(fill="x")
    thumb = ttk.Label(sample_panel,text="选择样本查看字形")
    thumb.pack(pady=8)
    sample_info = ttk.Label(sample_panel,wraplength=155)
    sample_info.pack(fill="x")
    bottom=ttk.Frame(win)
    bottom.pack(fill="x")
    ttk.Label(win,textvariable=status,wraplength=850).pack(fill="x")
    state={"scale":min(1.,900/canonical.width),"rect":None,"box":None,"start":None,"saved_threshold":threshold}
    def update_status():
        sample_list.delete(0,"end")
        for i,s in enumerate(samples):
            label = "画/畫" if s["role"]=="auxiliary" else "部"
            sample_list.insert("end",f"{i+1}. {label} · {'限位' if 'column_center' in s else '宽搜'}")
        thumb.configure(image="",text="选择样本查看字形")
        sample_info.configure(text="")
        status.set(f"辅助线样本 {sum(s['role']=='auxiliary' for s in samples)} 个；"
                   f"Section样本 {sum(s['role']=='section' for s in samples)} 个。"
                   "保存后可直接批量匹配，不调用OCR。")
    def show_sample(_event=None):
        indices=sample_list.curselection()
        if not indices:
            return
        sample=samples[indices[0]]
        with Image.frombytes("L",tuple(sample["size"]),bytes.fromhex(sample["bitmap"])) as ink:
            with ink.point(lambda v:255-v) as white:
                with white.resize((100,100),Image.Resampling.NEAREST) as picture:
                    state["thumbnail"]=ImageTk.PhotoImage(picture,master=win)
        thumb.configure(image=state["thumbnail"],text="")
        position = sample.get("column_center")
        sample_info.configure(text=(f"栏内中心位置 {position:.0%}\n" if position is not None else "宽范围搜索\n")
                              + f"字高约占页宽 {sample['height_ratio']:.1%}")
    sample_list.bind("<<ListboxSelect>>",show_sample)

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
    def save(add=False,clear=False,remove=False):
        try:
            if app.project is not project or getattr(app,"_batch_active",False) or getattr(app,"_batch_finishing",False):
                raise ValueError("项目或批处理状态已变化，请重新打开图案设置")
            new=list(samples)
            current_role=role.get()
            if add:
                if state["box"] is None:
                    raise ValueError("请先用鼠标框选字形")
                if sum(s["role"]==current_role for s in new)>=MAX_SAMPLES:
                    raise ValueError("此类样本已达8个，请先清空或更换")
                box=state["box"]
                if box[2]<=box[0] or box[3]<=box[1]:
                    raise ValueError("框选范围为空")
                center = None
                if position_var.get():
                    x=(box[0]+box[2])/2
                    for start,width in zip(geometry.column_starts,geometry.column_widths):
                        if width>0 and start<=x<=start+width:
                            center=(x-start)/width
                            break
                    if center is None:
                        raise ValueError("样本不在已识别栏内；请检查分栏或取消栏内位置限制")
                with canonical.crop(box) as crop:
                    sample=make_pattern(crop,canonical.width,current_role,column_center=center)
                if sample in new:
                    raise ValueError("已保存相同样本")
                new.append(sample)
            if clear:
                if not messagebox.askyesno("清空样本","清空当前类型的所有图案样本？",parent=win):
                    return
                new=[s for s in new if s["role"]!=current_role]
            if remove:
                indices=sample_list.curselection()
                if not indices:
                    raise ValueError("请先在右侧选择需要删除的样本")
                del new[indices[0]]
            # Compare the previously loaded settings before publishing.
            # Never silently replace an externally edited project sample list.
            new_threshold=role_thresholds({k:v.get() for k,v in threshold_vars.items()})
            save_patterns(root,new,new_threshold,expected=(samples,state["saved_threshold"]))
            state["saved_threshold"]=new_threshold
            samples[:]=new
            canvas.delete("match_preview")
            update_status()
        except (OSError,ValueError,TypeError,KeyError,RuntimeError) as exc:
            messagebox.showerror("图案设置",str(exc),parent=win)
    def preview():
        try:
            requested=role.get()
            threshold=role_thresholds({k:v.get() for k,v in threshold_vars.items()})[requested]
            # Preview is read-only; use current unsaved threshold and samples.
            canvas.delete("match_preview")
            win.configure(cursor="watch")
            win.update_idletasks()
            heads,section,warnings=match_dictionary_patterns(
                canonical,geometry,samples,mode=requested,threshold=threshold,
            )
            hits=heads if requested=="auxiliary" else ([section] if section else [])
            scale=state["scale"]
            for hit in hits:
                x,y=hit.x*scale,hit.top_v*scale
                color="#d00028" if requested=="auxiliary" else "#1266d4"
                canvas.create_rectangle(x,y,x+hit.width*scale,y+hit.height*scale,
                                        outline=color,width=2,tags="match_preview")
                canvas.create_text(x,y,anchor="sw",text=f"{hit.score:.1%}",fill=color,tags="match_preview")
            if hits:
                canvas.yview_moveto(max(0.,(hits[0].top_v-50)/canonical.height))
            status.set(f"当前页试匹配：{len(hits)} 个候选；阈值 {threshold:.0%}。仅预览，不写入。"
                       + ("；"+"；".join(warnings) if warnings else ""))
        except (OSError,ValueError,TypeError,KeyError,RuntimeError) as exc:
            messagebox.showerror("试匹配",str(exc),parent=win)
        finally:
            win.configure(cursor="")
    ttk.Button(sample_panel,text="删除选中样本",command=lambda:save(remove=True)).pack(fill="x",pady=4)
    ttk.Button(sample_panel,text="当前页试匹配",command=preview).pack(fill="x",pady=4)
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
