"""Read-only interactive capture of two repeated attribute glyphs and an entry start."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk, messagebox

from PIL import Image, ImageTk

from ..bootstrap.worker import build_worker_services
from ..ordinary.attribute_pair_workflow import (
    attribute_pair_geometry, capture_attribute_profile_in_lanes, page_input_revision,
)
from ..preprocess.analysis_image import normalize_page_rgb


def capture_attribute_pair_dialog(parent, page, settings, page_index):
    """Return an unsaved profile; closing/cancelling never mutates the project."""
    revision=page_input_revision(page)
    with Image.open(page) as opened:
        image=normalize_page_rgb(opened)
    try:
        if page_input_revision(page)!=revision:
            raise RuntimeError("原图读取期间改变，请重新打开")
        core=build_worker_services().processing._core
        _,geometry,starts,widths=attribute_pair_geometry(
            image,settings,core=core,page_index=page_index)
        return _capture_window(parent,page,image,revision,geometry,starts,widths)
    finally:
        image.close()


def _capture_window(parent,page,image,revision,geometry,starts,widths):
    win=tk.Toplevel(parent)
    win.title("采集词条版式 · 无OCR")
    win.geometry("1080x820")
    win.transient(parent)
    mode=tk.StringVar(value="first")
    instruction=tk.StringVar(value="框选第一个小字号属性图案（如 部）")
    state={"scale":min(1.,900/image.width),"first":None,"second":None,
           "anchor":None,"press":None,"result":None,"drag_id":None}
    top=ttk.Frame(win);top.pack(fill="x",padx=8,pady=5)
    for value,label in (("first","1. 左图案"),("second","2. 右图案"),("anchor","3. 词条起始线")):
        ttk.Radiobutton(top,text=label,variable=mode,value=value).pack(side="left",padx=3)
    ttk.Label(win,textvariable=instruction,wraplength=1000).pack(anchor="w",padx=8)
    frame=ttk.Frame(win);frame.pack(fill="both",expand=True)
    canvas=tk.Canvas(frame,background="#e9e9e9",cursor="crosshair")
    ybar=ttk.Scrollbar(frame,orient="vertical",command=canvas.yview)
    xbar=ttk.Scrollbar(frame,orient="horizontal",command=canvas.xview)
    canvas.configure(yscrollcommand=ybar.set,xscrollcommand=xbar.set)
    canvas.grid(row=0,column=0,sticky="nsew")
    ybar.grid(row=0,column=1,sticky="ns");xbar.grid(row=1,column=0,sticky="ew")
    frame.rowconfigure(0,weight=1);frame.columnconfigure(0,weight=1)

    def overlays():
        canvas.delete("overlay")
        s=state["scale"]
        for left,width in zip(starts,widths):
            canvas.create_rectangle(left*s,geometry.top*s,(left+width)*s,geometry.bottom*s,
                                    outline="#5779ac",dash=(4,4),tags="overlay")
        for name,color in (("first","#168b4f"),("second","#a65e0a")):
            box=state[name]
            if box is not None:
                canvas.create_rectangle(*(v*s for v in box),outline=color,width=2,tags="overlay")
        if state["anchor"] is not None:
            x,y=state["anchor"]
            for left,width in zip(starts,widths):
                if left<=x<left+width:
                    canvas.create_line(left*s,y*s,(left+width)*s,y*s,
                                       fill="#bd293b",width=2,tags="overlay")
                    break
    def zoom(scale):
        state["scale"]=scale
        state["press"]=None
        state["drag_id"]=None
        with image.resize((max(1,round(image.width*scale)),max(1,round(image.height*scale))),
                          Image.Resampling.LANCZOS) as reduced:
            canvas.image=ImageTk.PhotoImage(reduced,master=win)
            canvas.delete("all")
            canvas.create_image(0,0,anchor="nw",image=canvas.image)
            canvas.configure(scrollregion=(0,0,reduced.width,reduced.height))
        overlays()
    def point(event):
        s=state["scale"]
        return (min(image.width,max(0,round(canvas.canvasx(event.x)/s))),
                min(image.height,max(0,round(canvas.canvasy(event.y)/s))))
    def press(event):
        state["press"]=point(event)
        canvas.delete("drag")
        state["drag_id"]=None
    def drag(event):
        if state["press"] is None or mode.get()=="anchor":
            return
        x,y=state["press"]
        xx,yy=point(event)
        s=state["scale"]
        canvas.delete("drag")
        state["drag_id"]=canvas.create_rectangle(x*s,y*s,xx*s,yy*s,outline="#b32626",
                                                  width=2,tags="drag")
    def release(event):
        start=state["press"]
        state["press"]=None
        canvas.delete("drag")
        if start is None:
            return
        x,y=point(event)
        kind=mode.get()
        if kind=="anchor":
            state["anchor"]=(x,y)
            instruction.set("已设起始线；确认两个图案和起始线属于同一词条，然后生成样本")
        else:
            box=(min(start[0],x),min(start[1],y),max(start[0],x),max(start[1],y))
            if box[2]<=box[0] or box[3]<=box[1]:
                instruction.set("选区为空，请拖动框选完整图案")
                return
            state[kind]=box
            if kind=="first":
                mode.set("second")
                instruction.set("框选同一行右侧的小字号图案（如 画）")
            else:
                mode.set("anchor")
                instruction.set("点击该词条上方的空白画线位置")
        overlays()
    def accept():
        try:
            if any(state[k] is None for k in ("first","second","anchor")):
                raise ValueError("请先完成两个图案框选及起始线定位")
            if page_input_revision(page)!=revision:
                raise RuntimeError("原图或Section已改变，请重新采集")
            state["result"]=capture_attribute_profile_in_lanes(
                image,starts,widths,geometry.top,geometry.bottom,
                first_box=state["first"],second_box=state["second"],anchor=state["anchor"])
        except (OSError,ValueError,TypeError,KeyError,RuntimeError) as exc:
            messagebox.showerror("采集版式",str(exc),parent=win)
            return
        win.destroy()
    bottom=ttk.Frame(win);bottom.pack(fill="x",padx=8,pady=5)
    for label,scale in (("适应宽度",min(1.,900/image.width)),("50%",.5),("100%",1.)):
        ttk.Button(bottom,text=label,command=lambda s=scale:zoom(s)).pack(side="left",padx=3)
    ttk.Button(bottom,text="生成样本（尚不保存）",command=accept).pack(side="right",padx=3)
    ttk.Button(bottom,text="取消",command=win.destroy).pack(side="right",padx=3)
    canvas.bind("<ButtonPress-1>",press)
    canvas.bind("<B1-Motion>",drag)
    canvas.bind("<ButtonRelease-1>",release)
    zoom(state["scale"])
    win.grab_set()
    try:
        parent.wait_window(win)
    finally:
        if parent.winfo_exists():
            parent.grab_set()
    return state["result"]
