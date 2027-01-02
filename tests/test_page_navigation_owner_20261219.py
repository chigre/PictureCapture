"""Selection/centering must not acquire replacement project or widget owners."""
from types import SimpleNamespace as NS
import tkinter as tk

import pytest

from picture_capture.ui import page_index_workflow as owner


def harness():
    calls = []
    tree = NS(update_idletasks=lambda: None,
              get_children=lambda _: ("0","1","2","3"),
              yview=lambda: (0.0,0.5),
              yview_moveto=lambda target: calls.append(("move",target)),
              exists=lambda iid: True,
              selection=lambda: ("0",),
              selection_remove=lambda *ids:calls.append(("remove",ids)),
              selection_set=lambda iid:calls.append(("select",iid)),
              focus=lambda *args:calls.append(("focus",args)) if args else "0",
              see=lambda iid:calls.append(("see",iid)))
    app = NS(project=object(),page_list=tree,current_index=2,
             _page_meta_generation=1,
             _schedule_page_cell_overlay_refresh=lambda:calls.append(("refresh",)),
             _center_page_list_iid=lambda iid:calls.append(("center",iid)))
    return app,tree,calls


@pytest.mark.parametrize("change",["none","project","tree","generation","index","removed"])
@pytest.mark.parametrize("boundary",["idle","viewport"])
def test_center_rechecks_owner_after_idle_and_before_scroll(change,boundary):
    app,tree,calls=harness()
    def mutate():
        if change=="project":
            app.project=object()
        elif change=="tree":
            app.page_list=NS()
        elif change=="generation":
            app._page_meta_generation+=1
        elif change=="index":
            app.current_index=3
        elif change=="removed":
            del app.page_list
    def viewport():
        mutate()
        return (0.0,0.5)
    if boundary=="idle":
        tree.update_idletasks=mutate
    else:
        tree.yview=viewport
    owner._center_page_list_iid(app,NS(tk=tk),"2")
    assert calls==([("move",0.375),("refresh",)] if change=="none" else [])


@pytest.mark.parametrize("boundary",["remove","select","focus","see"])
def test_selection_stops_after_reentrant_project_change(boundary):
    app,tree,calls=harness()
    original=getattr(tree,{"remove":"selection_remove","select":"selection_set",
                           "focus":"focus","see":"see"}[boundary])
    def mutate(*args):
        result=original(*args)
        if args:
            app.project=object()
        return result
    setattr(tree,{"remove":"selection_remove","select":"selection_set",
                  "focus":"focus","see":"see"}[boundary],mutate)
    owner._set_page_list_selection(app,None,2)
    assert [c[0] for c in calls]==["remove","select","focus","see"][:["remove","select","focus","see"].index(boundary)+1]


def test_selection_keeps_existing_single_row_contract():
    app,tree,calls=harness()
    owner._set_page_list_selection(app,None,2)
    assert calls==[("remove",("0",)),("select","2"),("focus",("2",)),("see","2"),("center","2")]


@pytest.mark.parametrize("action", ["selection", "center", "missing_tree"])
def test_uninitialized_tk_shell_does_not_delegate_missing_state(action):
    # Tk.__getattr__ delegates to self.tk, which does not exist before
    # initialization. The lightweight app compatibility shell must not
    # trigger this recursive access for optional project/index state.
    _, tree, calls = harness()
    app = tk.Tk.__new__(tk.Tk)
    app._schedule_page_cell_overlay_refresh = lambda: calls.append(("refresh",))
    app._center_page_list_iid = lambda iid: owner._center_page_list_iid(app, NS(tk=tk), iid)
    if action != "missing_tree":
        app.page_list = tree
    if action == "selection":
        owner._set_page_list_selection(app, None, 2)
        assert [item[0] for item in calls] == ["remove", "select", "focus", "see", "move", "refresh"]
    elif action == "center":
        owner._center_page_list_iid(app, NS(tk=tk), "2")
        assert calls == [("move", 0.375), ("refresh",)]
    else:
        owner._set_page_list_selection(app, None, 2)
        owner._center_page_list_iid(app, NS(tk=tk), "2")
        assert not calls
