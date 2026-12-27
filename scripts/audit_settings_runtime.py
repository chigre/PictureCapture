"""Repository-wide static audit of persisted AppSettings and decision literals.

Usage: python scripts/audit_settings_runtime.py --out docs/audits/generated
Reads every Python module under src/picture_capture, without importing GUI/OCR.
Reports are heuristic: dynamic getattr, variable aliases and UI builders still
require runtime validation. Never label a heuristic absence an unused setting.
"""
from __future__ import annotations

import argparse
import ast
import csv
import json
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src" / "picture_capture"
SCHEMA = PACKAGE / "ui" / "settings" / "schema.py"
HELP_CATALOG = PACKAGE / "ui" / "settings" / "help_catalog.py"
# The single physical AppSettings field schema lives under Profile; models.py
# re-exports that identical class object for its historical public/pickle API.
MODELS = PACKAGE / "profile" / "settings_model.py"

# These are *actual* SettingsDialog groups, not arbitrary occurrences of
# field names in the schema. A field may appear in several task-specific pages.
GROUP_TO_PATH = {
    "COMMON_FIELDS": "设置中心/常用/版面参数",
    "NORMAL_COMMON_FIELDS": "设置中心/普通画线/常用",
    "NORMAL_ADVANCED_FIELDS": "设置中心/普通画线/高级（折叠）",
    "NORMAL_CHECKS": "设置中心/普通画线/行为",
    "OCR_COMMON_FIELDS": "设置中心/OCR画线/常用",
    "OCR_COMMON_CHECKS": "设置中心/OCR画线/行为",
    "OCR_ADVANCED_FIELDS": "设置中心/OCR画线/高级（折叠）",
    "OCR_ADVANCED_CHECKS": "设置中心/OCR画线/高级（折叠）",
    "SEPARATOR_Y_FIELDS": "设置中心/横线Y精修/参数",
    "SEPARATOR_Y_CHECKS": "设置中心/横线Y精修/行为",
    "DISPLAY_FIELDS": "设置中心/显示与校对/参数",
    "DISPLAY_STYLE_CHECKS": "设置中心/显示与校对/外观",
    "DISPLAY_CHECKS": "设置中心/显示与校对/行为",
    "PROJECT_RUNTIME_FIELDS": "设置中心/项目与批量/运行",
    "EXPERT_FIELDS": "设置中心/高级/版面与后端",
    "ILLUSTRATION_CHECKS": "设置中心/插图/行为",
    "ILLUSTRATION_DETECTION_FIELDS": "设置中心/插图/自动识别",
    "ILLUSTRATION_APPEARANCE_FIELDS": "设置中心/插图/外观",
    "PROFILE_FIELD_GROUPS": "设置中心/Project Profile/参数",
    "PROFILE_CHECKS": "设置中心/Project Profile/行为",
    "REF_BOX_STYLE_FIELDS": "设置中心/REF/原图定位框",
    "REF_BOX_CHECKS": "设置中心/REF/原图框操作",
    "REF_TEXT_LABEL_FIELDS": "设置中心/REF/文本标签",
    "REF_TEXT_LABEL_CHECKS": "设置中心/REF/文本标签显示",
    "REF_OCR_EXTRACTION_FIELDS": "设置中心/REF/OCR提取",
    "REF_BOX_GEOMETRY_FIELDS": "设置中心/REF/画框比例与图样匹配",
    "REF_BOX_GEOMETRY_CHECKS": "设置中心/REF/画框比例与图样匹配",
    # Deprecated/indirect registries are retained as *reference* evidence,
    # but cannot alone be taken as proof of a visible user control.
}
# Source-reviewed exceptions, not guesses from the absence of AST reads.
# Keep historical JSON fields; these decisions do not authorize deleting them.
REVIEWED_OWNERS = {
    "dictionary_full_name": ("metadata_only", "书名作为Profile项目元数据保存；不是OCR阈值", "profile/wizard_settings_assembly.py"),
    "dictionary_abbreviation": ("metadata_only", "简称作为Profile项目元数据保存；不是词头接受条件", "profile/wizard_settings_assembly.py"),
    "dictionary_isbn": ("metadata_only", "ISBN作为Profile元数据保存", "profile/wizard_settings_assembly.py"),
    "dictionary_index_language": ("metadata_only", "索引语言元数据；当前实际OCR语言单独由ocr_language及引擎映射决定，未证明此字段独立改变算法", "profile/wizard_settings_assembly.py"),
    "dictionary_content_language": ("metadata_only", "正文语言元数据；未证明此字段独立改变OCR模型或解析策略", "profile/wizard_settings_assembly.py"),
    "manual_y": ("unproven_runtime_consumer", "保留旧项目字段；本轮默认分支搜索仅见定义、历史说明及测试，未证实当前实际Y搜索消费者；不删除", "profile/settings_model.py"),
    "paddle_agreement_good": ("unproven_runtime_consumer", "旧OCR一致性高阈值字段；本轮默认分支搜索仅见定义，未找到直接算法读取；动态访问仍需复检", "profile/settings_model.py"),
    "paddle_agreement_warn": ("unproven_runtime_consumer", "旧OCR一致性警戒阈值字段；本轮默认分支搜索仅见定义，未找到直接算法读取；动态访问仍需复检", "profile/settings_model.py"),
    "marker_height": ("display_only", "词头线绘制宽度经overlay_scale转换，不改PDIC标记坐标", "ui/entry_overlay_builder.py"),
    "headword_marker_opacity": ("display_only", "词头线显示alpha，0–100；不改变词头识别或切图", "ui/entry_overlay_builder.py"),
    "headword_marker_color": ("display_only", "词头线绘制颜色", "ui/entry_overlay_builder.py"),
    "show_headword_markers": ("display_only", "主画布横线可见性，优先读取当前快捷布尔控件", "ui/entry_overlay_builder.py"),
    "show_main_entry_labels": ("display_only", "关闭时隐藏词头编辑、序号和OCR控件，但保留可操作删除按钮", "ui/entry_overlay_builder.py"),
    "main_entry_font_family": ("display_only", "主画布词头编辑器字体族，按系统/OCR语言解析", "ui/entry_overlay_builder.py"),
    "main_entry_font_bold": ("display_only", "主画布词头编辑器粗体", "ui/entry_overlay_builder.py"),
    "main_entry_font_italic": ("display_only", "主画布词头编辑器斜体", "ui/entry_overlay_builder.py"),
    "main_entry_width_chars": ("display_only", "主画布编辑框横排宽字符数，竖排高字符数，至少4", "ui/entry_overlay_builder.py"),
    "main_entry_x_ratio": ("display_only", "编辑框锚点相对当前栏位置，经阅读变换和缩放映射到源画布；不改词头源坐标", "ui/entry_overlay_builder.py"),
    "review_main_show_ocr_choices": ("display_only", "主画布词头OCR候选菜单显示开关；不改变引擎选择本身", "ui/entry_overlay_builder.py"),
    "guide_width": ("display_only", "栏路径显示宽度经overlay_scale换算", "ui/main_canvas_render_workflow.py"),
    "guide_opacity": ("display_only", "栏路径显示alpha，0–100", "ui/main_canvas_render_workflow.py"),
    "guide_color": ("display_only", "栏路径颜色", "ui/main_canvas_render_workflow.py"),
    "page_section_color": ("display_only", "SECTION显示线颜色，非几何阈值", "ui/main_canvas_render_workflow.py"),
    "page_section_width": ("display_only", "SECTION显示宽度按overlay_scale调整", "ui/main_canvas_render_workflow.py"),
    "show_page_sections": ("display_only", "控制SECTION可见性，编辑状态仍显示", "ui/main_canvas_render_workflow.py"),
    "show_column_guides": ("display_only", "栏参考线显示开关，快捷控件优先", "ui/main_canvas_render_workflow.py"),
    "paddle_show_candidate_checkboxes": ("display_only", "候选复选框可见性，不直接改变算法接受结果", "ui/main_canvas_render_workflow.py"),
    "show_rulers": ("display_only", "标尺可见性，快捷控件优先，仍受当前画布模式限制", "ui/controllers/canvas.py"),
    "ruler_color": ("display_only", "标尺绘制颜色", "ui/controllers/canvas.py"),
    "hide_overlays": ("display_only", "打开项目时恢复hide_var，控制画布叠加层，不删除标注", "ui/project_session_workflow.py"),
    "polygon_mode": ("display_only", "打开项目时恢复polygon_var插图区域显示；与独立polygon_draw编辑状态区分", "ui/project_session_workflow.py"),
    "page_list_show_lined": ("compatibility_storage", "已画线列固定存在，应用列配置时写回True；旧False不会隐藏此列", "ui/page_index_workflow.py"),
    "page_list_show_fill_status": ("display_only", "可选填词状态列，打开项目时加载，列变动时保存", "ui/page_index_workflow.py"),
    "page_list_show_illustrations": ("display_only", "可选插图状态列，打开项目时加载，列变动时保存", "ui/page_index_workflow.py"),
    "page_bookmarks": ("workflow_control", "按页面stem保存/切换书签，排序后保存项目；非检测输入", "ui/page_index_workflow.py"),
    "page_list_show_thumbnails": ("display_only", "页面缩略图控制器加载并切换显示；不影响扫描文件", "ui/page_thumbnails.py"),
    "page_list_thumbnail_size": ("display_only", "缩略图控制器规范化宽度，改变时清图像缓存并刷新", "ui/page_thumbnails.py"),
    "batch_interval": ("operational_control", "自动保存开启时安排下一次tick，秒×1000且至少1ms；不是OCR引擎的等待参数", "ui/main_pdic_persistence.py"),
    "draw_performance_profile": ("diagnostic_only", "批量检测设置环境变量，启用墙钟/阶段耗时记录及报告；非词头评分", "ui/detection_batch_execution.py"),
    "reuse_prepared_analysis": ("experimental_runtime_control", "批次环境开关为1且无额外ink_mask、RGB、分析强度相同时复用准备图；真实PDIC等价未证明", "preprocess/analysis_image.py"),
    "main_entry_font_size": ("display_only", "基础字号至少5；可按显示页宽/1400缩放", "ui/overlay_layout_helpers.py"),
    "main_entry_follow_zoom": ("display_only", "控制主词头字号是否随显示页宽缩放", "ui/overlay_layout_helpers.py"),
    "main_entry_default_color": ("display_only", "未开启OCR置信度背景时的基础编辑框颜色；另有词表状态着色", "ui/main_entry_actions.py"),
    "review_main_show_ocr_background": ("display_only", "主画布编辑框是否采用置信度背景，不改变置信度值", "ui/main_entry_actions.py"),
    "crop_preview_font_family": ("display_only", "切图预览标签字体族，系统/OCR语言解析", "crop/preview_display_settings.py"),
    "crop_preview_font_size": ("display_only", "基础字号至少5，按显示页宽/1400或固定字号", "crop/preview_display_settings.py"),
    "crop_preview_font_bold": ("display_only", "预览标签粗体", "crop/preview_display_settings.py"),
    "crop_preview_font_italic": ("display_only", "预览标签斜体", "crop/preview_display_settings.py"),
    "crop_preview_follow_zoom": ("display_only", "预览标签字号是否跟随缩放，独立于主编辑器", "crop/preview_display_settings.py"),
    "review_zoom_percent": ("display_only", "≤0自动缩放，否则恢复显式百分比；校对操作范围20–250%", "ui/review_window_initialization.py"),
    "review_entry_font_family": ("display_only", "原词头校对字体族，与简体伴随字段独立", "ui/review_window_initialization.py"),
    "review_entry_font_size": ("display_only", "经校对编辑器字号策略初始化，独立于图像缩放", "ui/review_window_initialization.py"),
    "review_entry_font_bold": ("display_only", "原词头校对字体粗体", "ui/review_window_initialization.py"),
    "review_entry_font_italic": ("display_only", "原词头校对字体斜体", "ui/review_window_initialization.py"),
    "review_simplified_font_family": ("display_only", "简体伴随编辑器独立字体族", "ui/review_window_initialization.py"),
    "review_simplified_font_size": ("display_only", "简体伴随字号，设置界面限制6–96", "ui/review_window_initialization.py"),
    "review_simplified_font_bold": ("display_only", "简体伴随粗体", "ui/review_window_initialization.py"),
    "review_simplified_font_italic": ("display_only", "简体伴随斜体", "ui/review_window_initialization.py"),
    "review_ocr_compare_source": ("display_only", "初始化比较源fusion/paddle/tesseract/lens，非法回fusion；供校对及重点筛选，非运行OCR通道选择", "ui/review_window_initialization.py"),
    "review_font_semantics_version": ("migration_only", "低于2迁移明显旧大字号；后续保持固定字号语义", "profile/settings_migrations.py"),
    "ui_workflow_defaults_version": ("migration_only", "低于1一次性调整引擎默认及填词状态列，已迁移项目保留用户值", "profile/settings_migrations.py"),
    "review_entry_left_padding": ("display_only", "校对编辑框网格左留白，至少0", "ui/review_workspace_workflow.py"),
    "review_entry_vertical_padding": ("display_only", "原词头及简体伴随编辑框垂直内留白，UI初始化0–30", "ui/review_workspace_workflow.py"),
    "review_show_simplified": ("display_only", "简体伴随编辑器及网查按钮显示；隐藏不等于删除已保存简体数据", "ui/review_workspace_workflow.py"),
    "review_single_cjk_line_height": ("review_geometry_input", "显式正值优先；0按character_height及CJK语义2.5倍/其他1.6倍恢复校对切片高，按实际编辑词头单字条件使用", "ui/review_crop_geometry.py"),
    "review_regular_crop_height": ("review_geometry_input", "显式正值优先；0使用字高+非负行留白；仅校对切片，不是最终导出切图高度", "ui/review_crop_geometry.py"),
    "review_extended_crop_height_multiplier": ("review_geometry_input", "扩展预览使用解析后的倍数扩大普通校对框，受源图边界约束", "ui/review_crop_actions.py"),
    "review_digit_map": ("workflow_control", "数字替换开启时按键位映射插入配置文字，空项不执行替换；旧短列表按对应索引补齐", "ui/review_entry_actions.py"),
    "focused_review_include_ocr_mismatch": ("workflow_control", "扫描epoch固定，比较选中OCR来源与词头的归一化文本，必须有OCR文本", "ui/focused_filter_workflow.py"),
    "focused_review_include_characters": ("workflow_control", "开启后按tokens匹配词头子串；与不一致条件为OR", "ui/focused_filter_workflow.py"),
    "focused_review_exclude_single_character": ("workflow_control", "正向条件之前排除单字词头", "ui/focused_filter_workflow.py"),
    "focused_review_exclude_reference_words": ("workflow_control", "正向条件之前排除参考词表精确包含的词头", "ui/focused_filter_workflow.py"),
    "focused_review_characters": ("workflow_control", "拆分目标字符tokens，正向条件开启且无token时报错", "ui/focused_filter_workflow.py"),
    "focused_review_batch_size": ("workflow_control", "保存时夹1–500，重点校对展示批大小", "ui/focused_filter_workflow.py"),
    "focused_review_risk_queue_enabled": ("workflow_control", "固定扫描epoch风险优先队列选项，切换不即时重排正在编辑的行", "ui/focused_filter_workflow.py"),
    "focused_review_timing_enabled": ("workflow_control", "重点校对扫描epoch计时选项，不改变OCR接受阈值", "ui/focused_filter_workflow.py"),
    "focused_review_risk_witness_capture": ("diagnostic_only", "批量检测满足缓存等前置条件时记录重点校对风险证据，独立于风险队列排序", "ui/detection_batch_execution.py"),
    "wordslist_path": ("workflow_control", "参考词表文件定位与选择，路径解析后显示文件名及词表窗口；非OCR模型", "ui/review_reference_workflow.py"),
    "wordslist_locator_mode": ("workflow_control", "sorted/sequential显式优先，auto按CJK语义选择；参考词表定位而非PDIC坐标", "ui/review_reference_workflow.py"),
    "review_network_lookup_enabled": ("workflow_control", "自动网络词条查询门槛，显式force请求可以绕过自动开关", "ui/review_lookup_workflow.py"),
    "detection_method": ("runtime_switch", "普通/Paddle/combined选择本页处理路径，combined对既有标记补词，验证坐标不变", "detection/current_page_worker.py"),
    "dictionary_profile_id": ("runtime_input", "显式设置优先选择词头语法预设，侧车仅迁移或同预设同步覆盖", "profile/dictionary.py"),
    "dictionary_custom_profile_name": ("metadata_only", "custom预设的显示名称，不单独决定语法", "profile/semantics.py"),
    "profile_setup_version": ("workflow_control", "完整设置流程完成标记，草稿不冒充完成；新项目未完成时提示", "profile/wizard_persistence.py"),
    "profile_last_validated_pages": ("workflow_control", "代表页验证记录，影响完成确认；有效设置变化时清空，不等同于全部真实页面验收", "profile/wizard_persistence.py"),
    "headword_sort_mode": ("workflow_control", "传入词头排序/参考键生成，auto按语言", "ui/main_pdic_persistence.py"),
    "headword_custom_order": ("workflow_control", "自定义字符顺序传入排序键；实际依赖排序策略", "ui/main_pdic_persistence.py"),
    "headword_custom_fold_accents": ("workflow_control", "传入自定义排序键的重音折叠开关；不修改已保存词头文本", "ui/main_pdic_persistence.py"),
    "proofreading_event_capture": ("diagnostic_only", "人工校对保存时采集先前磁盘PDIC证据，成功保存后记录本地操作；非模型训练", "ui/review_entry_actions.py"),
    "keyboard_scroll_main_mode": ("workflow_control", "动态getattr读取main工作区both/arrows/pages/off，仅Canvas普通按键", "ui/keyboard_scroll.py"),
    "keyboard_scroll_review_mode": ("workflow_control", "review工作区独立模式；行编辑器只接管Page键，不夺取方向键", "ui/keyboard_scroll.py"),
    "keyboard_scroll_units": ("workflow_control", "方向键滚动单位1–10；Page键恒1页，带修饰键不拦截", "ui/keyboard_scroll.py"),
    "ref_box_width_lines": ("runtime_input", "手动单击与自动模板框共享，按max(2,字高+行留白)乘倍数、四舍五入且至少2px；自动按样本方向及页边裁定", "ref/detection.py"),
    "ref_box_height_lines": ("runtime_input", "同一行高倍数规则，自动框高度限制为页高并沿匹配图样垂直居中", "ref/detection.py"),
    "ref_box_include_guide_width": ("runtime_input", "仅自动模板定位，开启则加入实际匹配/缩放后的引导图样宽；不改变手工拖框", "ref/detection.py"),
    "ref_match_threshold": ("runtime_input", "归一化模板分数0.60–0.999，低于门槛停止搜索峰值；另有重叠抑制", "ref/detection.py"),
    "ref_match_scale_tolerance_percent": ("runtime_input", "0–50%，0仅原比例，非零七个等比尺度加两个有限宽高比变体；不是非线性展平", "ref/detection.py"),
    "ref_box_auto_attach": ("branch_specific_control", "仅手动新建框时按框中心与正文切片自动挂靠；自动模板识别仍执行归属判断；不影响已有REF", "ui/ref_box_controller.py"),
    "ref_ocr_extract_regex": ("branch_specific_control", "仅空白REF本地OCR提取；首个参与捕获组优先，无匹配/空模式保留原文，最长2000字符；非法表达式计入单框错误，不写入错误文本", "ref/ocr.py"),
    "ref_box_show": ("display_only", "非编辑状态框体可独立隐藏，编辑状态强制显示框体", "ui/ref_box_controller.py"),
    "ref_box_show_text": ("display_only", "已填文字标签独立显示，非空文字且开关开启才绘制", "ui/ref_box_controller.py"),
    "ref_box_delete_always_visible": ("display_only", "仅编辑模式允许；开启给未选框显示删除，选中框始终显示编辑与删除", "ui/ref_box_controller.py"),
    "ref_box_action_position": ("display_only", "above_right/above_left/right_side；渲染与点击使用共享布局，未知回退above_right", "ui/ref_box_controller.py"),
    "ref_box_fill_color": ("display_only", "未填或全空白REF框背景", "ui/ref_box_controller.py"),
    "ref_box_fill_opacity": ("display_only", "未填REF背景不透明度绘制时限制0–100", "ui/ref_box_controller.py"),
    "ref_box_filled_color": ("display_only", "非空文字REF背景，文字可见性不决定填充状态", "ui/ref_box_controller.py"),
    "ref_box_filled_opacity": ("display_only", "已填REF背景不透明度绘制时限制0–100", "ui/ref_box_controller.py"),
    "ref_box_text_color": ("display_only", "文字标签颜色，仅绘制", "ui/ref_box_controller.py"),
    "ref_box_font_family": ("display_only", "标签字体族经系统/OCR语言解析", "ui/ref_box_controller.py"),
    "ref_box_font_size": ("display_only", "经主画布文字字号策略及缩放计算", "ui/ref_box_controller.py"),
    "ref_box_font_bold": ("display_only", "文字标签字体粗体", "ui/ref_box_controller.py"),
    "ref_box_font_italic": ("display_only", "文字标签字体斜体", "ui/ref_box_controller.py"),
    "ref_text_label_background_color": ("display_only", "非透明标签背景颜色", "ui/ref_box_controller.py"),
    "ref_text_label_background_opacity": ("display_only", "标签背景独立限制0–100，0不绘背景", "ui/ref_box_controller.py"),
    "ref_text_label_gap": ("display_only", "标签布局间距，显示及命中区域使用布局结果", "ui/ref_box_controller.py"),
    "ref_text_label_padding": ("display_only", "标签内边距，传入文本宽度和背景bbox计算", "ui/ref_box_controller.py"),
    "preprocess_auto_deskew": ("conditional_runtime_input", "预处理配置布尔值，传入分析/导出分析；不是已有工作图的自动重写", "ui/preprocess_workflow.py"),
    "preprocess_safety_margin_px": ("conditional_runtime_input", "UI实际输入夹0–500px，传入预处理分析", "ui/preprocess_workflow.py"),
    "preprocess_geometry_mode": ("conditional_runtime_input", "auto/deskew等几何策略传入分析；未知UI标签回auto", "ui/preprocess_workflow.py"),
    "preprocess_export_canvas_enabled": ("conditional_runtime_input", "关闭统一画布时输出裁剪图；开启才计算批次统一画布", "ui/preprocess_workflow.py"),
    "preprocess_export_canvas_mode": ("conditional_runtime_input", "batch_max用最大内容加边距；custom用自定义请求尺寸且实际扩至内容所需", "ui/preprocess_workflow.py"),
    "preprocess_export_canvas_width": ("conditional_runtime_input", "统一画布custom请求宽，UI夹0–100000并由尺寸验证器核查；不足内容则扩大", "ui/preprocess_workflow.py"),
    "preprocess_export_canvas_height": ("conditional_runtime_input", "统一画布custom请求高，同宽度策略", "ui/preprocess_workflow.py"),
    "preprocess_export_margin_top": ("conditional_runtime_input", "统一画布上边距，UI夹0–100000px；不对内容重新缩放", "ui/preprocess_workflow.py"),
    "preprocess_export_margin_bottom": ("conditional_runtime_input", "统一画布下边距，参与批次最小高度", "ui/preprocess_workflow.py"),
    "preprocess_export_margin_left": ("conditional_runtime_input", "统一画布左边距，参与批次最小宽度", "ui/preprocess_workflow.py"),
    "preprocess_export_margin_right": ("conditional_runtime_input", "统一画布右边距，参与批次最小宽度", "ui/preprocess_workflow.py"),
    "preprocess_export_align_x": ("conditional_runtime_input", "统一画布内容横向left/center/right，未知标签center", "ui/preprocess_workflow.py"),
    "preprocess_export_align_y": ("conditional_runtime_input", "统一画布内容纵向top/center/bottom，未知标签top", "ui/preprocess_workflow.py"),
    "dictionary_layout_kind": ("conditional_runtime_input", "traditional/illustrated直接决定页类型；mixed读取逐页覆盖，非法回traditional", "illustration/profile.py"),
    "illustrated_page_overrides": ("conditional_runtime_input", "仅mixed按图片文件名查找，缺项或非法值回traditional", "illustration/profile.py"),
    "illustrated_primary_language": ("conditional_runtime_input", "主索引语言代码的Profile设置/校验；尚未证明参与OCR模型或导出选择，不计为算法输入", "illustration/profile.py"),
    "illustrated_ocr_top_percent": ("conditional_runtime_input", "0–40%按源图高度排除上边", "illustration/profile.py"),
    "illustrated_ocr_bottom_percent": ("conditional_runtime_input", "0–40%按源图高度排除下边", "illustration/profile.py"),
    "illustrated_ocr_side_percent": ("conditional_runtime_input", "0–40%按源图宽度对称排除两侧；ROI为空报错", "illustration/profile.py"),
    "illustrated_ocr_languages": ("conditional_runtime_input", "语言列表决定Tesseract语言包，多语必须有本地Tesseract且有有效结果；不以单语Paddle替代", "illustration/ocr.py"),
    "illustrated_grouping_mode": ("conditional_runtime_input", "strict/auto/loose传给空间行归并", "illustration/ocr.py"),
    "illustrated_group_max_lines": ("conditional_runtime_input", "1–30，传给空间行归并的最大组行数", "illustration/ocr.py"),
    "illustrated_require_review": ("workflow_control", "旧图解窗口接受OCR候选前确认是否保存为待校对；关闭跳过该确认，不等于自动验证所有文字或覆盖人工内容", "ui/illustrated_dictionary_window.py"),
    "illustrated_export_split_aliases": ("workflow_control", "传入图解索引导出split_aliases", "ui/illustrated_main_canvas.py"),
    "illustrated_history_depth": ("workflow_control", "1–200，提交时裁剪撤销栈长度并清空重做栈", "ui/illustrated_main_canvas.py"),
    "illustrated_nudge_step": ("workflow_control", "1–50源像素，Shift按10倍执行微移", "ui/illustrated_main_canvas.py"),
    "illustrated_guides_locked": ("workflow_control", "锁定辅助线创建、移动、移除及清空；不等于锁定文字对象", "ui/illustrated_main_canvas.py"),
    "illustrated_snap_grid": ("workflow_control", "移动/复制/缩放/新建吸附网格开关，与网格显示独立", "ui/illustrated_main_canvas.py"),
    "illustrated_snap_guides": ("workflow_control", "各操作是否参与辅助线吸附；与辅助线显示及锁定分别设置", "ui/illustrated_main_canvas.py"),
    "illustrated_snap_objects": ("workflow_control", "各操作是否参与可见对象边/中心吸附；隐藏对象统一排除", "ui/illustrated_main_canvas.py"),
    "illustrated_snap_tolerance": ("workflow_control", "1–50屏幕像素，按缩放转换源像素容差；也用于辅助线命中", "ui/illustrated_main_canvas.py"),
    "illustrated_grid_x": ("display_and_snap_input", "4–2000源像素；按整数除以细分数且至少1px，影响绘制及吸附", "ui/illustrated_main_canvas.py"),
    "illustrated_grid_y": ("display_and_snap_input", "4–2000源像素；同X计算规则", "ui/illustrated_main_canvas.py"),
    "illustrated_grid_subdivisions": ("display_and_snap_input", "1–16，整数细分源网格", "ui/illustrated_main_canvas.py"),
    "illustrated_grid_origin_x": ("display_and_snap_input", "0–100000源像素，X网格相位用于显示及吸附", "ui/illustrated_main_canvas.py"),
    "illustrated_grid_origin_y": ("display_and_snap_input", "0–100000源像素，Y网格相位用于显示及吸附", "ui/illustrated_main_canvas.py"),
    "illustrated_grid_visible": ("display_only", "只控制绘制；每轴网格超过密度限制不绘，吸附开关独立", "ui/illustrated_main_canvas.py"),
    "illustrated_grid_color": ("display_only", "#RRGGBB，网格颜色与白色混合近似透明度", "ui/illustrated_main_canvas.py"),
    "illustrated_grid_opacity": ("display_only", "0–100，Tk线条用与白色混色近似，不是真正图像alpha", "ui/illustrated_main_canvas.py"),
    "illustrated_guide_color": ("display_only", "#RRGGBB，仅辅助线绘制", "ui/illustrated_main_canvas.py"),
    "illustrated_guides_visible": ("display_only", "控制绘制及可见辅助线拖拽入口；不自动关闭吸附", "ui/illustrated_main_canvas.py"),
    "show_illustration_labels": ("display_only", "主画布PPP标签可独立显示，不删除PPP", "ui/main_canvas_render_workflow.py"),
    "illustration_outline_color": ("display_only", "PPP多边形轮廓及部分编辑手柄颜色", "ui/main_canvas_render_workflow.py"),
    "illustration_outline_width": ("display_only", "PPP轮廓线经显示缩放策略；不影响裁切", "ui/main_canvas_render_workflow.py"),
    "illustration_fill_color": ("display_only", "PPP区域绘制颜色，独立于轮廓", "ui/main_canvas_render_workflow.py"),
    "illustration_fill_opacity": ("display_only", "PPP区域填充透明度0–100，仅显示", "ui/main_canvas_render_workflow.py"),
    "illustration_label_border_color": ("display_only", "标签边框颜色", "ui/main_canvas_render_workflow.py"),
    "illustration_label_border_width": ("display_only", "标签highlightthickness至少0，屏幕边框", "ui/main_canvas_render_workflow.py"),
    "illustration_label_fill_color": ("display_only", "标签背景颜色", "ui/main_canvas_render_workflow.py"),
    "illustration_label_font_family": ("display_only", "标签字体族经系统及OCR语言解析", "ui/main_canvas_render_workflow.py"),
    "illustration_label_font_size": ("display_only", "标签字号按view_scale缩放且至少7", "ui/main_canvas_render_workflow.py"),
    "illustration_label_font_bold": ("display_only", "标签粗体", "ui/main_canvas_render_workflow.py"),
    "illustration_label_font_italic": ("display_only", "标签斜体", "ui/main_canvas_render_workflow.py"),
    "crop_parallel_workers": ("compatibility_storage", "仅无项目根目录时作为切图并行数回退；打开项目后由 _CropSettings.json::parallel_workers 覆盖。不是独立可见的 AppSettings 控件，也不是插图检测并行度", "crop/settings.py"),
    "image_suffix": ("project_input", "预处理提升工作图片后重新加载项目时保留图片后缀筛选，非导出重编码格式", "ui/preprocess_workflow.py"),
    "columns": ("runtime_input", "名义几何至少1栏；实际检测fixed分支另限制1–12；自动栏数可覆盖", "geometry/geometry_construction.py"),
    "manual_x": ("runtime_input", "原图/规范阅读坐标的栏起点，非负；页级注册与自动适配可能替换", "geometry/geometry_construction.py"),
    "column_width": ("runtime_input", "名义栏宽至少10px，按图像边界及相邻栏裁定实际宽度", "geometry/geometry_construction.py"),
    "gutter": ("runtime_input", "非负栏间距；用于相邻名义栏起点及可用宽度", "geometry/geometry_construction.py"),
    "start_y": ("runtime_input", "名义正文顶部限制在图像高度内；Profile/逐页适配可覆盖", "geometry/geometry_construction.py"),
    "bottom_y": ("runtime_input", "仅crop_to_bottom_y且设置大于top时限制底部；否则整页底部", "geometry/geometry_construction.py"),
    "crop_to_bottom_y": ("runtime_input", "启用有效bottom_y才限制名义正文底部；Profile页尾模式决定逐页有效值", "geometry/geometry_construction.py"),
    "follow_column_deformation": ("runtime_input", "关闭时直接名义几何，无像素追踪；开启才分析并跟踪栏路径", "geometry/geometry_construction.py"),
    "column_start_offsets": ("runtime_input", "按栏读取像素偏移，缺项/非法项为0，按图像边界与相邻栏空间约束；极端空间不足仍需另测", "geometry/column_offsets.py"),
    "column_track_radius": ("dependent_control", "跟踪开启后，按有效栏宽0.1–50%换算搜索半径且至少8px", "geometry/column_tracking_math.py"),
    "column_track_block_height": ("dependent_control", "跟踪开启后，按正文高0.1–25%换算分块高度且至少30px", "geometry/column_tracking_math.py"),
    "column_track_max_step": ("dependent_control", "跟踪开启后，按分块高度0.1–50%换算步间最大允许偏移且至少1px；拒绝过大跳变", "geometry/column_tracking_math.py"),
    "layout_writing_mode": ("runtime_input", "阅读语义决定横/竖排Profile边界与引擎语言/PSM等；与内部变换一起生成", "profile/semantics.py"),
    "layout_text_direction": ("runtime_input", "阅读方向与writing_mode共同决定Profile阅读选项；影响兼容的CJK复合词头策略", "profile/semantics.py"),
    "layout_columns_policy": ("branch_specific_control", "fixed分支用配置栏数（1–12）；detect由检测决定；自动栏数可强制detect", "layout/detector_legacy.py"),
    "layout_column_separator_mode": ("branch_specific_control", "影响栏间持续竖线检测与固定栏前缘搜索；absent与present策略不同", "layout/detector_legacy.py"),
    "analysis_threshold_mode": ("branch_specific_control", "fixed使用RGB和阈值/3，adaptive局部背景，其他Otsu；VB锚点独立使用固定RGB和", "ordinary/ink_threshold.py"),
    "body_indent": ("branch_specific_control", "VB支持窗以body_indent和2倍值取样；也参与形变跟踪右侧范围", "ordinary/legacy_page_detection.py"),
    "character_height": ("branch_specific_control", "VB行高由字高加row_padding决定；也为布局与切图尺度先验", "ordinary/legacy_page_detection.py"),
    "row_padding": ("branch_specific_control", "VB行高组成；切图按绝对值上下扩展；自动适配须有实测", "ordinary/legacy_page_detection.py"),
    "horizontal_tolerance": ("branch_specific_control", "VB沿阅读方向从实际栏边向内逐像素搜索到容差上限", "ordinary/legacy_page_detection.py"),
    "darkness_threshold": ("branch_specific_control", "VB固定RGB三通道和0–765；固定Layout灰度模式除以3", "ordinary/legacy_page_detection.py"),
    "dark_area_percent": ("branch_specific_control", "VB锚点支持亮度限制1–100；非普适图像暗区面积百分比", "ordinary/legacy_page_detection.py"),
    "row_step_multiplier": ("branch_specific_control", "VB确认锚点后的跳步倍率0.5–3，至少推进2px", "ordinary/legacy_page_detection.py"),
    "analysis_left": ("branch_specific_control", "与analysis_right组成有效非负X范围；仅right>left时生效", "ordinary/legacy_page_detection.py"),
    "analysis_right": ("branch_specific_control", "与analysis_left组成有效非负X范围，按图像边界裁定", "ordinary/legacy_page_detection.py"),
    "ordinary_right_divisor": ("branch_specific_control", "VB搜索横向长度约栏宽×0.98/divisor；divisor至少1；独立于显示与切图百分比", "ordinary/legacy_separator_search.py"),
    "upward_ratio": ("branch_specific_control", "VB向上搜索行高/ratio，ratio至少0.1且至少1px", "ordinary/legacy_separator_search.py"),
    "white_threshold_high": ("branch_specific_control", "VB亮度评分0–1000高阈值；与低阈值倒置时交换", "ordinary/legacy_separator_search.py"),
    "white_threshold_low": ("branch_specific_control", "VB亮度评分0–1000回退低阈值；搜索由高至低步进2", "ordinary/legacy_separator_search.py"),
    "whitespace_adjustment": ("branch_specific_control", "VB额外白行居中与回退位置修正；非负整数", "ordinary/legacy_separator_search.py"),
    "physical_row_projection_width_percent": ("runtime_input", "单栏宽10–100%；7字宽与96px下限在实际栏宽内生效；100%不越栏", "design/page_design.py"),
    "right_ratio": ("display_only", "仅显示横线及辅助范围按栏宽1–100%；不改切图宽度或PDIC坐标", "ui/overlay_layout_helpers.py"),
    "crop_width_percent": ("runtime_input", "实际切图宽按栏宽1–100%；不受显示right_ratio支配", "crop/line_box_geometry.py"),
    "right_ratio_percent_version": ("migration_only", "版本<1迁移旧VB分母至ordinary_right_divisor并转换显示比例；非运行时阈值", "profile/settings_migrations.py"),
    "layout_behavior_defaults_version": ("migration_only", "版本<1一次性重置manual_columns及跟踪默认值，随后保留用户设置", "profile/settings_migrations.py"),
    "profile_symbol_role_semantics_version": ("migration_only", "版本<1一次性修正CJK括号角色及模板归属", "profile/settings_migrations.py"),
    "ordinary_compound_head_enabled": ("conditional_runtime_input", "手动启用仅兼容CJK横排LTR、无缩进、identity及单字结构的页面", "ordinary/compound_heads.py"),
    "ordinary_compound_head_auto_enabled": ("conditional_runtime_input", "手动模式未选且兼容时尝试自动策略；混合词头结构拒绝独占路由", "ordinary/compound_heads.py"),
    "ordinary_compound_head_min_height_ratio": ("conditional_runtime_input", "严格复合头最小高度倍率0.90–1.60；受两行属性及其他独立证据限制", "ordinary/compound_heads.py"),
    "ordinary_compound_head_lane_width_ratio": ("conditional_runtime_input", "左侧采样带倍率1.30–2.20，同时改变右侧属性区起点", "ordinary/compound_heads.py"),
    "paddle_refine_separator_y": ("runtime_switch", "自动局部谷精修和原图白缝检查共用开关；主动贴墨顶独立", "refinement/separator_y.py"),
    "separator_y_ink_safe_max_fraction": ("dependent_control", "开启自动精修后白缝二次搜索以粗Y为锚，输入0.01–0.30行高，半径至少1px并受下界限制", "refinement/ink_safe_separator.py"),
    "separator_y_ink_safe_ink_threshold": ("dependent_control", "白缝检查灰度小于阈值视为墨迹；整数0–255", "refinement/ink_safe_separator.py"),
    "separator_y_ink_safe_existing_ink_ratio": ("dependent_control", "现有Y墨迹比例≤门槛保持原位；输入0–0.20", "refinement/ink_safe_separator.py"),
    "separator_y_ink_safe_gap_ink_ratio": ("dependent_control", "候选三连续行最大墨迹比例须≤门槛；输入0–0.10", "refinement/ink_safe_separator.py"),
    "paddle_special_symbol_regex": ("branch_specific_control", "实际候选过滤读取special_pattern：旧词后规则参与structural_cue，新版在marker_prefix_enabled时参与front_structure_cue及评分；解析、内部符号与其他接受门槛仍独立", "ocr/candidate_filter.py"),
    "profile_headword_tuning_level": ("preset_seed", "-2至2，Profile重设时按策略调整底层阈值；不是每次运行再叠加的独立阈值", "profile/semantics.py"),
    "ocr_language": ("shared_runtime_input", "词头OCR语义、Paddle语言映射、Tesseract/Lens回退与CJK识别分支共享；非单一模型语言", "ocr/language_resolution.py"),
    "ocr_replace": ("branch_specific_control", "普通OCR文本读取/补词时开启替换及小写处理；关闭直接原文trim，括号清理仍可执行", "ocr/legacy_entry_text_reading.py"),
    "ocr_executable": ("branch_specific_control", "普通Tesseract调用和共享通道用于定位实际二进制；不是模型语言", "ocr/legacy_entry_text_reading.py"),
    "dictionary_body_page_range": ("operational_control", "有效正文范围用于Profile样本筛选；空值可建议范围，非法范围不静默裁剪", "profile/wizard_bootstrap.py"),
    "ordinary_auto_layout": ("dependent_control", "关闭或没有选中子项时不执行逐页检测；返回独立项目副本", "ordinary/auto_layout_policy.py"),
    "ordinary_auto_columns": ("dependent_control", "总开关和本子项均启用才覆盖本页columns；不回写项目；栏数自动检测时强制detect策略", "ordinary/auto_layout_policy.py"),
    "ordinary_auto_start_y": ("dependent_control", "总开关和本子项均启用才覆盖本页start_y；不回写项目；其他字段保留项目值", "ordinary/auto_layout_policy.py"),
    "ordinary_auto_manual_x": ("dependent_control", "总开关和本子项均启用才覆盖本页manual_x；不回写项目；其他字段保留项目值", "ordinary/auto_layout_policy.py"),
    "ordinary_auto_column_width": ("dependent_control", "总开关和本子项均启用才覆盖本页column_width；不回写项目；其他字段保留项目值", "ordinary/auto_layout_policy.py"),
    "ordinary_auto_gutter": ("dependent_control", "总开关和本子项均启用才覆盖本页gutter；不回写项目；其他字段保留项目值", "ordinary/auto_layout_policy.py"),
    "ordinary_auto_character_height": ("dependent_control", "总开关和本子项均启用才覆盖本页character_height；不回写项目；其他字段保留项目值", "ordinary/auto_layout_policy.py"),
    "ordinary_auto_row_padding": ("dependent_control", "总开关和本子项均启用才覆盖本页row_padding；不回写项目；必须有实测行留白来源", "ordinary/auto_layout_policy.py"),
    "layout_scale_enabled": ("conditional_runtime_input", "缩图实验限长边≥3000px且identity；环境变量覆盖项目开关", "layout/scale_experiment.py"),
    "layout_scale_columns": ("dependent_control", "仅实际缩图时选择恢复后检测columns或保留项目值；不缩放源PDIC", "layout/scale_experiment.py"),
    "layout_scale_column_width": ("dependent_control", "仅实际缩图时选择恢复后检测column_width或保留项目值；不缩放源PDIC", "layout/scale_experiment.py"),
    "layout_scale_gutter": ("dependent_control", "仅实际缩图时选择恢复后检测gutter或保留项目值；不缩放源PDIC", "layout/scale_experiment.py"),
    "layout_scale_start_y": ("dependent_control", "仅实际缩图时选择恢复后检测start_y或保留项目值；不缩放源PDIC", "layout/scale_experiment.py"),
    "layout_scale_manual_x": ("dependent_control", "仅实际缩图时选择恢复后检测manual_x或保留项目值；关闭清空检测栏边界与分隔线", "layout/scale_experiment.py"),
    "layout_scale_character_height": ("dependent_control", "仅实际缩图时选择恢复后检测character_height或保留项目值；不缩放源PDIC", "layout/scale_experiment.py"),
    "layout_scale_row_padding": ("dependent_control", "仅实际缩图时选择恢复后检测row_padding或保留项目值；不缩放源PDIC", "layout/scale_experiment.py"),
    "profile_header_mode": ("dependent_control", "横排present覆盖start_y并关闭自动横线；auto开启自动横线；present另遮罩分析图", "profile/semantics.py"),
    "profile_footer_mode": ("dependent_control", "横排present覆盖bottom_y并启用裁切；auto/none关闭手动底边裁切", "profile/semantics.py"),
    "profile_header_percent": ("dependent_control", "present时按源图高度0–35%决定页眉边界/遮罩", "profile/semantics.py"),
    "profile_footer_percent": ("dependent_control", "present时按源图高度0–35%决定页尾边界/遮罩", "profile/semantics.py"),
    "profile_side_content_mode": ("dependent_control", "none无页边排除；left/right固定；outer/inner按AB变体", "profile/semantics.py"),
    "profile_page_pair_mode": ("dependent_control", "非alternate固定A；alternate按项目页序交替", "profile/semantics.py"),
    "profile_first_page_variant": ("dependent_control", "仅alternate时决定首张A/B", "profile/semantics.py"),
    "profile_side_percent": ("dependent_control", "left/right用通用值，outer/inner优先AB专属值；0–30%", "profile/semantics.py"),
    "profile_side_percent_a": ("dependent_control", "outer/inner A页宽度比例0–30%", "profile/semantics.py"),
    "profile_side_percent_b": ("dependent_control", "outer/inner B页宽度比例0–30%", "profile/semantics.py"),
    "profile_parser_controls_version": ("versioned_policy", "版本≥1使用显式解析开关；旧版按Profile预设", "ocr/lemma_parser.py"),
    "profile_allow_ordinary_left_edge": ("dependent_control", "显式普通解析入口；成功编号前缀是例外", "ocr/lemma_parser.py"),
    "profile_allow_numbered_prefix": ("dependent_control", "显式编号前缀解析及前缀结构证据", "ocr/lemma_parser.py"),
    "profile_allow_marker_prefix": ("dependent_control", "显式符号前缀解析及独立库存角色", "ocr/lemma_parser.py"),
    "profile_headword_script_guard_version": ("dependent_control", "≥1才允许脚本保护开关生效", "ocr/headword_script.py"),
    "profile_headword_script_guard_enabled": ("dependent_control", "版本≥1时核查已解析Han/Kana/Hangul与语义语言；非通用语言分类", "ocr/headword_script.py"),
    "profile_tail_structure_version": ("dependent_control", "版本0选择POS/屈折/描述；≥1启用各显式证据家族", "ocr/visual_rescue_policy.py"),
    "profile_tail_allow_pos": ("dependent_control", "显式词后版本≥1且确有pos证据才参与；不保证独立接受；受用户POS规则许可", "ocr/visual_rescue_policy.py"),
    "profile_tail_allow_inflection": ("dependent_control", "显式词后版本≥1且确有inflection证据才参与；不保证独立接受", "ocr/visual_rescue_policy.py"),
    "profile_tail_allow_variant": ("dependent_control", "显式词后版本≥1且确有variant证据才参与；不保证独立接受", "ocr/visual_rescue_policy.py"),
    "profile_tail_allow_pronunciation": ("dependent_control", "显式词后版本≥1且确有pronunciation证据才参与；不保证独立接受", "ocr/visual_rescue_policy.py"),
    "profile_tail_allow_descriptor": ("dependent_control", "显式词后版本≥1且确有descriptor证据才参与；不保证独立接受", "ocr/visual_rescue_policy.py"),
    "profile_tail_allow_visual_rescue": ("dependent_control", "显式词后版本普通视觉补救复用可见粗体及置信度，左缘与语义保护仍在", "ocr/visual_rescue_policy.py"),
    "profile_symbol_inventory_version": ("dependent_control", "≥1读取保存库存与lane选项，否则读取预设", "ocr/symbol_inventory.py"),
    "profile_entry_marker_symbols": ("dependent_control", "保存版本且独立库存和前缀角色均开启才读取", "ocr/symbol_inventory.py"),
    "profile_bracket_open_symbols": ("dependent_control", "保存版本且括号角色启用才读取，独立库存关闭不影响", "ocr/symbol_inventory.py"),
    "profile_symbol_visual_rescue_enabled": ("dependent_control", "保存版本用项目视觉补救选项，旧版用预设", "ocr/symbol_inventory.py"),
    "profile_symbol_lane_required": ("dependent_control", "保存版本用项目符号位置带要求", "ocr/symbol_inventory.py"),
    "profile_symbol_lane_tolerance_percent": ("dependent_control", "保存版本夹20–120%；旧版使用预设", "ocr/symbol_inventory.py"),
    "profile_symbol_template_version": ("dependent_control", "≥1且模式非off才载入样本，之后按角色过滤", "ocr/symbol_inventory.py"),
    "profile_symbol_template_mode": ("dependent_control", "off不载入；combined/template_first供策略，非法转combined", "ocr/symbol_inventory.py"),
    "profile_symbol_template_group_mode": ("dependent_control", "role/literal匹配策略，非法转role", "ocr/symbol_inventory.py"),
    "profile_symbol_template_threshold": ("dependent_control", "夹0.35–0.95；模板不启用不产生匹配作用", "ocr/symbol_inventory.py"),
    "profile_symbol_templates_json": ("dependent_control", "模板样本载荷经解析，版本/mode/角色门槛后才供OCR库存", "visual/marker_templates.py"),
    "profile_symbol_template_debug_enabled": ("diagnostic_only", "控制Profile验证摘要模板命中数与最高分显示，不是匹配阈值", "profile/wizard_validation_diagnostics.py"),
    "profile_cjk_allow_single_headword": ("branch_specific_control", "单字专用解析和视觉候选门控；旧版解析依预设", "ocr/candidate_filter.py"),
    "profile_cjk_allow_bracketed_headword": ("branch_specific_control", "括号解析/候选与括号库存角色", "ocr/candidate_filter.py"),
    "profile_cjk_require_left_edge": ("branch_specific_control", "仅放宽CJK专用位置判断，普通词头仍需左缘", "ocr/candidate_filter.py"),
    "profile_cjk_brackets_in_body": ("branch_specific_control", "正文有括号时增加额外视觉证据要求", "ocr/candidate_filter.py"),
    "profile_cjk_require_visual_evidence": ("branch_specific_control", "单字更强视觉证据，非明确OCR括号也可要求额外证据", "ocr/candidate_filter.py"),
    "profile_cjk_right_context_enabled": ("branch_specific_control", "合适CJK单字候选的右侧稀疏上下文检查；关闭不产生此支持", "ocr/candidate_filter.py"),
    "paddle_pos_search_chars": ("branch_specific_control", "普通词后搜索长度；跨行修复另限制min(48/64,配置)", "ocr/line_structure_repairs.py"),
    "paddle_remove_syllable_separators": ("runtime_input", "普通词头归一化去音节分隔符；专用解析另有路径", "ocr/lemma_parser.py"),
    "lowercase_ocr": ("runtime_input", "普通词头归一化后小写；不宣称全部动态消费者", "ocr/lemma_parser.py"),
    "paddle_headword_regex": ("branch_specific_control", "通用词头正则；默认表达式遇Latin Profile再限制字母", "ocr/pos_cue_policy.py"),
    "paddle_pos_regex": ("branch_specific_control", "无Profile时采用项目正则；提供Profile时用其pos_regex", "ocr/pos_cue_policy.py"),
    "paddle_language": ("raw_input_and_cache", "显式模型语言优先，否则挑复合OCR语言的首个已识别映射；参与引擎与缓存", "ocr/language_resolution.py"),
    "tesseract_language": ("conditional_runtime_input", "独立语言包非空优先，回退词头语言及eng；参与引擎键", "models.py"),
    "paddle_lens_language": ("legacy_fallback", "优先词头ocr_language；仅为空时用旧Lens语言", "ocr/page_detection.py"),
    "paddle_lens_timeout": ("dependent_control", "实际Lens调用时有效；API最低10秒，0不是禁用", "ocr/engines.py"),
    "paddle_lens_default_confidence": ("dependent_control", "缺真实置信度时用配置，底层夹0–1；0为有效值", "ocr/channel_engine_execution.py"),
    "illustration_detect_gray_threshold": ("runtime_input", "自适应墨迹掩膜OR固定灰度，另用于跨栏图形", "illustration/detection.py"),
    "illustration_detect_padding": ("runtime_input", "普通边缘余量，转换源像素且有下限", "illustration/detection.py"),
    "illustration_detect_right_padding": ("runtime_input", "右侧余量，转换源像素", "illustration/detection.py"),
    "illustration_detect_min_occupancy_percent": ("runtime_input", "连通区域墨迹占bbox比例筛选，不是旧面积阈值", "illustration/detection.py"),
    "illustration_detect_min_width": ("runtime_input", "最小候选宽，按所选单位计算分析像素", "illustration/candidate_size.py"),
    "illustration_detect_min_height": ("runtime_input", "最小候选高，按所选单位计算分析像素", "illustration/candidate_size.py"),
    "illustration_detect_size_unit": ("runtime_input", "%按分析图对应维度换算；px直接使用分析像素", "illustration/candidate_size.py"),
    "illustration_detect_parallel_workers": ("operational_control", "插图批处理worker上限夹0–8；不直接改变候选阈值", "ui/controllers/illustration.py"),
    "analysis_denoise_enabled": ("dependent_control", "共享降噪总开关，关闭忽略强度", "preprocess/adaptive_denoise.py"),
    "analysis_denoise_strength": ("dependent_control", "开启时显式强度优先，未配置读环境变量，非法值auto", "preprocess/adaptive_denoise.py"),
    "layout_denoise_enabled": ("runtime_switch", "reliability identity路径独立斑点清理；非identity走legacy", "layout/reliability.py"),
    "layout_mask_illustrations": ("dependent_control", "开启才创建临时白化Layout分析图；不修改原始扫描", "layout/illustration_mask.py"),
    "layout_mask_illustrations_use_existing": ("dependent_control", "白化开启时只读复用PPP；缺失跳过不偷偷重识别", "layout/illustration_mask.py"),
    "ocr_resume_completed_pages": ("operational_control", "Paddle/combined非强制批次读取可信检查点；强制重跑可更新", "ui/detection_batch_execution.py"),
    "separator_y_max_shift_ratio": ("branch_specific_control", "手动贴墨顶最大偏移行高×0–1.5；0不移动；Layout适配器另有至少3px移动护栏及compound保护；OCR普通谷值/CJK自适应/白隙保护不共用此上限", "refinement/top_edge.py"),
    "paddle_separator_safety_px": ("branch_specific_control", "贴墨顶安全间隔至少1px；其他精修路径另有实现", "refinement/top_edge.py"),
    "paddle_separator_search_ratio": ("branch_specific_control", "贴墨顶搜索半径按行高×0.05–0.80且至少2px", "refinement/top_edge.py"),
    "paddle_separator_band_radius": ("branch_specific_control", "贴墨顶仅>0启用三行连接；其他精修路径可能另有意义", "refinement/top_edge.py"),
    "paddle_separator_column_margin": ("shared_branch_specific_control", "局部ROI排除最多栏宽1/4；贴墨顶全栏核验最多1/10", "ocr/boundary_measurements.py"),
    "paddle_separator_roi_width_ratio": ("shared_branch_specific_control", "局部ROI夹10–100%，窄栏回退；贴墨顶仍全栏核验墨迹", "ocr/boundary_measurements.py"),
    "illustration_detect_min_area_percent": ("compatibility_storage", "旧插图面积阈值；现行候选使用宽、高和墨迹占比", "illustration/candidate_size.py"),
    "focused_review_page_range": ("compatibility_storage", "旧独立校对页码；现用主界面指定范围", "profile/settings_model.py"),
    "manual_columns": ("compatibility_storage", "旧手动分栏模式；当前逐页适配由 ordinary_auto_layout 及子项控制", "ordinary/auto_layout_policy.py"),
    "paddle_band_width": ("compatibility_storage", "旧固定OCR带宽；当前按检测栏宽比例取样", "ocr/column_band_sampling.py"),
    "paddle_device": ("machine_local_replacement", "项目JSON值仅兼容；原始OCR签名及引擎初始化共用本机设备解析；Paddle关闭时不探测设备", "ocr/paddle_engine_lifecycle.py"),
    "ocr_engine": ("legacy_fallback", "共享文字OCR旧调用回退；OCR画线没有有效引擎时明确报错", "ocr/channel_policy.py"),
    "separator_y_ink_safe_gap": ("compatibility_storage", "旧独立白缝开关；自动Y精修与核验由同一开关控制", "refinement/separator_y.py"),
    "profile_symbol_inventory_enabled": ("role_specific_control", "独立入口符号库存开关，括号词头单独控制", "ocr/symbol_inventory.py"),
    "profile_cjk_right_context_width_percent": ("dependent_control", "仅大字单字右侧辅助检测使用", "ocr/candidate_filter.py"),
    "profile_tail_require_selected": ("dependent_control", "普通左缘词后证据要求；强前缀和允许的视觉补救是例外", "ocr/candidate_filter.py"),
    "paddle_band_width_ratio": ("conditional_runtime_input", "普通OCR带按有效栏宽取样；显式source_width绕过比例，24px最小带宽可能吞掉小幅调整", "ocr/column_band_sampling.py"),
    "paddle_band_left_margin": ("runtime_input", "带宽外加左余量，同时参与候选带坐标换算与词头左缘门槛；不同于左缘容差", "ocr/column_band_sampling.py"),
    "paddle_left_tolerance": ("runtime_input", "与左余量相加构成带内左缘位置上限，不改变OCR图像取样宽度", "ocr/candidate_filter.py"),
    "paddle_rec_score_threshold": ("runtime_input", "结构修复后先过滤OCR置信度；显式Profile的视觉补救复用此阈值", "ocr/candidate_filter.py"),
    "paddle_min_candidate_score": ("branch_specific_control", "普通候选综合分数门槛；CJK大字专用接受与显式文本规则另有路径；仲裁LOW_PARSER_SCORE固定5.5是独立校对风险信号，不等于接受门槛", "ocr/candidate_filter.py"),
    "paddle_height_ratio": ("runtime_input", "一般大字证据；显式Profile普通视觉补救不另设字高阈值；CJK专用条件另有常数", "ocr/candidate_filter.py"),
    "paddle_boldness_ratio": ("runtime_input", "一般粗体证据与显式Profile普通视觉补救共用；旧版补救另有更严格下限", "ocr/visual_rescue_policy.py"),
    "paddle_gap_ratio": ("runtime_input", "行高加行留白乘比例形成行前空白提示，并非独立接受门槛", "ocr/candidate_filter.py"),
    "paddle_line_merge_y_ratio": ("runtime_input", "在置信度过滤与候选评分前合并同行OCR片段；Tesseract原始合并文本也依赖本值，已加入缓存键", "ocr/candidate_filter.py"),
    "paddle_require_visual_cue": ("branch_specific_control", "普通候选要求结构或视觉证据，并非必须纯视觉；专用CJK与文本规则可另行接受", "ocr/candidate_filter.py"),
    "paddle_require_pos_or_symbol": ("legacy_fallback", "仅旧版普通词头接受与拒绝原因门槛；新版显式词后结构不再由此改变拒绝原因或仲裁入口", "ocr/candidate_filter.py"),
    "paddle_allow_strong_edge_visual_rescue": ("legacy_profile_fallback", "词后结构版本0的补救开关；显式版本改由profile_tail_allow_visual_rescue控制", "ocr/visual_rescue_policy.py"),
    "paddle_strong_edge_visual_boldness_ratio": ("legacy_profile_fallback", "版本0取旧粗度下限与可见粗度阈值×1.03的较大值；显式版本不用旧下限", "ocr/visual_rescue_policy.py"),
    "paddle_strong_edge_visual_height_ratio": ("legacy_profile_fallback", "版本0保留旧字高下限与0.75安全底线；显式版本不另设字高门槛", "ocr/visual_rescue_policy.py"),
    "paddle_strong_edge_visual_min_confidence": ("legacy_profile_fallback", "版本0取旧置信度与通用置信度较大值；显式版本复用通用阈值", "ocr/visual_rescue_policy.py"),
    "paddle_auto_header_rule": ("runtime_switch", "关闭时自动横线截断直接返回0；不是所有Profile页眉处理的总开关", "ocr/boundary_measurements.py"),
    "paddle_header_search_height": ("dependent_control", "只在自动页眉横线检测启用时决定顶部搜索区", "ocr/boundary_measurements.py"),
    "paddle_header_rule_ink_ratio": ("dependent_control", "自动页眉横线检测的行墨迹比例；有效值夹在0.05至0.98", "ocr/boundary_measurements.py"),
    "paddle_header_rule_margin": ("dependent_control", "只在检测到合格横线后增加截断距离", "ocr/boundary_measurements.py"),
    "paddle_use_paddleocr": ("runtime_switch", "现代Paddle启用；共享文字OCR允许旧单引擎回退，画线不回退", "ocr/channel_policy.py"),
    "paddle_compare_tesseract": ("overlapping_enable_control", "共享现代引擎选择由compare OR rescue启用Tesseract；诊断与补漏职责仍不同，不能直接合并", "ocr/channel_policy.py"),
    "paddle_tesseract_rescue": ("overlapping_enable_control", "共享现代引擎选择由compare OR rescue启用Tesseract；补漏选择与对照有独立职责", "ocr/channel_policy.py"),
    "paddle_enable_lens": ("conditional_runtime_input", "现代Lens须同时启用且模式非off；仅共享文字OCR允许旧引擎回退", "ocr/channel_policy.py"),
    "paddle_lens_mode": ("dependent_control", "现代共享文字OCR与画线共用模式解析；开关开启且有效非off才启用；未知模式关闭，诊断不投票；旧共享文字OCR回退另有兼容规则", "ocr/channel_policy.py"),
    "paddle_alignment_y_tolerance_ratio": ("shared_branch_specific_control", "双OCR与Lens统一2.5倍基础容差位置上限（基础至少0.35行高及4px）；普通+OCR融合夹在0.25–0.55，单汉字另有0.55下限", "ocr/page_detection.py"),
    "paddle_alignment_min_similarity": ("branch_specific_control", "双OCR及Lens近似配对使用加权得分下限max(0.34,相似度×0.76)，非空精确本地锚点不受综合分阈值限制但须满足位置上限", "ocr/pairing_arbitration.py"),
    "paddle_conflict_review_margin": ("branch_specific_control", "用于部分质量接近的冲突复核；两引擎都接受的异词冲突始终需复核，Lens本地共识另有分支", "ocr/pairing_arbitration.py"),
    "paddle_dual_ocr_arbitration": ("branch_specific_control", "有Tesseract候选时关闭会进入Paddle主导兼容路径；无Tesseract候选时仍调用仲裁函数", "ocr/page_detection.py"),
    "paddle_peer_style_rescue": ("conditional_runtime_input", "同栏样式补救显式开关，独立于通用候选评分和引擎投票", "ocr/evidence_fusion.py"),
    "ocr_lazy_tesseract_diagnostics": ("conditional_runtime_input", "仅Paddle与Tesseract均启用、无补漏及仲裁、Lens关闭且至少两条高可信结构候选时允许跳过", "ocr/lazy_secondary.py"),
    "ocr_cache_tesseract_raw": ("conditional_runtime_input", "Tesseract启用且存在缓存路径才建立原始记录缓存；按实际栏像素、投影及PSM验证，独立于Paddle签名", "ocr/page_detection.py"),
    "paddle_tesseract_psm": ("conditional_runtime_input", "横排自动4/6或竖排固定5时固定值不生效；缓存已使用实际PSM组合", "ocr/tesseract_raw_cache.py"),
    "paddle_tesseract_auto_psm": ("runtime_switch", "横排自动比较4/6或固定max(3,PSM)，竖排固定5；缓存键与实际PSM共用策略", "ocr/page_detection.py"),
    "paddle_ocr_version": ("raw_input_and_cache", "模型版本参与Paddle引擎初始化与原始缓存签名", "ocr/paddle_engine_lifecycle.py"),
    "paddle_use_textline_orientation": ("raw_input_and_cache", "文字行方向参与引擎初始化及原始缓存签名", "ocr/paddle_engine_lifecycle.py"),
    "paddle_preprocessing": ("raw_input_and_cache", "OCR输入预处理配置参与原始缓存签名；不是候选后处理规则", "ocr/paddle_raw_cache_signature.py"),
    "paddle_max_input_side": ("raw_input_and_cache", "OCR输入长边配置参与原始缓存签名；调整候选置信度不改变原始签名", "ocr/paddle_raw_cache_signature.py"),
    "layout_transform": ("derived_readonly", "内部坐标变换，只读诊断；由版面语义决定，非独立用户参数", "ui/settings/field_form_runtime.py"),
}

