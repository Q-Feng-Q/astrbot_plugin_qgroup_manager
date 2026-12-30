"""Pillow 绘制竖版 QQ 榜单。无头像下载，无浏览器或外部渲染服务。"""

import io
from functools import lru_cache
from pathlib import Path

from .dashboard import member_title, period_text

BUNDLED = Path(__file__).parent / "fonts" / "QGroupStatsSC.ttf"
INK = "#172D4C"
MUTED = "#657B97"
BLUE = "#306AF3"
CORAL = "#EE515B"
JADE = "#008767"
COLORS = (
    "#138DB9",
    "#139B90",
    "#D88B11",
    "#DC558B",
    "#666BD7",
    "#3278DC",
    "#925CCA",
    "#348764",
)
SCALE = 2
WIDTH = 1080


def font_family():
    """Windows / Linux / macOS 优先使用本机中文字体，最后使用插件内的字体子集。"""
    from PIL import ImageFont

    for path, bold, idx in (
        ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyhbd.ttc", 0),
        (
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
            2,
        ),
        (
            "/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf",
            "/usr/share/fonts/opentype/noto/NotoSansCJKsc-Bold.otf",
            0,
        ),
        ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", "", 0),
        ("/System/Library/Fonts/PingFang.ttc", "", 0),
        (str(BUNDLED), "", 0),
    ):
        if not Path(path).is_file():
            continue
        try:
            ImageFont.truetype(path, 20, index=idx)
            if bold and Path(bold).is_file():
                ImageFont.truetype(bold, 20, index=idx)
            else:
                bold = path
            return path, bold, idx
        except OSError:
            continue
    raise OSError("未找到可用中文字体")


def _curve(values, start, end, bottom, height):
    """相邻采样点之间平滑过渡，峰值只来自真实统计。"""
    if len(values) < 2 or not max(values):
        return []
    points = []
    step = (end - start) / (len(values) - 1)
    peak = max(values)
    for i, (a, b) in enumerate(zip(values, values[1:])):
        steps = max(2, int(step))
        for j in range(steps):
            x = j / steps
            y = a + (b - a) * x * x * (3 - 2 * x)
            points.append((start + step * (i + x), bottom - height * y / peak))
    points.append((end, bottom - height * values[-1] / peak))
    return points


