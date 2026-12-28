"""Read-only graphical approval of automatically proposed dictionary markers."""
from __future__ import annotations

from pathlib import Path
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageTk

from ..geometry.layout_transform import LayoutTransform
from ..preprocess.analysis_image import normalize_page_rgb


def eligible_indices(rows):
    """Only valid pages with proposed changes may be approved."""
    return {int(row["index"]) for row in rows
            if row and row.get("status") == "ok"
            and (row.get("auxiliary_count",0) or row.get("section_candidate"))}


def review_dictionary_proposals(app, results, *, title):
    from .dictionary_marker_workflow import _image_revision

    rows = [row for row in results if row and "index" in row]
    eligible = eligible_indices(rows)
    checked = set(eligible)
    accepted = None
    win = tk.Toplevel(app)
    win.title(title+" · 逐页图案审核")
    win.geometry("1120x800")
    win.transient(app)
    win.grab_set()
    host = ttk.Frame(win)
    host.pack(fill="both",expand=True)
    ttk.Label(win,text="红色：新增辅助线；蓝色：新增Section；虚框：匹配到的字形。取消勾选可跳过误匹配页面；未修改源文件。").pack(fill="x")
    sidebar = ttk.Frame(host)
    sidebar.pack(side="left",fill="y")
    table = ttk.Treeview(sidebar,columns=("approve","page","aux","sec"),show="headings",height=20,selectmode="browse")
    for key,label,width in (("approve","写入",55),("page","页面",135),("aux","辅助线",65),("sec","Section",60)):
        table.heading(key,text=label)
        table.column(key,width=width,stretch=key=="page")
    bar=ttk.Scrollbar(sidebar,orient="vertical",command=table.yview)
    table.configure(yscrollcommand=bar.set)
    bar.pack(side="right",fill="y")
    table.pack(fill="both",expand=True)
    info=tk.StringVar()
    ttk.Label(win,textvariable=info,wraplength=1050).pack(fill="x")
    panel=ttk.Frame(host)
    panel.pack(side="right",fill="both",expand=True)
    canvas=tk.Canvas(panel,background="#e4e4e4")
    xs=ttk.Scrollbar(panel,orient="horizontal",command=canvas.xview)
    ys=ttk.Scrollbar(panel,orient="vertical",command=canvas.yview)
    canvas.configure(xscrollcommand=xs.set,yscrollcommand=ys.set)
    canvas.grid(row=0,column=0,sticky="nsew")
    xs.grid(row=1,column=0,sticky="ew")
    ys.grid(row=0,column=1,sticky="ns")
    panel.rowconfigure(0,weight=1)
    panel.columnconfigure(0,weight=1)
    state={"photo":None,"scale":None}
    by_id={str(row["index"]):row for row in rows}

    def values(row):
        index=int(row["index"])
        return ("✓" if index in checked else "—" if index not in eligible else "□",
                Path(row["page"]).name,row.get("auxiliary_count",0),
                "1" if row.get("section_candidate") else "—")
    for key,row in by_id.items():
        table.insert("","end",iid=key,values=values(row))

    def render(_event=None):
        sel=table.selection()
        if not sel:
            return
        row=by_id[sel[0]]
        canvas.delete("all")
        state["photo"]=None
        if row.get("status")!="ok":
            info.set(f"{Path(row['page']).name}：{row.get('error','分析失败')}")
            return
        try:
            if _image_revision(Path(row["page"]))!=row.get("image_revision"):
                raise ValueError("原图已发生变化，请重新匹配")
            with Image.open(row["page"]) as opened:
                source=normalize_page_rgb(opened)
            with source, LayoutTransform(row["layout_transform"]).canonical_image_for_analysis(source) as canonical:
                width,height=canonical.size
                scale=state["scale"] or min(1.,max(500,canvas.winfo_width())/width)
                w,h=max(1,round(width*scale)),max(1,round(height*scale))
                with canonical.resize((w,h),Image.Resampling.LANCZOS) as resized:
                    state["photo"]=ImageTk.PhotoImage(resized,master=win)
            canvas.create_image(0,0,anchor="nw",image=state["photo"])
            canvas.configure(scrollregion=(0,0,w,h))
            def glyph(box,score,color):
                if not box:
                    return
                x0,y0,x1,y1=(v*scale for v in box)
                canvas.create_rectangle(x0,y0,x1,y1,outline=color,dash=(4,2),width=2)
                canvas.create_text(x0,y0,anchor="sw",text=f"{score:.1%}",fill=color)
            for item in row.get("review_auxiliary",[]):
                y=item["top_v"]*scale
                canvas.create_line(item["x0"]*scale,y,item["x1"]*scale,y,fill="#dc0035",width=2)
                glyph(item["glyph_box"],item["score"],"#dc0035")
            sec=row.get("section_candidate")
            if sec:
                y=sec["top_v"]*scale
                canvas.create_line(0,y,w,y,fill="#1468c4",width=2)
                glyph(sec.get("glyph_box"),sec.get("score",0.),"#1468c4")
            warnings="；".join(row.get("pattern_warnings",[]))
            info.set(f"{Path(row['page']).name} · 辅助线 {row.get('auxiliary_count',0)} 条 · "
                     f"Section {'有候选' if sec else row.get('section_skip','无候选')} · "
                     f"已勾选 {len(checked)} 页"+("；"+warnings if warnings else ""))
            canvas.xview_moveto(0)
            canvas.yview_moveto(0)
        except (OSError,ValueError,TypeError,KeyError,RuntimeError) as exc:
            checked.discard(int(row["index"]))
            eligible.discard(int(row["index"]))
            table.item(sel[0],values=values(row))
            info.set(f"预览失败，已取消该页写入：{exc}")

    def toggle(_event=None):
        sel=table.selection()
        if not sel:
            return
        index=int(sel[0])
        if index not in eligible:
            return
        if index in checked:
            checked.remove(index)
        else:
            checked.add(index)
        table.item(sel[0],values=values(by_id[sel[0]]))
        info.set(f"当前已勾选 {len(checked)} 页")

    def set_all(value):
        checked.clear()
        if value:
            checked.update(eligible)
        for key,row in by_id.items():
            table.item(key,values=values(row))
        info.set(f"当前已勾选 {len(checked)} 页")

    def zoom(value):
        state["scale"]=value
        render()

    def confirm():
        nonlocal accepted
        accepted=set(checked)
        win.destroy()

    table.bind("<<TreeviewSelect>>",render)
    table.bind("<Double-1>",toggle)
    table.bind("<space>",toggle)
    bottom=ttk.Frame(win)
    bottom.pack(fill="x")
    ttk.Button(bottom,text="切换当前页勾选",command=toggle).pack(side="left")
    ttk.Button(bottom,text="全选",command=lambda:set_all(True)).pack(side="left")
    ttk.Button(bottom,text="全不选",command=lambda:set_all(False)).pack(side="left")
    ttk.Button(bottom,text="适应宽度",command=lambda:zoom(None)).pack(side="left")
    ttk.Button(bottom,text="100%",command=lambda:zoom(1.)).pack(side="left")
    ttk.Button(bottom,text="确认勾选页面",command=confirm).pack(side="right")
    ttk.Button(bottom,text="取消全部写入",command=win.destroy).pack(side="right")
    if rows:
        first=next((str(i) for i in sorted(eligible)),str(rows[0]["index"]))
        table.selection_set(first)
        table.see(first)
    win.wait_window()
    return accepted