CUSTOM_CENTER_PATHS = {
    "ocr_engine": "设置中心/高级/旧项目兼容：单引擎回退",
    "paddle_lens_mode": "设置中心/OCR画线/Lens模式",
    "keyboard_scroll_main_mode": "设置中心/快捷键/滚动快捷键",
    "keyboard_scroll_review_mode": "设置中心/快捷键/滚动快捷键",
    "keyboard_scroll_units": "设置中心/快捷键/滚动快捷键",
    **{name: "设置中心/项目与批量/项目资料" for name in (
        "dictionary_full_name", "dictionary_abbreviation", "dictionary_isbn",
        "dictionary_index_language", "dictionary_content_language", "dictionary_body_page_range")},
    "ocr_replace": "设置中心/项目与批量/普通OCR文本处理",
    "lowercase_ocr": "设置中心/项目与批量/普通OCR文本处理",
}

REGISTRY_ONLY = {
    "FIELDS", "FIELD_GROUPS", "CHECK_GROUPS",
}
PRODUCTION_RUNTIME_PREFIX = "src/picture_capture/"
PERSISTENCE_REGRESSION = (
    "tests/test_settings_runtime_audit_20261015.py::"
    "test_every_appsettings_value_roundtrips_through_json"
)
TARGETED_RUNTIME_TESTS = {
    "review_digit_map": "tests/test_settings_runtime_audit_20261015.py::test_review_digit_map_partial_legacy_values_keep_original_key_positions",
    "ref_box_width_lines": "tests/test_ref_box_system_20261015.py::test_single_click_ref_defaults_use_character_height_plus_row_spacing",
    "ref_box_height_lines": "tests/test_ref_box_system_20261015.py::test_single_click_ref_defaults_use_character_height_plus_row_spacing",
    "ref_match_threshold": "tests/test_ref_box_system_20261015.py::test_ref_settings_validation_fails_before_mutation",
    "ref_match_scale_tolerance_percent": "tests/test_ref_box_system_20261015.py::test_ref_settings_validation_fails_before_mutation",
    "ref_box_action_position": "tests/test_ref_settings_controls_20261016.py::test_tiny_ref_action_buttons_fit_or_abstain",
    "preprocess_export_canvas_enabled": "tests/test_image_preprocessing.py::test_preprocess_export_canvas_settings_roundtrip",
    "preprocess_export_canvas_mode": "tests/test_image_preprocessing.py::test_preprocess_export_canvas_settings_roundtrip",
    "preprocess_export_canvas_width": "tests/test_image_preprocessing.py::test_preprocess_export_canvas_settings_roundtrip",
    "preprocess_export_canvas_height": "tests/test_image_preprocessing.py::test_preprocess_export_canvas_settings_roundtrip",
    "preprocess_export_margin_top": "tests/test_image_preprocessing.py::test_preprocess_export_canvas_settings_roundtrip",
    "preprocess_export_margin_bottom": "tests/test_image_preprocessing.py::test_preprocess_export_canvas_settings_roundtrip",
    "preprocess_export_margin_left": "tests/test_image_preprocessing.py::test_preprocess_export_canvas_settings_roundtrip",
    "preprocess_export_margin_right": "tests/test_image_preprocessing.py::test_preprocess_export_canvas_settings_roundtrip",
    "preprocess_export_align_x": "tests/test_image_preprocessing.py::test_preprocess_export_canvas_settings_roundtrip",
    "preprocess_export_align_y": "tests/test_image_preprocessing.py::test_preprocess_export_canvas_settings_roundtrip",
    "illustrated_snap_objects": "tests/test_illustrated_canvas_geometry_20261017.py::test_hidden_objects_are_not_snap_targets",
    "illustrated_snap_tolerance": "tests/test_illustrated_canvas_geometry_20261017.py::test_screenspace_snap_scale_and_priority",
    "column_start_offsets": "tests/test_settings_effective_runtime_phase31.py::test_column_offsets_are_independent_pixels",
    "column_track_radius": "tests/test_settings_effective_runtime_phase31.py::test_tracking_relative_dimensions",
    "column_track_block_height": "tests/test_settings_effective_runtime_phase31.py::test_tracking_relative_dimensions",
    "column_track_max_step": "tests/test_settings_effective_runtime_phase31.py::test_tracking_relative_dimensions",
    "analysis_threshold_mode": "tests/test_settings_effective_runtime_phase31.py::test_fixed_threshold_uses_rgb_sum_units",
    "physical_row_projection_width_percent": "tests/test_physical_row_projection_width_setting_20261013.py::test_projection_strip_never_exceeds_narrow_column",
    "ordinary_compound_head_enabled": "tests/test_settings_effective_runtime_phase31.py::test_compound_head_compatibility_gate",
    "ordinary_compound_head_auto_enabled": "tests/test_settings_effective_runtime_phase31.py::test_compound_head_compatibility_gate",
    "ordinary_compound_head_min_height_ratio": "tests/test_settings_effective_runtime_phase31.py::test_compound_head_compatibility_gate",
    "ordinary_compound_head_lane_width_ratio": "tests/test_settings_effective_runtime_phase31.py::test_compound_head_compatibility_gate",
    "paddle_refine_separator_y": "tests/test_ink_safe_separator_20261014.py::test_shared_refiner_is_reversible_and_does_not_change_candidate_classification",
    "ordinary_auto_layout": "tests/test_settings_effective_runtime_phase30.py::test_auto_layout_switches_and_measured_padding",
    "ordinary_auto_columns": "tests/test_settings_effective_runtime_phase30.py::test_auto_layout_switches_and_measured_padding",
    "ordinary_auto_start_y": "tests/test_settings_effective_runtime_phase30.py::test_auto_layout_switches_and_measured_padding",
    "ordinary_auto_manual_x": "tests/test_settings_effective_runtime_phase30.py::test_auto_layout_switches_and_measured_padding",
    "ordinary_auto_column_width": "tests/test_settings_effective_runtime_phase30.py::test_auto_layout_switches_and_measured_padding",
    "ordinary_auto_gutter": "tests/test_settings_effective_runtime_phase30.py::test_auto_layout_switches_and_measured_padding",
    "ordinary_auto_character_height": "tests/test_settings_effective_runtime_phase30.py::test_auto_layout_switches_and_measured_padding",
    "ordinary_auto_row_padding": "tests/test_settings_effective_runtime_phase30.py::test_auto_layout_switches_and_measured_padding",
    "layout_scale_columns": "tests/test_layout_scale_experiment_20261014.py::test_safe_default_scaled_fields",
    "layout_scale_column_width": "tests/test_layout_scale_experiment_20261014.py::test_safe_default_scaled_fields",
    "layout_scale_gutter": "tests/test_layout_scale_experiment_20261014.py::test_safe_default_scaled_fields",
    "layout_scale_start_y": "tests/test_layout_scale_experiment_20261014.py::test_safe_default_scaled_fields",
    "layout_scale_manual_x": "tests/test_layout_scale_experiment_20261014.py::test_safe_default_scaled_fields",
    "layout_scale_character_height": "tests/test_layout_scale_experiment_20261014.py::test_safe_default_scaled_fields",
    "layout_scale_row_padding": "tests/test_layout_scale_experiment_20261014.py::test_safe_default_scaled_fields",
    "profile_header_mode": "tests/test_settings_effective_runtime_phase30.py::test_page_template_modes_and_ab",
    "profile_footer_mode": "tests/test_settings_effective_runtime_phase30.py::test_page_template_modes_and_ab",
    "profile_header_percent": "tests/test_settings_effective_runtime_phase30.py::test_page_template_modes_and_ab",
    "profile_footer_percent": "tests/test_settings_effective_runtime_phase30.py::test_page_template_modes_and_ab",
    "profile_side_content_mode": "tests/test_settings_effective_runtime_phase30.py::test_page_template_modes_and_ab",
    "profile_page_pair_mode": "tests/test_settings_effective_runtime_phase30.py::test_page_template_modes_and_ab",
    "profile_first_page_variant": "tests/test_settings_effective_runtime_phase30.py::test_page_template_modes_and_ab",
    "profile_side_percent": "tests/test_settings_effective_runtime_phase30.py::test_page_template_modes_and_ab",
    "profile_side_percent_a": "tests/test_settings_effective_runtime_phase30.py::test_page_template_modes_and_ab",
    "profile_side_percent_b": "tests/test_settings_effective_runtime_phase30.py::test_page_template_modes_and_ab",
    "profile_headword_script_guard_version": "tests/test_issue562_core_leaf_round3_20261024.py::test_script_guard_decisions_and_facade_patch",
    "profile_headword_script_guard_enabled": "tests/test_issue562_core_leaf_round3_20261024.py::test_script_guard_decisions_and_facade_patch",
    "profile_tail_structure_version": "tests/test_settings_effective_runtime_phase30.py::test_each_explicit_tail_family_and_legacy_gate",
    "profile_tail_allow_pos": "tests/test_settings_effective_runtime_phase30.py::test_each_explicit_tail_family_and_legacy_gate",
    "profile_tail_allow_inflection": "tests/test_settings_effective_runtime_phase30.py::test_each_explicit_tail_family_and_legacy_gate",
    "profile_tail_allow_variant": "tests/test_settings_effective_runtime_phase30.py::test_each_explicit_tail_family_and_legacy_gate",
    "profile_tail_allow_pronunciation": "tests/test_settings_effective_runtime_phase30.py::test_each_explicit_tail_family_and_legacy_gate",
    "profile_tail_allow_descriptor": "tests/test_settings_effective_runtime_phase30.py::test_each_explicit_tail_family_and_legacy_gate",
    "profile_tail_allow_visual_rescue": "tests/test_settings_effective_runtime_phase22.py::test_visual_rescue_legacy_and_explicit_thresholds",
    "profile_symbol_inventory_version": "tests/test_settings_effective_runtime_phase30.py::test_symbol_inventory_roles_and_template_gates",
    "profile_entry_marker_symbols": "tests/test_settings_effective_runtime_phase30.py::test_symbol_inventory_roles_and_template_gates",
    "profile_bracket_open_symbols": "tests/test_settings_effective_runtime_phase30.py::test_symbol_inventory_roles_and_template_gates",
    "profile_symbol_visual_rescue_enabled": "tests/test_settings_effective_runtime_phase30.py::test_symbol_inventory_roles_and_template_gates",
    "profile_symbol_lane_required": "tests/test_settings_effective_runtime_phase30.py::test_symbol_inventory_roles_and_template_gates",
    "profile_symbol_lane_tolerance_percent": "tests/test_settings_effective_runtime_phase30.py::test_symbol_inventory_roles_and_template_gates",
    "profile_symbol_template_version": "tests/test_settings_effective_runtime_phase30.py::test_symbol_inventory_roles_and_template_gates",
    "profile_symbol_template_mode": "tests/test_settings_effective_runtime_phase30.py::test_symbol_inventory_roles_and_template_gates",
    "profile_symbol_template_group_mode": "tests/test_settings_effective_runtime_phase30.py::test_symbol_inventory_roles_and_template_gates",
    "profile_symbol_template_threshold": "tests/test_settings_effective_runtime_phase30.py::test_symbol_inventory_roles_and_template_gates",
    "paddle_headword_regex": "tests/test_issue562_core_leaf_round20_pos_20261024.py::test_profile_specific_regex_and_invalid_regex_mapping",
    "paddle_pos_regex": "tests/test_issue562_core_leaf_round20_pos_20261024.py::test_profile_specific_regex_and_invalid_regex_mapping",
    "paddle_lens_language": "tests/test_settings_effective_runtime_phase30.py::test_lens_zero_confidence_and_timeout_pass_through",
    "paddle_lens_timeout": "tests/test_settings_effective_runtime_phase30.py::test_lens_zero_confidence_and_timeout_pass_through",
    "paddle_lens_default_confidence": "tests/test_settings_effective_runtime_phase30.py::test_lens_zero_confidence_and_timeout_pass_through",
    "illustration_detect_min_width": "tests/test_settings_effective_runtime_phase30.py::test_illustration_dimensions_are_in_analysis_pixels",
    "illustration_detect_min_height": "tests/test_settings_effective_runtime_phase30.py::test_illustration_dimensions_are_in_analysis_pixels",
    "illustration_detect_size_unit": "tests/test_settings_effective_runtime_phase30.py::test_illustration_dimensions_are_in_analysis_pixels",
    "analysis_denoise_enabled": "tests/test_settings_effective_runtime_phase30.py::test_denoise_precedence",
    "analysis_denoise_strength": "tests/test_settings_effective_runtime_phase30.py::test_denoise_precedence",
    "ocr_resume_completed_pages": "tests/test_ocr_page_resume_20261014.py::test_force_refresh_bypasses_resume_but_can_write_a_new_checkpoint",
    "paddle_separator_column_margin": "tests/test_settings_effective_runtime_phase30.py::test_refinement_roi_bounds",
    "paddle_separator_roi_width_ratio": "tests/test_settings_effective_runtime_phase30.py::test_refinement_roi_bounds",
    "paddle_device": "tests/test_settings_effective_runtime_phase26.py::test_core_cache_uses_resolved_device_and_column_starts",
    "paddle_require_pos_or_symbol": "tests/test_settings_effective_runtime_phase26.py::test_explicit_tail_rejection_and_arbitration_ignore_legacy_pos_gate",
    "paddle_alignment_y_tolerance_ratio": "tests/test_settings_effective_runtime_phase23.py::test_exact_sequence_anchor_and_replace_threshold",
    "paddle_alignment_min_similarity": "tests/test_settings_effective_runtime_phase23.py::test_exact_sequence_anchor_and_replace_threshold",
    "ocr_lazy_tesseract_diagnostics": "tests/test_settings_effective_runtime_phase23.py::test_lazy_secondary_all_gates",
    "paddle_tesseract_psm": "tests/test_settings_effective_runtime_phase23.py::test_tesseract_key_tracks_effective_psms",
    "paddle_tesseract_auto_psm": "tests/test_settings_effective_runtime_phase23.py::test_tesseract_key_tracks_effective_psms",
    "paddle_ocr_version": "tests/test_settings_effective_runtime_phase23.py::test_raw_signature_distinguishes_input_from_candidate_settings",
    "paddle_use_textline_orientation": "tests/test_settings_effective_runtime_phase23.py::test_raw_signature_distinguishes_input_from_candidate_settings",
    "paddle_preprocessing": "tests/test_settings_effective_runtime_phase23.py::test_raw_signature_distinguishes_input_from_candidate_settings",
    "paddle_max_input_side": "tests/test_settings_effective_runtime_phase23.py::test_raw_signature_distinguishes_input_from_candidate_settings",
    "paddle_band_width_ratio": "tests/test_settings_effective_runtime_phase22.py::test_column_band_ratio_and_explicit_width",
    "paddle_band_left_margin": "tests/test_settings_effective_runtime_phase22.py::test_column_band_ratio_and_explicit_width",
    "paddle_rec_score_threshold": "tests/test_settings_effective_runtime_phase22.py::test_visual_rescue_legacy_and_explicit_thresholds",
    "paddle_boldness_ratio": "tests/test_settings_effective_runtime_phase22.py::test_visual_rescue_legacy_and_explicit_thresholds",
    "paddle_allow_strong_edge_visual_rescue": "tests/test_settings_effective_runtime_phase22.py::test_visual_rescue_legacy_and_explicit_thresholds",
    "paddle_strong_edge_visual_boldness_ratio": "tests/test_settings_effective_runtime_phase22.py::test_visual_rescue_legacy_and_explicit_thresholds",
    "paddle_strong_edge_visual_height_ratio": "tests/test_settings_effective_runtime_phase22.py::test_visual_rescue_legacy_and_explicit_thresholds",
    "paddle_strong_edge_visual_min_confidence": "tests/test_settings_effective_runtime_phase22.py::test_visual_rescue_legacy_and_explicit_thresholds",
    "paddle_auto_header_rule": "tests/test_settings_effective_runtime_phase22.py::test_header_rule_parameters_and_disabled_gate",
    "paddle_header_search_height": "tests/test_settings_effective_runtime_phase22.py::test_header_rule_parameters_and_disabled_gate",
    "paddle_header_rule_ink_ratio": "tests/test_settings_effective_runtime_phase22.py::test_header_rule_parameters_and_disabled_gate",
    "paddle_header_rule_margin": "tests/test_settings_effective_runtime_phase22.py::test_header_rule_parameters_and_disabled_gate",
    "paddle_use_paddleocr": "tests/test_settings_effective_runtime_phase22.py::test_engine_plan_overlapping_switches",
    "paddle_compare_tesseract": "tests/test_settings_effective_runtime_phase22.py::test_engine_plan_overlapping_switches",
    "paddle_tesseract_rescue": "tests/test_settings_effective_runtime_phase22.py::test_engine_plan_overlapping_switches",
    "paddle_enable_lens": "tests/test_settings_effective_runtime_phase22.py::test_engine_plan_overlapping_switches",
    "paddle_lens_mode": "tests/test_settings_effective_runtime_phase22.py::test_engine_plan_overlapping_switches",
    "separator_y_ink_safe_max_fraction":
        "tests/test_ink_safe_separator_20261014.py::test_white_gap_thresholds_are_actually_consumed_by_shared_refiner",
    "separator_y_ink_safe_ink_threshold":
        "tests/test_ink_safe_separator_20261014.py::test_white_gap_search_fraction_and_grayscale_threshold_affect_runtime",
    "separator_y_ink_safe_existing_ink_ratio":
        "tests/test_ink_safe_separator_20261014.py::test_existing_ink_ratio_controls_whether_previously_safe_line_is_moved",
    "separator_y_ink_safe_gap_ink_ratio":
        "tests/test_ink_safe_separator_20261014.py::test_candidate_gap_ink_ratio_controls_three_row_acceptance",
}