def render(data, limit):
    from PIL import Image, ImageDraw, ImageFont

    members = data["members"][:limit]
    group = data["group"]
    height = 587 + max(len(members) * 116, 170)
    s = SCALE
    card = Image.new("RGB", (WIDTH * s, height * s), "#F1F6FD")
    draw = ImageDraw.Draw(card)
    regular, bold, face = font_family()

    @lru_cache(maxsize=32)
    def font(size, heavy=False):
        return ImageFont.truetype(bold if heavy else regular, size * s, index=face)

    @lru_cache(maxsize=512)
    def glyph(key):
        mask = font(24).getmask(key)
        return mask.size, bytes(mask)

    def readable(text, fallback):
        missing = glyph("\U0010ffff")
        value = "".join(
            c for c in text[:64] if c.isprintable() and glyph(c) != missing
        ).strip()
        return value or fallback

    def label(x, y, text, size=26, fill=INK, align="lm", heavy=False, maxwidth=None):
        face_font = font(size, heavy)
        text = str(text)
        if maxwidth and face_font.getlength(text) > maxwidth * s:
            while text and face_font.getlength(text + "…") > maxwidth * s:
                text = text[:-1]
            text += "…"
        draw.text(
            (round(x * s), round(y * s)),
            text,
            fill=fill,
            font=face_font,
            anchor=align,
            stroke_width=max(1, round(size * s * 0.022))
            if heavy and bold == regular
            else 0,
        )

    def box(coords, radius, color, edge=None):
        draw.rounded_rectangle(
            tuple(round(k * s) for k in coords),
            radius=round(radius * s),
            fill=color,
            outline=edge,
            width=s,
        )

    def points(pairs):
        return [(round(x * s), round(y * s)) for x, y in pairs]

    def line(pairs, fill, width=1):
        draw.line(points(pairs), fill, width * s, joint="curve")

    def circle(x, y, r, color):
        draw.ellipse(
            (int((x - r) * s), int((y - r) * s), int((x + r) * s), int((y + r) * s)),
            fill=color,
        )

    # 顶部为群名和当前周期，曲线使用实际发言量。
    box((24, 24, 1056, height - 68), 30, "#FFFFFF", "#DCE7F7")
    box((26, 26, 1054, 423), 28, "#EFF6FF")
    draw.rectangle((26 * s, 380 * s, 1054 * s, 432 * s), fill="#EFF6FF")
    box((62, 60, 111, 109), 14, BLUE)
    for i, level in enumerate((11, 24, 17)):
        x = 74 + i * 10
        box((x, 96 - level, x + 5, 96), 2, "#FFFFFF")
    label(127, 84, "群聊统计", 29, INK, heavy=True)
    tag = data["title"]
    tagwidth = max(104, font(24, True).getlength(tag) / s + 41)
    box((1018 - tagwidth, 61, 1018, 107), 23, "#DDEAFF")
    label(1018 - tagwidth / 2, 83, tag, 24, "#2558CC", "mm", True)
    group_name = readable(data["group_name"], "群 " + group)
    label(540, 135, group_name, 40, INK, "mm", True, 884)
    description = period_text(data).replace("-", ".")
    if data["group_name"] and group_name != "群 " + group:
        description = f"群号 {group}  ·  {description}"
    label(540, 193, description, 23, MUTED, "mm", maxwidth=948)
    count = f"{data['total']:,}"
    label(540, 267, count, 78 if len(count) <= 12 else 62, CORAL, "mm", True, 944)
    label(540, 331, f"发言总数    ·    {data['active']:,} 人参与", 26, INK, "mm")
    trend = data["trend"]
    path = _curve(trend["values"], 26, 1054, 426, 65)
    if path:
        draw.polygon(points([(26, 432), *path, (1054, 432)]), fill="#DDEBFF")
        line(path, "#80ACFC", 3)
        peak = trend["values"].index(max(trend["values"]))
        cx = 26 + 1028 * peak / (len(trend["values"]) - 1)
        if 34 <= cx <= 1046:
            circle(cx, 361, 7, "white")
            circle(cx, 361, 4, BLUE)
    line([(26, 432), (1054, 432)], "#DAE6F7")
    label(64, 477, "成员排行", 30, INK, heavy=True)
    if len(members) < data["active"]:
        label(210, 478, f"前 {len(members)} 名", 23, MUTED)
    label(1016, 478, "发言数  /  占比", 23, MUTED, "rm")
    line([(64, 514), (1016, 514)], "#E7EEF7")
    for i, row in enumerate(members):
        cy = 573 + i * 116
        if i:
            line([(64, cy - 58), (1016, cy - 58)], "#E7EEF7")
        if i < 3:
            tone, shade = (
                ("#B46C04", "#FFEFCA"),
                ("#597496", "#E7EEF8"),
                ("#B45A32", "#FFE5D6"),
            )[i]
            draw.polygon(
                points(
                    [
                        (72, cy + 7),
                        (95, cy + 7),
                        (99, cy + 25),
                        (83, cy + 20),
                        (68, cy + 25),
                    ]
                ),
                fill=shade,
            )
            circle(83, cy - 4, 19, shade)
            label(83, cy - 5, i + 1, 23, tone, "mm", True)
        else:
            label(83, cy, i + 1, 24, MUTED, "mm", True)
        name = readable(member_title(row), f"QQ {row['uid']}")
        color = COLORS[(int(row["uid"]) + 3) % len(COLORS)]
        circle(172, cy + 3, 37, "#EAF0F9")
        circle(172, cy, 37, color)
        initial = name[0].upper() if not name.startswith("QQ ") else row["uid"][-2:]
        label(172, cy, initial, 30, "#FFFFFF", "mm", True, 60)
        label(237, cy - 18, name, 30, INK, heavy=True, maxwidth=365)
        label(237, cy + 23, "最近发言  " + row["last"], 21, MUTED)
        box((616, cy - 5, 829, cy + 5), 5, "#E8EFFA")
        amount = max(4, 213 * row["n"] / members[0]["n"])
        box(
            (616, cy - 5, 616 + amount, cy + 5),
            min(5, amount / 2),
            "#5287FF" if i < 3 else "#91B6FA",
        )
        digits = f"{row['n']:,}"
        label(
            1016,
            cy - 17,
            digits,
            32 if len(digits) < 9 else 24,
            CORAL if i < 3 else INK,
            "rm",
            True,
            172,
        )
        label(1016, cy + 23, row["percent"], 23, JADE, "rm")
    if not members:
        label(540, 590, "本期暂无发言记录", 29, MUTED, "mm")
    label(44, height - 34, "Q 群管理工具", 21, MUTED)
    label(1036, height - 34, "北京时间  " + data["stamp"], 21, MUTED, "rm")
    out = io.BytesIO()
    card.resize((WIDTH, height), Image.Resampling.LANCZOS).save(out, format="PNG")
    return out.getvalue()
