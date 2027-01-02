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


def proposal_keys(row):
    """Stable identities within one frozen proposal, never persisted IDs."""
    if not row or row.get("status") != "ok":
        return set()
    index = int(row["index"])
    keys = {(index, "auxiliary", i) for i in range(len(row.get("review_auxiliary", [])))}
    if row.get("section_candidate"):
        keys.add((index, "section", 0))
    return keys


def filter_reviewed_proposals(rows, approved):
    """Keep existing sidecars intact; select only explicitly approved additions."""
    approved = set(approved)
    selected = []
    for row in rows:
        if not row or row.get("status") != "ok":
            continue
        keys = proposal_keys(row) & approved
        if not keys:
            continue
        result = dict(row)
        index = int(row["index"])
        items = row.get("review_auxiliary", [])
        count = int(row.get("auxiliary_count", 0))
        if count:
            lines = row["auxiliary_lines"]
            if len(items) != count or len(lines) < count:
                raise ValueError("候选辅助线与预览不一致，已拒绝写入")
            keep = [i for i in range(count) if (index, "auxiliary", i) in keys]
            result["auxiliary_lines"] = list(lines[:-count]) + [lines[len(lines)-count+i] for i in keep]
            result["review_auxiliary"] = [items[i] for i in keep]
            result["auxiliary_count"] = len(keep)
            result["auxiliary_total"] = len(result["auxiliary_lines"])
        if (index, "section", 0) not in keys:
            result["section_candidate"] = None
        if result.get("auxiliary_count", 0) or result.get("section_candidate"):
            selected.append(result)
    return selected


def diagnostic_indices(rows):
    """Include pages where review is useful even after duplicate suppression."""
    return {int(row["index"]) for row in rows if row and "index" in row
            and (row.get("status") != "ok" or row.get("ordinary_conflicts")
                 or row.get("pattern_warnings"))}


