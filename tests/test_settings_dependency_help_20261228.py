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
    from picture_capture.ui.compact_layout_profile_menu import COMPACT_FIELD_HELP
    for field in ("columns", "start_y", "manual_x", "column_width", "gutter",
                  "character_height", "row_padding"):
        assert "当前页才临时采用检测" in COMPACT_FIELD_HELP[field]
        assert "不会写回项目基准" in COMPACT_FIELD_HELP[field]
    assert "此参数目前没有逐页自动更新策略" in source


def test_profile_percent_and_ab_controls_explain_their_activation_modes():
    source = (BASE / "ui" / "compact_layout_profile_menu.py").read_text(encoding="utf-8")
    assert "仅当页眉模式选择“有页眉，排除固定区域”时可编辑" in source
    assert "仅当页尾模式选择“有页尾，排除固定区域”时可编辑" in source
    assert "页边内容模式选择“左侧固定”或“右侧固定”时可编辑" in source
    assert "页边内容模式选择“A/B 页外侧交替”或“A/B 页内侧交替”时可编辑" in source
    assert 'profile_buttons.get("profile_first_page_variant")' in source
    assert 'first.configure(state="readonly" if app.settings.profile_page_pair_mode == "alternate"' in source
    assert "页面配对模式为 A/B 交替（alternate）时可编辑" in source
