"""群消息复核的本地排版。只接收脱敏摘要和规则说明，不存储图片或原消息。"""

import base64
import io
from functools import lru_cache

from .stats_image import font_family

WIDTH = 820
INK = "#122744"
BLUE = "#205CDB"


def picture(values):
    """编码前不访问协议端。缺少 Pillow、字体或有无法呈现的字符时使用文字版。"""
    try:
        png = render(values["消息摘要"], values["原因"], values["处理项"])
        return base64.b64encode(png).decode("ascii")
    except Exception:
        # 异常可能含有消息原文，不能写进日志。
        return None


def render(summary, reason, effects):
    """生成一张可在窄屏阅读的 PNG。内容无法完整显示时交给原文字模板处理。"""
    from PIL import Image, ImageDraw, ImageFont

    if not summary or not reason or len(effects) != 2:
        raise ValueError("缺少复核信息")
    regular, bold, face = font_family()
    scale = 2

    @lru_cache(maxsize=12)
    def font(size, heavy=False):
        return ImageFont.truetype(bold if heavy else regular, size * scale, index=face)

    def glyph(char):
        mask = font(18).getmask(char)
        return mask.size, bytes(mask)

    missing = glyph("\U0010ffff")
    text = "".join((summary, reason, *effects))
    if len(text) > 320 or any(
        not c.isprintable() or glyph(c) == missing for c in set(text)
    ):
        raise ValueError("文字超长或字体缺字")

    def lines(value, size, width, heavy=False):
        f = font(size, heavy)
        result = []
        while value:
            lo, hi = 1, len(value)
            while lo < hi:
                mid = (lo + hi + 1) // 2
                if f.getlength(value[:mid]) <= width * scale:
                    lo = mid
                else:
                    hi = mid - 1
            # 避免把标点留在下一行的开头，尽可能保留完整的英文单词和数值。
            cut = lo
            if cut < len(value):
                if value[cut] in "，。、？！：；）】」…":
                    cut -= 1
                elif value[cut].isascii() and value[cut].isalnum():
                    while cut and value[cut - 1].isascii() and value[cut - 1].isalnum():
                        cut -= 1
            cut = cut or lo
            result.append(value[:cut].rstrip())
            value = value[cut:].lstrip()
        return result

    quote = lines(summary, 44, 648, True)
    why = lines(reason.rstrip("。"), 36, 728)
    steps = [line for step in effects for line in lines(step, 36, 728)]
    quote_end = 168 + 61 * len(quote)
    rule_y = quote_end + 56
    split = rule_y + 53 + 50 * len(why)
    action_y = split + 53
    height = action_y + 60 + 50 * len(steps)
    if height > 1400:
        raise ValueError("复核信息过长")
    image = Image.new("RGB", (WIDTH * scale, height * scale), "#FFFFFF")
    draw = ImageDraw.Draw(image)

    def pts(*coords):
        return tuple(x * scale for x in coords)

    def box(coords, radius, color, outline=None):
        draw.rounded_rectangle(
            pts(*coords), radius * scale, color, outline, width=2 * scale
        )

    def label(x, y, value, size, color=INK, heavy=False):
        draw.text(
            pts(x, y),
            value,
            font=font(size, heavy),
            fill=color,
            anchor="lm",
            stroke_width=scale if heavy and regular == bold else 0,
        )

    # 标题和状态使用文字同时表达含义，不依赖颜色区分。
    box((1, 1, WIDTH - 1, height - 1), 32, "#FFFFFF", "#D8E4F5")
    box((40, 35, 105, 100), 20, BLUE)
    draw.rounded_rectangle(
        pts(54, 52, 91, 78), 7 * scale, outline="white", width=4 * scale
    )
    draw.polygon(pts(60, 76, 60, 87, 73, 76), "white")
    for x in (65, 73, 81):
        draw.ellipse(pts(x - 2, 63, x + 2, 67), "white")
    label(125, 65, "群消息复核", 46, heavy=True)
    box((610, 36, 780, 98), 31, "#FFF3D9")
    draw.ellipse(pts(631, 54, 657, 80), outline="#B66700", width=3 * scale)
    draw.line(pts(644, 59, 644, 67, 650, 70), "#B66700", width=3 * scale)
    label(669, 65, "待审核", 30, "#995000", True)

    # 引用区只显示用户原话的脱敏摘要，与机器人给出的判定说明分隔开。
    box((40, 134, 780, quote_end), 20, "#EFF5FF")
    for x in (68, 87):
        draw.ellipse(pts(x, 166, x + 14, 180), "#7EA6F9")
        draw.arc(pts(x, 155, x + 27, 179), 170, 261, "#7EA6F9", width=5 * scale)
    for index, line in enumerate(quote):
        label(122, 179 + 61 * index, line, 44, "#174BAC", True)

    # 原因和操作都由当前规则给出，不能把待确认的操作描述为已经执行。
    draw.ellipse(pts(43, rule_y - 14, 69, rule_y + 12), outline=BLUE, width=4 * scale)
    draw.line(pts(65, rule_y + 8, 76, rule_y + 19), BLUE, width=4 * scale)
    label(92, rule_y, "复核原因", 32, BLUE, True)
    for index, line in enumerate(why):
        label(42, rule_y + 54 + 50 * index, line, 36)
    draw.line(pts(42, split, 778, split), "#E2EAF4", width=2 * scale)
    y = action_y
    shield = pts(
        58,
        y - 16,
        73,
        y - 10,
        72,
        y + 3,
        68,
        y + 11,
        58,
        y + 18,
        48,
        y + 11,
        44,
        y + 3,
        43,
        y - 10,
        58,
        y - 16,
    )
    draw.line(shield, BLUE, width=4 * scale, joint="curve")
    draw.line(pts(58, y - 7, 58, y + 3), BLUE, width=4 * scale)
    draw.ellipse(pts(56, y + 6, 60, y + 10), BLUE)
    label(92, y, "判定违规后", 32, BLUE, True)
    for index, line in enumerate(steps):
        label(42, y + 54 + 50 * index, line, 36)
    encoded = io.BytesIO()
    image.resize((WIDTH, height), Image.Resampling.LANCZOS).save(encoded, format="PNG")
    return encoded.getvalue()