def review_dictionary_proposals(app, results, *, title, read_only=False):
    from .dictionary_marker_workflow import _image_revision

    rows = [row for row in results if row and "index" in row]
    eligible = set().union(*(proposal_keys(row) for row in rows))
    if read_only:
        eligible.clear()
    checked = set(eligible)
    diagnostics = diagnostic_indices(rows)
    accepted = None
    win = tk.Toplevel(app)
    win.title(title+" · 逐页图案审核")
    win.geometry("1120x800")
    win.transient(app)
    win.grab_set()
    host = ttk.Frame(win)
    host.pack(fill="both",expand=True)
    legend = ("紫色虚框及短线：原始图案匹配；绿/青色：已有线；橙色十字：普通线冲突。只读检查，不写入。" if read_only else
              "红色：新增辅助线；蓝色：新增Section；虚框：匹配到的字形。点击画线或匹配框可单独取消/恢复；双击左侧切换整页。灰色虚线为不写入；绿/青色为已有线；橙色十字为普通线冲突。")
    ttk.Label(win,text=legend,wraplength=1080).pack(fill="x")
    sidebar = ttk.Frame(host)
    sidebar.pack(side="left",fill="y")
    table = ttk.Treeview(sidebar,columns=("approve","page","aux","sec","diagnostic"),show="headings",height=20,selectmode="browse")
    for key,label,width in (("approve","写入",55),("page","页面",135),("aux","辅助线",65),("sec","Section",60),("diagnostic","检查",65)):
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
    state={"photo":None,"scale":None,"render_scale":1.,"conflict_cursor":-1,"page_key":None}
    by_id={str(row["index"]):row for row in rows}

    def values(row):
        index=int(row["index"])
        keys = proposal_keys(row) & eligible
        active = keys & checked
        mark = "只读" if read_only else "—" if not keys else "✓" if active == keys else "◩" if active else "□"
        aux = sum(k[1] == "auxiliary" for k in active)
        sec = sum(k[1] == "section" for k in active)
        if read_only:
            aux = sum(item["role"] == "auxiliary" for item in row.get("raw_matches", []))
            sec = sum(item["role"] == "section" for item in row.get("raw_matches", []))
        return (mark, Path(row["page"]).name, str(aux) if read_only else f"{aux}/{row.get('auxiliary_count',0)}",
                str(sec) if read_only else f"{sec}/1" if row.get("section_candidate") else "—",
                f"冲突 {len(row.get('ordinary_conflicts', []))}" if row.get("ordinary_conflicts") else
                "失败" if row.get("status") != "ok" else "警告" if row.get("pattern_warnings") else "—")
    for key,row in by_id.items():
        table.insert("","end",iid=key,values=values(row))

    def render(_event=None):
        sel=table.selection()
        if not sel:
            return
        row=by_id[sel[0]]
        if state["page_key"]!=sel[0]:
            state["page_key"]=sel[0]
            state["conflict_cursor"]=-1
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
            state["render_scale"]=scale
            canvas.create_image(0,0,anchor="nw",image=state["photo"])
            canvas.configure(scrollregion=(0,0,w,h))
            def draw_candidate(key, box, score, color, x0, x1, y):
                tag = f"candidate_{key[1]}_{key[2]}"
                active = key in checked
                color = color if active else "#777777"
                canvas.create_line(x0,y,x1,y,fill=color,width=3,dash=() if active else (5,3),tags=(tag,))
                if box:
                    bx0,by0,bx1,by1=(v*scale for v in box)
                    canvas.create_rectangle(bx0,by0,bx1,by1,outline=color,dash=(4,2),width=2,tags=(tag,))
                    canvas.create_text(bx0,by0,anchor="sw",text=f"{'✓' if active else '×'} {score:.1%}",fill=color,tags=(tag,))
                canvas.tag_bind(tag,"<Button-1>",lambda _event,k=key:toggle_candidate(k))
            index=int(row["index"])
            if read_only:
                for item in row.get("raw_matches", []):
                    x0,y0,x1,y1=(v*scale for v in item["glyph_box"])
                    canvas.create_rectangle(x0,y0,x1,y1,outline="#9254bd",dash=(4,2),width=2)
                    canvas.create_text(x0,y0,anchor="sw",text=f"{item['score']:.1%}",fill="#9254bd")
                    y=item["top_v"]*scale
                    canvas.create_line(x0-8,y,x1+8,y,fill="#9254bd",width=2)
            for i,item in enumerate([] if read_only else row.get("review_auxiliary",[])):
                draw_candidate((index,"auxiliary",i),item["glyph_box"],item["score"],"#dc0035",
                               item["x0"]*scale,item["x1"]*scale,item["top_v"]*scale)
            sec=row.get("section_candidate")
            if sec and not read_only:
                draw_candidate((index,"section",0),sec.get("glyph_box"),sec.get("score",0.),
                               "#1468c4",0,w,sec["top_v"]*scale)
            # Previously persisted lines are read-only reference overlays.
            for x,y in row.get("existing_auxiliary_preview", []):
                canvas.create_line(x*scale,y*scale,x*scale+22,y*scale,fill="#468c50",width=2)
            for top,_bottom in row.get("existing_section_preview", []):
                canvas.create_line(0,top*scale,w,top*scale,fill="#508987",dash=(4,3),width=2)
            conflicts = row.get("ordinary_conflicts", [])
            for i,conflict in enumerate(conflicts):
                x,y=conflict["canonical_x"]*scale,conflict["canonical_y"]*scale
                color="#a30024" if conflict.get("ambiguous") or conflict.get("word","").strip() else "#b06a00"
                tag=f"ordinary_conflict_{i}"
                canvas.create_line(x,y-7,x,y+7,fill=color,width=3,tags=(tag,))
                canvas.create_line(x-4,y,x+26,y,fill=color,width=3,tags=(tag,))
                canvas.tag_bind(tag,"<Button-1>",lambda _event,j=i:focus_conflict(j))
            warnings="；".join(row.get("pattern_warnings",[]))
            if conflicts:
                warnings += f"；附近已有普通PDIC线 {len(conflicts)} 处（橙色十字；仅提示，不删除）"
            info.set(f"{Path(row['page']).name} · 辅助线 {row.get('auxiliary_count',0)} 条 · "
                     f"Section {'有候选' if sec else row.get('section_skip','无候选')} · "
                     f"已勾选 {len(checked)} 条候选"+("；"+warnings if warnings else ""))
            canvas.xview_moveto(0)
            canvas.yview_moveto(0)
        except (OSError,ValueError,TypeError,KeyError,RuntimeError) as exc:
            keys = proposal_keys(row)
            checked.difference_update(keys)
            eligible.difference_update(keys)
            table.item(sel[0],values=values(row))
            info.set(f"预览失败，已取消该页写入：{exc}")

    def toggle(_event=None):
        sel=table.selection()
        if not sel:
            return
        keys = proposal_keys(by_id[sel[0]]) & eligible
        if not keys:
            return
        if keys <= checked:
            checked.difference_update(keys)
        else:
            checked.update(keys)
        table.item(sel[0],values=values(by_id[sel[0]]))
        refresh_selection()

    def refresh_selection():
        x, y = canvas.xview()[0], canvas.yview()[0]
        render()
        canvas.xview_moveto(x)
        canvas.yview_moveto(y)

    def toggle_candidate(key):
        if key not in eligible:
            return
        if key in checked:
            checked.remove(key)
        else:
            checked.add(key)
        table.item(str(key[0]),values=values(by_id[str(key[0])]))
        refresh_selection()

    def set_all(value):
        checked.clear()
        if value:
            checked.update(eligible)
        for key,row in by_id.items():
            table.item(key,values=values(row))
        refresh_selection()

    def focus_conflict(index):
        sel=table.selection()
        if not sel:
            return
        row=by_id[sel[0]]
        conflicts=row.get("ordinary_conflicts",[])
        if not conflicts:
            info.set("本页没有普通词条线冲突")
            return
        index=index%len(conflicts)
        state["conflict_cursor"]=index
        item=conflicts[index]
        scale=state["render_scale"]
        region=canvas.cget("scrollregion").split()
        if len(region)==4:
            width,height=float(region[2]),float(region[3])
            if height>0 and width>0:
                canvas.yview_moveto(max(0.,(item["canonical_y"]*scale-canvas.winfo_height()/2)/height))
                canvas.xview_moveto(max(0.,(item["canonical_x"]*scale-35)/width))
        canvas.delete("conflict_focus")
        x,y=item["canonical_x"]*scale,item["canonical_y"]*scale
        canvas.create_oval(x-10,y-10,x+10,y+10,outline="#a30024",width=3,tags="conflict_focus")
        ink=item.get("left_ink")
        ink_label=f" · 左侧墨迹 {ink['dark_fraction']:.1%}" if ink else ""
        if ink:
            bx0,by0,bx1,by1=(v*scale for v in ink["box"])
            canvas.create_rectangle(bx0,by0,bx1,by1,outline="#a30024",dash=(3,2),width=2,tags="conflict_focus")
        info.set(f"冲突 {index+1}/{len(conflicts)} · 普通线序号 {item['entry_index']+1} · "
                 f"原图 ({item['source_x']}, {item['source_y']}) · "
                 f"文字：{item.get('word') or '（空）'} · "
                 f"距离候选线 {item.get('line_delta_v',0):+.1f}px{ink_label} · "
                 f"{'多重匹配' if item.get('ambiguous') else '单一邻近匹配'}；仅供人工检查，不自动删除")

    def next_diagnostic():
        if not diagnostics:
            info.set("当前批次没有冲突或警告")
            return
        current=table.selection()
        index=int(current[0]) if current else -1
        ordered=sorted(diagnostics)
        target=next((item for item in ordered if item>index),ordered[0])
        table.selection_set(str(target))
        table.see(str(target))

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
    if not read_only:
        ttk.Button(bottom,text="切换当前页勾选",command=toggle).pack(side="left")
        ttk.Button(bottom,text="全选",command=lambda:set_all(True)).pack(side="left")
        ttk.Button(bottom,text="全不选",command=lambda:set_all(False)).pack(side="left")
    ttk.Button(bottom,text="下一冲突页",command=next_diagnostic).pack(side="left")
    ttk.Button(bottom,text="本页下一冲突",command=lambda:focus_conflict(state["conflict_cursor"]+1)).pack(side="left")
    ttk.Button(bottom,text="适应宽度",command=lambda:zoom(None)).pack(side="left")
    ttk.Button(bottom,text="100%",command=lambda:zoom(1.)).pack(side="left")
    if read_only:
        ttk.Button(bottom,text="关闭只读检查",command=win.destroy).pack(side="right")
    else:
        ttk.Button(bottom,text="确认勾选页面",command=confirm).pack(side="right")
        ttk.Button(bottom,text="取消全部写入",command=win.destroy).pack(side="right")
    if rows:
        first=str(min(diagnostics)) if diagnostics else next((str(i[0]) for i in sorted(eligible)),str(rows[0]["index"]))
        table.selection_set(first)
        table.see(first)
    win.wait_window()
    return accepted
