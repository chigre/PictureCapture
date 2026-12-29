"""Project controls must never fall through to overwrite-oriented drawing."""
import json
from types import SimpleNamespace as NS

import pytest
from PIL import Image

from picture_capture.ordinary.attribute_pair_config import (
    config_snapshot, save_config, validated_import,
)
from picture_capture.ordinary.attribute_pair_workflow import read_attribute_pair_config
from picture_capture.persistence.project_storage import migrate_legacy_project, profile_path
from picture_capture.training.manifest_v2 import copy_project_context
from picture_capture.ui import attribute_pair_batch as batch
from test_ordinary_attribute_pair_layout import fixture


def test_config_import_cas_disable_and_migration(tmp_path):
    image,profile=fixture()
    image.close()
    config=validated_import(json.dumps(profile).encode())
    assert config["enabled"] and config["threshold"]==.76
    save_config(tmp_path,config,expected=None)
    raw=config_snapshot(tmp_path)
    with pytest.raises(RuntimeError):
        save_config(tmp_path,dict(config,enabled=False),expected=None)
    save_config(tmp_path,dict(config,enabled=False),expected=raw)
    assert read_attribute_pair_config(tmp_path) is None
    raw=config_snapshot(tmp_path)
    save_config(tmp_path,config,expected=raw)
    # A managed migration and training export both retain the sample.
    migrate_legacy_project(tmp_path,"2.14.2")
    assert profile_path(tmp_path).with_name("attribute_pair_profile.json").is_file()
    assert read_attribute_pair_config(tmp_path)==config
    staging=tmp_path/"staging"
    copied=copy_project_context(tmp_path,staging)
    assert "project_context/attribute_pair_profile.json" in copied
    assert json.loads((staging/"project_context/attribute_pair_profile.json").read_bytes())==config


def test_batch_preserves_existing_and_unsaved_current_and_never_falls_back(tmp_path,monkeypatch):
    image,profile=fixture()
    with image:
        for i in range(3):
            image.save(tmp_path/f"{i}.png")
    pages=[tmp_path/f"{i}.png" for i in range(3)]
    pages[1].with_suffix(".pdic").write_bytes(b"existing manual")
    config=validated_import(json.dumps(profile).encode())
    captured={}
    app=NS(project=NS(images=pages,root=tmp_path),settings=NS(),
           current_index=0,entries=[object()],review_window=None,
           status_var=NS(set=lambda x:None),pages_tuple=lambda i:(str(i),"@","@"))
    def start(title,items,worker,done,**kw):
        captured.update(items=items,worker=worker,kwargs=kw)
        return True
    app._start_batch_task=start
    monkeypatch.setattr(batch.messagebox,"askyesno",lambda *a,**kw:True)
    monkeypatch.setattr(batch,"read_attribute_pair_config",lambda root:None)
    assert batch.run_attribute_pair_batch(app,[0,1,2,2],config)
    assert captured["items"]==[2]
    assert captured["kwargs"]["flush_deferred_save"] is False
    assert captured["kwargs"]["allow_page_navigation"] is False
    # External disable of a frozen config must not invoke legacy ordinary.
    result=captured["worker"](2,1,1)
    assert result["status"]=="review_required" and "不会退回旧画线" in result["error"]
    assert not pages[2].with_suffix(".pdic").exists()
    assert pages[1].with_suffix(".pdic").read_bytes()==b"existing manual"