def field_defaults():
    tree = ast.parse(MODELS.read_text(encoding="utf-8"))
    classes = [node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "AppSettings"]
    if len(classes) != 1:
        raise RuntimeError("Cannot identify unique AppSettings class")
    fields = {}
    for node in classes[0].body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            fields[node.target.id] = ast.unparse(node.value) if node.value else None
    return fields


def schema_locations(fields):
    tree = ast.parse(SCHEMA.read_text(encoding="utf-8"))
    groups = {}
    for node in tree.body:
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        for target in targets:
            if not isinstance(target, ast.Name):
                continue
            name = target.id
            if name not in GROUP_TO_PATH and name not in REGISTRY_ONLY:
                continue
            refs = {n.value for n in ast.walk(node.value) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
            for field in fields:
                if field in refs:
                    groups.setdefault(field, set()).add(name)
    return {name: sorted(values) for name, values in groups.items()}


def schema_help_keys():
    """Read literal help keys from their canonical UI-free owner, without Tk."""
    tree = ast.parse(HELP_CATALOG.read_text(encoding="utf-8"))
    found = {"SETTING_HELP": set(), "CHECK_HELP": set()}
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if not isinstance(target, ast.Name) or target.id not in found:
                continue
            if isinstance(node.value, ast.Dict):
                found[target.id].update(
                    key.value for key in node.value.keys
                    if isinstance(key, ast.Constant) and isinstance(key.value, str)
                )
    return found


def user_ui_path(groups_for_field, field_name=None):
    if field_name == "crop_parallel_workers":
        return (
            "兼容存储/无直接UI：仅无项目模式的切图并行数回退；项目模式使用 _CropSettings.json::parallel_workers",
            "compatibility_storage_not_direct_ui",
        )
    paths = [GROUP_TO_PATH[name] for name in groups_for_field if name in GROUP_TO_PATH]
    if field_name and field_name.startswith("layout_scale_") and "NORMAL_CHECKS" in groups_for_field:
        paths = [path for path in paths if path != GROUP_TO_PATH["NORMAL_CHECKS"]]
        paths.append("设置中心/普通画线/缩图实验（折叠）")
    if field_name in {"ordinary_compound_head_min_height_ratio", "ordinary_compound_head_lane_width_ratio"}:
        paths.append("设置中心/普通画线/复合大字头专家（折叠）")
    if field_name and field_name.startswith("ordinary_auto_") and "NORMAL_CHECKS" in groups_for_field:
        paths = [path for path in paths if path != GROUP_TO_PATH["NORMAL_CHECKS"]]
        paths.append("设置中心/常用/逐页版面适配")
    if "SEPARATOR_Y_FIELDS" in groups_for_field and field_name in {
        "paddle_separator_band_radius", "paddle_separator_column_margin",
        "separator_y_ink_safe_max_fraction", "separator_y_ink_safe_ink_threshold",
        "separator_y_ink_safe_existing_ink_ratio", "separator_y_ink_safe_gap_ink_ratio",
    }:
        paths = [path for path in paths if path != GROUP_TO_PATH["SEPARATOR_Y_FIELDS"]]
        paths.append("设置中心/横线Y精修/专家（折叠）")
    if "PROJECT_RUNTIME_FIELDS" in groups_for_field and field_name != "batch_interval":
        paths = [path for path in paths if path != GROUP_TO_PATH["PROJECT_RUNTIME_FIELDS"]]
        paths.append("设置中心/高级/OCR后端（折叠）")
    if "EXPERT_FIELDS" in groups_for_field:
        paths = [path for path in paths if path != GROUP_TO_PATH["EXPERT_FIELDS"]]
        paths.append("设置中心/高级/版面语义" if field_name and field_name.startswith("layout_") else
                     "设置中心/高级/解析正则（折叠）" if field_name and field_name.endswith("_regex") else
                     "设置中心/高级/OCR后端（折叠）")
    if field_name in CUSTOM_CENTER_PATHS:
        paths.append(CUSTOM_CENTER_PATHS[field_name])
    if paths:
        return ";".join(sorted(set(paths))), "static_schema_location"
    if any(name in REGISTRY_ONLY for name in groups_for_field):
        return "", "registry_only_not_proven_visible"
    return "", "no_schema_location_check_custom_ui"


def ui_reference_evidence(fields):
    """Record source evidence from all three surfaces; not a widget census."""
    owners = {
        "main_quick": ("ui/quick_state.py", "ui/compact_display_menu.py",
                       "ui/compact_task_menus.py", "ui/compact_layout_profile_menu.py",
                       "ui/compact_ordinary_evidence_menu.py", "ui/compact_headword_profile_menu.py"),
        "profile": ("profile/wizard_settings_assembly.py", "profile/wizard_state_initialization.py",
                    "profile/parameter_help_ui.py", "ui/compact_layout_profile_menu.py",
                    "ui/compact_headword_profile_menu.py", "ui/compact_ordinary_evidence_menu.py"),
        "center_custom": ("ui/settings/dialog_initialization.py", "ui/settings/crop.py",
                          "ui/settings/interactive_panels.py", "ui/settings/search.py",
                          "ui/settings/ref_box.py", "ui/settings/illustration.py",
                          "ui/settings/inference_performance.py"),
    }
    result = {name: {surface: [] for surface in owners} for name in fields}
    for surface, paths in owners.items():
        for relative in paths:
            source = PACKAGE / relative
            tree = ast.parse(source.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                name = (node.attr if isinstance(node, ast.Attribute) else
                        node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None)
                if name in fields:
                    result[name][surface].append(f"{relative}:{node.lineno}")
    return result


def literal_schema_metadata():
    """Extract only literal labels, units and spinner bounds without importing Tk."""
    found = {}
    for source in (SCHEMA, HELP_CATALOG, HELP_CATALOG.with_name("refinement_settings_help.py")):
        for node in ast.parse(source.read_text(encoding="utf-8")).body:
            if not isinstance(node, ast.Assign) or not isinstance(node.value, ast.Dict):
                continue
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in {"SETTING_LABELS", "SETTING_UNITS", "SETTING_SPIN", "SETTING_HELP", "CHECK_HELP", "REFINEMENT_SETTING_HELP", "REFINEMENT_CHECK_HELP"}:
                    canonical = target.id.removeprefix("REFINEMENT_")
                    mapping = found.setdefault(canonical, {})
                    for key, value in zip(node.value.keys, node.value.values):
                        if isinstance(key, ast.Constant) and isinstance(key.value, str):
                            try:
                                mapping[key.value] = ast.literal_eval(value)
                            except (ValueError, TypeError):
                                continue
    return found


def source_runtime_refs(field_reads):
    """Exclude static definition and widget-binding references from runtime list."""
    return [location for location in field_reads
            if location.startswith(PRODUCTION_RUNTIME_PREFIX)
            and not location.startswith("src/picture_capture/ui/")
            and not location.startswith("src/picture_capture/models.py:")
            and not location.startswith("src/picture_capture/profile/settings_model.py:")
            and not location.startswith("src/picture_capture/app_settings_migrations.py:")]


def classified_candidates(literals, fields):
    """Classify heuristic *review candidates*; do not assert a hardcode is a bug."""
    keys = set(fields)
    word_keys = {name for name in keys if re.fullmatch(r"\w+", name)}
    other_patterns = [(name, re.compile(r"\b" + re.escape(name) + r"\b"))
                      for name in keys - word_keys]
    decision_terms = ("threshold", "ratio", "fraction", "tolerance", "confidence",
                      "score", "min_", "max_", "support", "distance", "margin",
                      "ink", "gap", "radius", "width", "height")
    for item in literals:
        expr = item.get("expression", "")
        meaningful = any(token in expr.lower() for token in decision_terms)
        existing = word_keys.intersection(re.findall(r"\w+", expr))
        existing.update(name for name, pattern in other_patterns if pattern.search(expr))
        existing = sorted(existing)
        yield {**item,
               "existing_settings_mentioned": existing,
               "triage": ("review_candidate_no_direct_settings"
                          if meaningful and not existing
                          else "review_candidate_existing_settings_or_guard"),
               "reviewed": False}


def _comparison_source_segment(lines, node):
    """Read AST UTF-8 byte offsets from source lines split once per file."""
    first = node.lineno - 1
    last = node.end_lineno - 1
    if first == last:
        return lines[first][node.col_offset:node.end_col_offset].decode("utf-8")
    return b"\n".join((lines[first][node.col_offset:], *lines[first + 1:last],
                       lines[last][:node.end_col_offset])).decode("utf-8")


def _indirect_setting_access(node, fields, relative):
    """Additional evidence, not resolved dataflow or proof of a live consumer.

    Record literal mapping/hasattr accesses and computed keys separately from
    direct reads. For f-strings, retain only field names matching all literal
    fragments. Unknown expressions stay unresolved, never mark all fields used.
    """
    key = None
    kind = None
    if isinstance(node, ast.Call):
        if isinstance(node.func, ast.Name) and node.func.id in {
            "getattr", "setattr", "delattr", "hasattr",
        } and len(node.args) >= 2:
            key = node.args[1]
            kind = node.func.id
            if kind != "hasattr" and isinstance(key, ast.Constant):
                return None  # existing direct reader owns these
        elif isinstance(node.func, ast.Attribute) and node.func.attr in {
            "get", "pop", "setdefault", "__getitem__", "__setitem__",
        } and node.args:
            key = node.args[0]
            kind = "mapping_" + node.func.attr
    elif isinstance(node, ast.Subscript):
        key = node.slice
        kind = "mapping_subscript_write" if isinstance(node.ctx, (ast.Store, ast.Del)) else "mapping_subscript_read"
    if key is None:
        return None
    if isinstance(key, ast.Constant):
        if not isinstance(key.value, str) or key.value not in fields:
            return None
        candidates = [key.value]
        resolution = "literal_candidate"
    elif isinstance(key, ast.JoinedStr):
        fragments = [part.value for part in key.values
                     if isinstance(part, ast.Constant) and isinstance(part.value, str)]
        pattern = "".join(re.escape(part.value)
                          if isinstance(part, ast.Constant) and isinstance(part.value, str)
                          else ".*" for part in key.values)
        candidates = sorted(name for name in fields if re.fullmatch(pattern, name)) if fragments else []
        if not candidates and kind.startswith("mapping_"):
            return None
        resolution = "pattern_candidates" if candidates else "unresolved"
    elif kind in {"getattr", "setattr", "delattr", "hasattr"}:
        candidates = []
        resolution = "unresolved"
    else:
        # Generic mapping keys and integer/array indexing would swamp the
        # queue. Retain computed mapping access only on settings-like owners.
        receiver = node.value if isinstance(node, ast.Subscript) else node.func.value
        if not re.search(r"settings|config|payload", ast.unparse(receiver), re.I):
            return None
        if isinstance(key, (ast.Slice, ast.Tuple)):
            return None
        candidates = []
        resolution = "unresolved"
    return {"file": relative, "line": node.lineno, "kind": kind,
            "key_expression": ast.unparse(key), "resolution": resolution,
            "field_candidates": candidates, "reviewed": False}


def scan_reads_writes(fields, *, indirect_access=None):
    references = {name: {"reads": [], "writes": []} for name in fields}
    literals = []
    for path in sorted(PACKAGE.rglob("*.py")):
        relative = path.relative_to(ROOT).as_posix()
        try:
            source_text = path.read_text(encoding="utf-8")
            tree = ast.parse(source_text)
        except (SyntaxError, UnicodeError) as exc:
            literals.append({"file": relative, "line": 0, "kind": "parse_error", "expression": str(exc)})
            continue
        source_lines = None
        for node in ast.walk(tree):
            if indirect_access is not None:
                candidate = _indirect_setting_access(node, fields, relative)
                if candidate is not None:
                    indirect_access.append(candidate)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                positional = list(node.args.defaults)
                kw_defaults = list(node.args.kw_defaults)
                for name, default in zip(
                    [arg.arg for arg in node.args.args[-len(positional):]] if positional else [],
                    positional,
                ):
                    if isinstance(default, ast.Constant) and type(default.value) in (int, float):
                        if re.search(r"(threshold|ratio|tolerance|fraction|confidence|score|margin)", name):
                            literals.append({
                                "file": relative, "line": node.lineno,
                                "kind": "numeric_function_default",
                                "expression": f"{node.name}({name}={default.value!r})",
                            })
                for arg, default in zip(node.args.kwonlyargs, kw_defaults):
                    if isinstance(default, ast.Constant) and type(default.value) in (int, float):
                        if re.search(r"(threshold|ratio|tolerance|fraction|confidence|score|margin)", arg.arg):
                            literals.append({
                                "file": relative, "line": node.lineno,
                                "kind": "numeric_keyword_default",
                                "expression": f"{node.name}(*, {arg.arg}={default.value!r})",
                            })
            if isinstance(node, ast.Attribute) and node.attr in fields:
                action = "writes" if isinstance(node.ctx, (ast.Store, ast.Del)) else "reads"
                references[node.attr][action].append(f"{relative}:{node.lineno}")
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "getattr":
                if len(node.args) > 1 and isinstance(node.args[1], ast.Constant) and node.args[1].value in fields:
                    references[node.args[1].value]["reads"].append(f"{relative}:{node.lineno}")
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in {"setattr", "delattr"}:
                if len(node.args) > 1 and isinstance(node.args[1], ast.Constant) and node.args[1].value in fields:
                    references[node.args[1].value]["writes"].append(f"{relative}:{node.lineno}")
            elif isinstance(node, ast.Compare):
                # Literal numerical thresholds in comparisons in detection/analysis code.
                if not any(key in relative for key in (
                    "ordinary", "layout", "paddle", "ocr", "separator",
                    "image_utils", "ink_safe", "physical", "illustration",
                )):
                    continue
                nums = [x for x in ast.walk(node) if isinstance(x, ast.Constant)
                        and type(x.value) in (int, float) and x.value not in (0, 1)]
                if not nums:
                    continue
                if source_lines is None:
                    # Path.read_text normalizes CRLF/CR to LF. Split only LF,
                    # not form feeds or Unicode line separators inside strings.
                    source_lines = source_text.encode("utf-8").split(b"\n")
                parent = _comparison_source_segment(source_lines, node)
                if len(parent) > 230:
                    parent = parent[:227] + "..."
                literals.append({
                    "file": relative, "line": node.lineno,
                    "kind": "numeric_comparison", "expression": parent,
                })
    return references, literals


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "docs" / "audits" / "generated")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    fields = field_defaults()
    groups = schema_locations(fields)
    indirect_access = []
    refs, literals = scan_reads_writes(fields, indirect_access=indirect_access)
    indirect_by_field = {name: [] for name in fields}
    for item in indirect_access:
        for name in item["field_candidates"]:
            indirect_by_field[name].append(f'{item["file"]}:{item["line"]}:{item["kind"]}')
    help_keys = schema_help_keys()
    ui_refs = ui_reference_evidence(fields)
    metadata = literal_schema_metadata()
    threshold_review = list(classified_candidates(literals, fields))
    rows = []
    for name, default in fields.items():
        evidence = refs[name]
        ui_path, ui_evidence = user_ui_path(groups.get(name, ()), name)
        live_reads = source_runtime_refs(evidence["reads"])
        reviewed = REVIEWED_OWNERS.get(name)
        triage = (reviewed[0] if reviewed else
                  "runtime_read_review" if live_reads else
                  "ui_or_dynamic_access_review" if ui_path or any(ui_refs[name].values()) else
                  "no_direct_consumer_review")
        rows.append({
            "name": name,
            "necessity_triage": triage,
            "reviewed_ownership_note": reviewed[1] if reviewed else "",
            "reviewed_owner_source": reviewed[2] if reviewed else "",
            "default": default,
            "ui_label": metadata.get("SETTING_LABELS", {}).get(name, ""),
            "center_display_unit": metadata.get("SETTING_UNITS", {}).get(name, ""),
            "center_spinner_bounds_step": metadata.get("SETTING_SPIN", {}).get(name, ""),
            "literal_help_text": metadata.get("SETTING_HELP", {}).get(name, metadata.get("CHECK_HELP", {}).get(name, "")),
            "main_quick_reference_sites": ";".join(sorted(set(ui_refs[name]["main_quick"]))),
            "profile_reference_sites": ";".join(sorted(set(ui_refs[name]["profile"]))),
            "center_custom_reference_sites": ";".join(sorted(set(ui_refs[name]["center_custom"]))),
            "ui_contract_review": "manual_scope_precedence_and_runtime_review_required",
            "settings_center_groups": ";".join(groups.get(name, ())),
            "settings_center_path": ui_path,
            "ui_evidence": ui_evidence,
            "dedicated_help": name in help_keys["SETTING_HELP"] or name in help_keys["CHECK_HELP"],
            "gui_save_mechanism": ("SettingsDialog.save -> setattr -> AppSettings.to_json"
                                   if ui_path else "custom UI / project editor / internal: review"),
            "load_mechanism": "AppSettings.from_json -> migrate_app_settings_payload",
            "persistence_runtime_test": PERSISTENCE_REGRESSION,
            "targeted_algorithm_runtime_test": TARGETED_RUNTIME_TESTS.get(name, ""),
            "runtime_static_read_count": len(live_reads),
            "runtime_static_read_sites": ";".join(live_reads[:80]),
            "indirect_access_candidate_count": len(indirect_by_field[name]),
            "indirect_access_candidate_sites": ";".join(indirect_by_field[name][:80]),
            "source_reads_count": len(evidence["reads"]),
            "source_writes_count": len(evidence["writes"]),
            "source_read_sites": ";".join(evidence["reads"][:80]),
            "source_write_sites": ";".join(evidence["writes"][:40]),
            "persistence": "AppSettings.to_json/from_json; check project migrations",
            "runtime_status": (
                "targeted_behavior_test"
                if name in TARGETED_RUNTIME_TESTS else (
                    "static_candidates_only_runtime_test_required"
                    if live_reads else "no_simple_static_runtime_read_review_dynamic_access"
                )
            ),
        })
    with (args.out / "appsettings_field_matrix.csv").open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    queue = [
        {"name": row["name"], "triage": row["necessity_triage"],
         "note": row["reviewed_ownership_note"], "source": row["reviewed_owner_source"],
         "ui_path": row["settings_center_path"], "runtime_sites": row["runtime_static_read_sites"]}
        for row in rows
    ]
    (args.out / "parameter_necessity_review.json").write_text(
        json.dumps(queue, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (args.out / "indirect_setting_access_candidates.json").write_text(
        json.dumps(indirect_access, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (args.out / "hardcoded_threshold_candidates.json").write_text(
        json.dumps(threshold_review, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    # Two-stage triage: arbitrary numeric constants can be guards, not tuning
    # knobs. Keep every detection literal as evidence without turning all
    # arithmetic constants into user-facing configuration.
    (args.out / "threshold_triage_summary.json").write_text(
        json.dumps({
            "review_candidates_without_direct_field": sum(
                item["triage"] == "review_candidate_no_direct_settings"
                for item in threshold_review
            ),
            "resolved_experimental_white_gap_thresholds": [
                "separator_y_ink_safe_max_fraction",
                "separator_y_ink_safe_ink_threshold",
                "separator_y_ink_safe_existing_ink_ratio",
                "separator_y_ink_safe_gap_ink_ratio",
            ],
            "classification_note": (
                "Heuristic review queue; not a list of confirmed bugs. "
                "Mathematical invariants, imaging safety and library limits "
                "must not be automatically exposed as controls."
            ),
        }, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    summary = {
        "all_appsettings_fields": len(rows),
        "necessity_review_counts": {
            category: sum(row["necessity_triage"] == category for row in rows)
            for category in sorted({row["necessity_triage"] for row in rows})
        },
        "source_reviewed_ownership_fields": sorted(REVIEWED_OWNERS),
        "with_schema_group": sum(bool(row["settings_center_groups"]) for row in rows),
        "with_main_quick_reference": sum(bool(row["main_quick_reference_sites"]) for row in rows),
        "with_profile_reference": sum(bool(row["profile_reference_sites"]) for row in rows),
        "with_center_custom_reference": sum(bool(row["center_custom_reference_sites"]) for row in rows),
        "visible_settings_center_path": sum(bool(row["settings_center_path"]) for row in rows),
        "with_static_runtime_read": sum(bool(row["runtime_static_read_count"]) for row in rows),
        "with_dedicated_schema_help": sum(bool(row["dedicated_help"]) for row in rows),
        "threshold_candidates_requiring_review": sum(
            item["triage"] == "review_candidate_no_direct_settings"
            for item in threshold_review
        ),
        "without_schema_group": [row["name"] for row in rows if not row["settings_center_groups"]],
        "numeric_comparison_candidates": len(literals),
        "indirect_access_candidates": len(indirect_access),
        "indirect_access_unresolved": sum(item["resolution"] == "unresolved" for item in indirect_access),
        "limitations": [
            "AppSettings includes internal/profile/storage fields, not all require UI",
            "UI built through custom modules may not reference schema group",
            "Main/Profile/custom reference sites are static candidates, not confirmed controls or runtime ownership",
            "Spinner bounds are presentation hints, not proof of validation; absent literal metadata can be dynamically supplied",
            "AST attribute sites can refer to other objects having the same property name",
            "numeric literals include mathematical/safety conditions, not all tunable",
            "dynamic attribute names and nested scripts may escape this static scan",
            "runtime verification of GUI, subprocesses and PDIC parity is separate",
            "Field persistence is dataclass JSON by default; migration and UI-specific save paths require runtime checks",
            "Every threshold candidate is heuristic until manually triaged",
        ],
    }
    (args.out / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps({k: v for k, v in summary.items() if k not in ("without_schema_group", "limitations")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
