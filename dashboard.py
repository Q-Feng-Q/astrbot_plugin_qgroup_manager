"""管理面板和 QQ 回图共用的群聊统计快照。"""

import io
from datetime import datetime, timedelta
from pathlib import Path

from .community import TZ


def snapshot(store, scope, days, now=None):
    if days not in (7, 30):
        raise ValueError("请选择近 7 天或近 30 天")
    now = now or datetime.now(TZ)
    dates = [
        (now.date() - timedelta(days=i)).isoformat() for i in reversed(range(days))
    ]
    daily = dict.fromkeys(dates, 0)
    people = {}
    with store.db() as db:
        for day, uid, n in db.execute(
            "SELECT day,uid,n FROM daily WHERE scope=? AND day BETWEEN ? AND ?",
            (scope, dates[0], dates[-1]),
        ):
            daily[day] += n
            people[uid] = people.get(uid, 0) + n
    total = sum(daily.values())
    top = sorted(people.items(), key=lambda pair: (-pair[1], pair[0]))[:5]
    return dict(
        group=scope.split(":")[1],
        stamp=now.strftime("%Y.%m.%d %H:%M"),
        daily=daily,
        total=total,
        active=len(people),
        top=top,
    )


def summary(data):
    return "\n".join(
        [
            f"群 {data['group']} · 近 {len(data['daily'])} 天",
            f"发言 {data['total']} 条，活跃 {data['active']} 人，今日 {list(data['daily'].values())[-1]} 条",
            *(f"{i}. QQ {uid} · {n} 条" for i, (uid, n) in enumerate(data["top"], 1)),
        ]
    )


def picture(data):
    from PIL import Image, ImageDraw, ImageFont

    font = next(
        (
            f
            for f in (
                "C:/Windows/Fonts/msyh.ttc",
                "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
                "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
                "/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf",
            )
            if Path(f).is_file()
        ),
        None,
    )
    if not font:
        raise OSError("缺少中文字体")
    im = Image.new("RGB", (1080, 1136), "#F1F5FC")
    d = ImageDraw.Draw(im)
    ink, muted, blue = "#132A50", "#536B8D", "#295CF0"
    fonts = {}

    def label(x, y, value, size=26, color=ink, anchor="lm", bold=False):
        if size not in fonts:
            fonts[size] = ImageFont.truetype(font, size)
        d.text(
            (x, y),
            str(value),
            font=fonts[size],
            fill=color,
            anchor=anchor,
            stroke_width=int(bold),
        )

    dates = list(data["daily"])
    values = list(data["daily"].values())
    days = len(values)
    d.rectangle((0, 0, 1080, 210), "#122F62")
    d.ellipse((782, -440, 1430, 198), "#183E81")
    d.ellipse((913, -250, 1300, 146), "#204D9D")
    label(46, 58, "群聊统计", 44, "white", bold=True)
    label(48, 115, f"群 {data['group']}    /    近 {days} 天", 26, "#CADEFF")
    label(1030, 87, data["stamp"] + "  北京时间", 23, "white", "rm")
    for i, (title, n) in enumerate(
        zip(
            ("累计发言", "活跃成员", "今日发言", "日均发言"),
            (data["total"], data["active"], values[-1], round(data["total"] / days, 1)),
        )
    ):
        x = 36 + i * 256
        d.rounded_rectangle((x, 164, x + 240, 312), 21, "white")
        label(x + 22, 204, title, 25, muted)
        label(
            x + 22,
            262,
            f"{n:,}",
            40 if n < 1000000 else 30,
            blue if i == 0 else ink,
            bold=True,
        )
    d.rounded_rectangle((36, 336, 1044, 660), 22, "white")
    label(65, 382, "每日发言", 30, bold=True)
    peak = max(values)
    label(1010, 382, f"单日最高  {peak:,} 条", 24, blue, "rm")
    for y in (455, 523, 591):
        d.line((64, y, 1016, y), "#E5EDF9", 2)
    step = 950 / days
    for i, n in enumerate(values):
        x = 65 + (i + 0.5) * step
        y = 591 - 134 * n / max(peak, 1)
        w = min(35, step * 0.33)
        if n:
            d.rounded_rectangle(
                (x - w, y, x + w, 591),
                min(7, (591 - y) / 2),
                blue if n == peak else "#84B5FD",
            )
        if days == 7 or (n and i == values.index(peak)):
            label(max(118, min(960, x)), y - 20, f"{n:,}", 21, ink, "mm")
        if days == 7 or i in (0, 6, 12, 18, 24, 29):
            label(
                max(100, min(980, x)),
                624,
                dates[i][5:].replace("-", "/"),
                21,
                muted,
                "mm",
            )
    d.rounded_rectangle((36, 684, 1044, 1078), 22, "white")
    label(65, 730, "发言排行", 30, bold=True)
    label(1010, 730, "发言量   /   占比", 23, muted, "rm")
    if not data["top"]:
        label(540, 902, "本期暂无发言记录", 28, muted, "mm")
    for i, (uid, n) in enumerate(data["top"]):
        y = 798 + i * 59
        label(66, y, f"0{i + 1}", 24, blue, bold=True)
        label(130, y, f"QQ {uid}", 25)
        d.rounded_rectangle((410, y - 7, 746, y + 7), 7, "#EDF2FC")
        d.rounded_rectangle(
            (410, y - 7, 410 + max(2, 336 * n / data["top"][0][1]), y + 7),
            7,
            blue if not i else "#83B3FF",
        )
        label(885, y, f"{n:,}", 24, ink, "rm")
        label(1010, y, f"{n / data['total']:.1%}", 23, muted, "rm")
    label(
        40,
        1106,
        "Q 群管理    /    仅统计已记录的普通消息，未记录日期按 0 计算",
        21,
        muted,
    )
    out = io.BytesIO()
    im.save(out, format="PNG")
    return out.getvalue()
