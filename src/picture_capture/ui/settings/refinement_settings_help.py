"""Precise, isolated UI help for manual Y refinement and shared separator checks.

Kept out of the broad settings schema so the 100 kB architecture ceiling
is respected without deleting documented behavior or weakening the guard.
"""

REFINEMENT_SETTING_HELP = {
        "paddle_separator_search_ratio": "作用：自动画线的局部空白谷搜索半径；点击【精修画线】时则从已有 PDIC 横线向上和向下查找首行墨迹，范围按行高乘该比例（0.05–0.80）并结合硬性最大位移计算。\\n\\n它只决定观察范围，不规定最终落线位置。精修按钮不重新运行 OCR 或完整 LAYOUT。",
        "paddle_separator_band_radius": "作用：自动 OCR／普通画线空白谷墨迹曲线的平滑半径，单位为原图像素，默认2。自动空白谷平滑半径还受局部搜索窗口约束；OCR持续墨迹检测也读取此值，过大会漏掉短笔画。默认项目典型行高26px时，2px约为行高的8%；200px的旧控件上限并非合理推荐值，常规页面保持默认。【精修画线】是全栏白行优先，只有值大于0时桥接词头局部墨迹检测中的1px小断点，增大数值不会增加手动桥接长度。\\n\\n不是空白宽度，也不是横线与字顶的固定距离。",
        "paddle_separator_safety_px": "作用：点击【精修画线】时，在首行文字上缘（字顶）与所选空白横线之间保留的最小距离。原图像素整数0–50，默认2；手动精修至少保留1px，部分OCR边界处理允许0px。\\n\\n程序优先选择整栏近白、接近字顶安全距离的Y，无合适白行时寻找局部墨迹谷底；无可靠谷底则保留原Y。不是固定的字顶Y减N像素，也不代表全部自动画线使用统一间距。通常仅需几个像素；修改后用于后续处理，不自动重写旧线。历史超范围值不会自动改写。",
        "paddle_separator_roi_width_ratio": "作用：自动画线按指定单栏百分比采样局部墨迹；主动【精修画线】则用此比例限制从已保存 PDIC 词条 X 起的**短词头区域**，只负责判断当前首行的字顶。\\n\\n确定最终落线位置时，普通及快速精修统一检查**栏宽向两侧各扩半栏间距**的墨迹（并避开相邻栏正文），而不只看词头附近是否空白。这是避免右侧释文／较高笔画被横线切穿的关键。",
        "separator_y_max_shift_ratio": "作用：限制精修相对原始 PDIC Y 的最大上下移动量，默认 0.45 倍行高（输入0–1.5）。即便在更远处找到整栏白行，也不能跨越本设置的硬性位移上限。与【横线搜索半径】不同。该参数还用于自动 Layout 入口的位移保护，该入口保留最少3px的保护窗口；不能据此认为所有自动处理都在0时停用。\\n\\n设置为 0 时主动精修不移动；设大可能找到更合适的全栏空白 Y，但增加选中邻行的风险。",
        "paddle_separator_column_margin": "作用：横向分析区两端排除栏线或装订阴影，单位为原图px，默认8。自动分析最多排除取样带宽的25%；主动精修检查含半栏距扩展的区域，每侧最多排除该区域宽度的10%。默认项目单栏宽700px时，8px约为栏宽的1.1%。2000px的旧控件上限不是推荐范围。过大可能遮掉正文，不建议仅为获得白缝而增大。\\n\\n减小可覆盖更多靠边字迹，增大可能避开真实竖边框；不是 Y 方向的留白距离。",
}

REFINEMENT_CHECK_HELP = {
        "paddle_refine_separator_y": "自动普通画线／OCR 等共用画线路径的 Y 精修和原图白缝墨迹安全检查，统一由这一个开关控制。开启时先进行局部墨迹谷精修，再依据下方四项白缝阈值核验；关闭时两步都不运行。旧项目的 separator_y_ink_safe_gap 字段仅兼容读取，不再独立控制功能。\\n\\n用户主动点击【精修画线】仍独立处理已有 PDIC 横线（包括人工线），优先选择词条字顶上方近白行，没有合适白行时选择可信的墨迹谷底；不重新 OCR、不增删词条。启用自动版面参数时可复用当前页 LayoutRows JSON 的有效物理参数。",
}


# Group presentation only: no change to persisted keys or validation.
DAILY_REFINEMENT_FIELDS = (
    "paddle_separator_search_ratio", "paddle_separator_safety_px",
    "paddle_separator_roi_width_ratio", "separator_y_max_shift_ratio",
)


def partition_refinement_fields(fields):
    """Keep compatibility extensions visible while separating automatic checks."""
    daily = tuple(name for name in DAILY_REFINEMENT_FIELDS if name in fields)
    automatic = tuple(name for name in fields if name.startswith("separator_y_ink_safe_"))
    shared = tuple(name for name in fields if name not in daily and name not in automatic)
    return daily, shared, automatic


def refinement_status_text(enabled, max_shift, safety, band):
    """Describe configured values, not page-resolved geometry or predictions."""
    def number(value):
        try:
            return float(value)
        except (ValueError, TypeError, OverflowError):
            return None

    shift, gap, radius = map(number, (max_shift, safety, band))
    notes = [
        "自动精修及白缝核验已开启；主动精修独立运行。" if enabled else
        "自动精修及白缝核验已关闭；四项自动白缝阈值保留，主动精修仍独立运行。"
    ]
    if shift == 0:
        notes.append("主动精修最大位移为0：已有横线不会移动。此值不等同于关闭所有自动画线。")
    if gap in (0, 1):
        notes.append("主动精修最小留白实际至少1px：0与1等效；自动路径可能不同。")
    if radius is not None and 0 <= radius <= 200 and radius.is_integer():
        notes.append("主动精修的1px墨迹断点桥接：" + ("开启。" if radius > 0 else "关闭。") +
                     "所有正整数等效；自动平滑仍按半径处理。")
    return "\n".join(notes)
