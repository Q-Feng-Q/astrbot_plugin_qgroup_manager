"""可选构建工具。使用上游 Noto Sans SC 2.004 和 fonttools 生成离线榜单字体。"""

import sys
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont


def build(src, dest):
    font = TTFont(src)
    if font["name"].getDebugName(1) != "Noto Sans SC Thin":
        raise ValueError("请使用 NotoSansSC[wght].ttf")
    chars = set(range(32, 127)) | set(range(160, 256)) | set(range(0x2000, 0x2070))
    for a in range(0xA1, 0xF8):
        for b in range(0xA1, 0xFF):
            chars.update(map(ord, bytes([a, b]).decode("gb2312", errors="ignore")))
    chars.update(
        map(
            ord,
            "〇·…，。～•—–／％北京时间群聊统计总榜发言排行活跃记录暂无期人数成员条最近贡献占比高峰昨日上周本月今年至前名数据按小时完整",
        )
    )
    options = subset.Options()
    options.hinting = False
    options.layout_features = []
    options.name_IDs = [0, 1, 2, 3, 4, 5, 6, 8, 9, 11, 13, 14]
    tool = subset.Subsetter(options=options)
    tool.populate(unicodes=chars)
    tool.subset(font)
    instantiateVariableFont(font, {"wght": 500}, inplace=True)
    family = "QGroup Stats SC"
    for rec in font["name"].names:
        value = {
            1: family,
            2: "Regular",
            3: "QGroupStatsSC-Regular-2.004",
            4: family,
            6: "QGroupStatsSC-Regular",
            16: family,
            17: "Regular",
        }.get(rec.nameID)
        if value:
            rec.string = value.encode(rec.getEncoding())
    font.recalcTimestamp = False
    font.save(dest)


if __name__ == "__main__":
    build(Path(sys.argv[1]), Path(sys.argv[2]))
