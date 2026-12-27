"""Regression checks for disabled-state explanations in Settings and compact Profile UI."""
from pathlib import Path

from picture_capture.ui.settings.help_catalog import CHECK_HELP

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "src" / "picture_capture"


def test_every_reduced_image_child_explains_why_it_is_disabled():
    for name in (
        "layout_scale_columns",
        "layout_scale_column_width",
        "layout_scale_gutter",
        "layout_scale_start_y",
        "layout_scale_manual_x",
        "layout_scale_character_height",
        "layout_scale_row_padding",
    ):
        description = CHECK_HELP[name]
        assert "按原图尺寸自动缩图" in description
        assert "总开关关闭时" in description
        assert "勾选状态保留" in description


def test_compact_layout_menu_explains_dependent_control_states():
    source = (BASE / "ui" / "compact_layout_profile_menu.py").read_text(encoding="utf-8")
    assert "app._attach_tooltip(" in source
    assert "关闭时下方自动更新复选项会禁用" in source
    assert "下方7项仅在开启“按图片大小缩图（实验）”时可选" in source
    assert "当前页才临时采用检测值" in source
    assert "此参数目前没有逐页自动更新策略" in source


def test_profile_percent_and_ab_controls_explain_their_activation_modes():
    source = (BASE / "ui" / "compact_layout_profile_menu.py").read_text(encoding="utf-8")
    assert "仅当页眉模式选择“有”时可编辑" in source
    assert "仅当页尾模式选择“有”时可编辑" in source
    assert "页边内容模式选择“左”或“右”时可编辑" in source
    assert "页边内容模式选择“外”或“内”时可编辑" in source
    assert "页面配对模式为 A/B 交替（alternate）时可编辑" in source
