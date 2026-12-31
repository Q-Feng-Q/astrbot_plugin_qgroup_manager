"""群聊统计、文字榜和图片榜共用的北京时间日历周期。"""

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

TZ = timezone(timedelta(hours=8))
PERIODS = ("昨日", "日", "周", "月", "年", "总")
DASHBOARD_PERIODS = ("总", "日", "周", "月", "年", "7天", "30天")
ALIASES = {
    "总": ("", "总", "全部", "累计", "历史", "总计"),
    "日": ("日", "今天", "今日", "当天"),
    "周": ("周", "本周", "这周"),
    "月": ("月", "本月", "这个月"),
    "年": ("年", "今年", "本年"),
    "7天": ("7天", "近7天", "最近7天"),
    "30天": ("30天", "近30天", "最近30天"),
}
PREVIOUS = {
    "昨天": "日",
    "昨日": "日",
    "上周": "周",
    "上星期": "周",
    "上月": "月",
    "上个月": "月",
    "去年": "年",
    "上年": "年",
}
STAT_SWITCHES = {
    "开启群聊统计": True,
    "关闭群聊统计": False,
    "开启统计": True,
    "关闭统计": False,
}
STAT_QUERIES = ("群聊统计", "群统计")
STAT_COMMANDS = (
    "发送群聊统计图",
    "发送群聊统计",
    "发群聊统计图",
    "发群聊统计",
    "发统计图",
    "群聊统计图",
    "群统计图",
    *STAT_QUERIES,
)
USAGE = "请发送「@机器人 发送群聊统计」查看总榜，或在后面加「今天」「本周」「上月」「今年」「近7天」等周期。"


def local_time(now=None):
    if now is None:
        return datetime.now(TZ)
    return now.astimezone(TZ) if now.tzinfo else now.replace(tzinfo=TZ)


@dataclass(frozen=True)
class Period:
    key: str
    start: date
    end: date
    title: str
    previous: str
    following: str
    current: bool

    def describe(self, first_day=None):
        start = (
            (first_day or self.end.isoformat())
            if self.key == "总"
            else self.start.isoformat()
        )
        return dict(
            period=self.key,
            title=self.title,
            start=start,
            end=self.end.isoformat(),
            previous=self.previous,
            following=self.following,
            current=self.current,
        )


def period_for(key, anchor=None, now=None):
    """自然周从周一开始。本期截止今天，历史周期截止其最后一天。"""
    today = local_time(now).date()
    if key not in DASHBOARD_PERIODS:
        raise ValueError("统计周期无效")
    if anchor is not None:
        if (
            key == "总"
            or not isinstance(anchor, str)
            or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", anchor)
        ):
            raise ValueError("统计日期无效")
        selected = date.fromisoformat(anchor)
        if not date(1970, 1, 1) <= selected <= today:
            raise ValueError("请选择不晚于今天的日期")
    else:
        selected = today
    if key == "总":
        return Period(key, date.min, today, "总榜", "", "", True)
    if key == "日":
        start = end = selected
        title = (
            "今日"
            if start == today
            else "昨日"
            if start == today - timedelta(days=1)
            else "日榜"
        )
    elif key == "周":
        start = selected - timedelta(days=selected.weekday())
        end = start + timedelta(days=6)
        title = (
            "本周"
            if today <= end
            else "上周"
            if today <= end + timedelta(days=7)
            else "周榜"
        )
    elif key == "月":
        start = selected.replace(day=1)
        end = (start + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        title = "本月" if today <= end else f"{start.year} 年 {start.month} 月"
    elif key == "年":
        start = selected.replace(day=1, month=1)
        end = selected.replace(day=31, month=12)
        title = "今年" if today <= end else f"{start.year} 年"
    else:
        count = int(key[:-1])
        start, end = selected - timedelta(days=count - 1), selected
        title = f"近 {count} 天"
    prev = start - timedelta(days=1)
    following = end + timedelta(days=int(key[:-1]) if key.endswith("天") else 1)
    return Period(
        key,
        start,
        min(end, today),
        title,
        prev.isoformat() if prev.year >= 1970 else "",
        min(today, following).isoformat() if end < today else "",
        today <= end,
    )


def parse_period(text, now=None):
    """群内仅接受约定短语，与其他 @ 对话和管理指令隔离。"""
    now = local_time(now)
    word = "".join(text.split()).removesuffix("图片").removesuffix("榜")
    if word in PREVIOUS:
        key = PREVIOUS[word]
        return period_for(key, period_for(key, now=now).previous, now)
    for key, words in ALIASES.items():
        if word in words:
            return period_for(key, now=now)
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", word):
        return period_for("日", word, now)
    raise ValueError(USAGE)


def short_command(word):
    """额外识别「群聊统计周榜」等无空格写法，不接管泛化的 @ 聊天。"""
    for prefix in STAT_COMMANDS:
        if word.startswith(prefix) and word != prefix:
            suffix = word[len(prefix) :]
            if prefix in STAT_QUERIES and suffix in ("开启", "关闭"):
                return [prefix, suffix]
            try:
                parse_period(suffix)
            except ValueError:
                continue
            return [prefix, suffix]
    return None
