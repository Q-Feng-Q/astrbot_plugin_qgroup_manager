"""排名卡片仅渲染统计结果，不包含头像、消息内容或外部资源。"""

import time
import uuid
from pathlib import Path


def render(text, folder, kind, theme="海蓝"):
    folder = Path(folder)
    folder.mkdir(exist_ok=True, parents=True)
    for item in folder.glob("ranking-*.*"):
        if item.suffix in (".png", ".pdf") and item.stat().st_mtime < time.time() - 86400:
            item.unlink(missing_ok=True)
    path = folder / f"ranking-{uuid.uuid4().hex}.{kind}"
    dark, accent, light = {
        "海蓝": ("#123857", "#0B7882", "#EDF8FA"),
        "松绿": ("#183D35", "#397C55", "#EEF7EF"),
        "暮紫": ("#30264A", "#674AB2", "#F3F1FA"),
    }[theme]
    lines = text.splitlines()
    h = 180 + len(lines) * 62
    if kind == "pdf":
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.cidfonts import UnicodeCIDFont
        from reportlab.pdfgen.canvas import Canvas

        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
        c = Canvas(str(path), pagesize=(660, h))
        c.setFillColor(light)
        c.rect(0, 0, 660, h, fill=1, stroke=0)
        c.setFillColor(dark)
        c.rect(0, h - 112, 660, 112, fill=1, stroke=0)
        c.setFillColor("#FFFFFF")
        c.setFont("STSong-Light", 28)
        c.drawString(32, h - 68, "Q 群管理  /  发言统计")
        for i, line in enumerate(lines):
            c.setFillColor(accent if i == 0 else dark)
            c.setFont("STSong-Light", 22)
            c.drawString(36, h - 165 - 62 * i, line)
        c.save()
    elif kind == "png":
        from PIL import Image, ImageDraw, ImageFont

        font = next(
            Path(f)
            for f in (
                "C:/Windows/Fonts/msyh.ttc",
                "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
                "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
            )
            if Path(f).is_file()
        )
        im = Image.new("RGB", (660, h), light)
        draw = ImageDraw.Draw(im)
        draw.rectangle((0, 0, 660, 112), fill=dark)
        draw.text(
            (32, 32), "Q 群管理  /  发言统计", font=ImageFont.truetype(str(font), 30), fill="white"
        )
        face = ImageFont.truetype(str(font), 23)
        for i, line in enumerate(lines):
            y = 136 + i * 62
            draw.rounded_rectangle((20, y, 640, y + 54), 12, fill="white")
            draw.text((36, y + 10), line, font=face, fill=accent if i < 4 else dark)
        im.save(path)
    else:
        raise ValueError
    return str(path)
