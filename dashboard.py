"""群聊统计读模型。面板、下载、群内图片和文字降级使用同一份快照。"""

from collections import Counter
from datetime import date, timedelta

from .stats_periods import Period, local_time, period_for

IMAGE_LIMIT = 10


def _trend(db, scope, span, daily, total, now):
    """不使用 recent 推算老数据的小时分布，未开启统计的时间段不补录。"""
    first = date.fromisoformat(min(daily)) if span.key == "总" and daily else span.start
    end = span.end
    if not total:
        return dict(unit="", labels=[], values=[], complete=True)
    if span.key == "日":
        by_hour = dict(
            db.execute(
                "SELECT hour,n FROM speech_hours WHERE scope=? AND day=?",
                (scope, end.isoformat()),
            )
        )
        hours = range(now.hour + 1 if end == now.date() else 24)
        labels = [f"{i:02d}:00" for i in hours]
        values = [by_hour.get(i, 0) for i in hours]
        # 升级当天可能同时存在旧的日汇总和新的小时计数。
        if sum(values) != total:
            return dict(unit="小时", labels=[], values=[], complete=False)
        return dict(unit="小时", labels=labels, values=values, complete=True)
    days = (end - first).days + 1
    if span.key == "年" or (span.key == "总" and days > 31):
        count = (end.year - first.year) * 12 + end.month - first.month + 1
        monthly = count <= 24
        length = 7 if monthly else 4
        bins = Counter()
        for day, n in daily.items():
            bins[day[:length]] += n
        if monthly:
            labels = [
                f"{first.year + (first.month - 1 + i) // 12:04d}-{(first.month - 1 + i) % 12 + 1:02d}"
                for i in range(count)
            ]
        else:
            labels = [str(y) for y in range(first.year, end.year + 1)]
        return dict(
            unit="月" if monthly else "年",
            labels=labels,
            values=[bins[k] for k in labels],
            complete=True,
        )
    labels = [(first + timedelta(days=i)).isoformat() for i in range(days)]
    return dict(
        unit="日",
        labels=labels,
        values=[daily.get(k, 0) for k in labels],
        complete=True,
    )


def _snapshot(db, scope, span, now):
    dates = (span.start.isoformat(), span.end.isoformat())
    args = (scope, *dates)
    daily = dict(
        db.execute(
            """SELECT day,sum(n) FROM daily WHERE scope=? AND day BETWEEN ? AND ?
        AND n>0 GROUP BY day ORDER BY day""",
            args,
        )
    )
    first_day = next(iter(daily), None)
    members = [
        dict(
            rank=rank,
            uid=str(uid),
            n=n,
            first=first,
            last=last,
            days=days,
            peak=peak,
            name="",
        )
        for rank, (uid, n, first, last, days, peak) in enumerate(
            db.execute(
                """SELECT uid,sum(n) AS total,min(day),max(day),count(*),max(n)
            FROM daily WHERE scope=?
            AND day BETWEEN ? AND ? AND n>0 GROUP BY uid ORDER BY total DESC,uid""",
                args,
            ),
            1,
        )
    ]
    total = sum(daily.values())
    for row in members:
        row["percent"] = f"{row['n'] / total:.1%}"
    trend = _trend(db, scope, span, daily, total, now)
    if span.key in ("7天", "30天", "周", "月", "日"):
        daily = {
            (span.start + timedelta(days=i)).isoformat(): daily.get(
                (span.start + timedelta(days=i)).isoformat(), 0
            )
            for i in range((span.end - span.start).days + 1)
        }
    return dict(
        group=scope.split(":")[1],
        group_name="",
        bot=scope.split(":")[0],
        stamp=now.strftime("%Y.%m.%d %H:%M"),
        today=now.date().isoformat(),
        **span.describe(first_day),
        total=total,
        active=len(members),
        members=members,
        trend=trend,
        daily=daily,
        top=[(int(r["uid"]), r["n"]) for r in members[:5]],
    )


def snapshot(store, scope, days="总", now=None, *, period=None):
    """兼容旧版的近 7/30 天入口。新入口直接传递日历周期。"""
    now = local_time(now)
    key = period if period is not None else days
    if type(key) is int and key in (7, 30):
        key = f"{key}天"
    span = key if isinstance(key, Period) else period_for(key, now=now)
    with store.db() as db:
        db.execute("BEGIN")
        return _snapshot(db, scope, span, now)


def group_stats(store, scopes, span):
    return board_snapshot(store, scopes, None, span, None)[0]


def board_snapshot(store, scopes, selected, span, now):
    """群列表与选中榜单使用同一读事务，无需重复汇总当前群的所有历史记录。"""
    last = span.end
    days = [(last - timedelta(days=n)).isoformat() for n in range(6, -1, -1)]
    groups = {}
    with store.db() as db:
        db.execute("BEGIN")
        default = store.current("*", db)[1].get("stats", False)
        enabled = [
            s for s in scopes if store.current(s, db)[1].get("stats", default) is True
        ]
        data = _snapshot(db, selected, span, now) if selected in enabled else None
        for i in range(0, len(enabled), 400):
            batch = enabled[i : i + 400]
            placeholders = ",".join("?" for _ in batch)
            for key in batch:
                groups[key] = dict(total=0, active=0, spark=[0] * 7)
            others = [k for k in batch if k != selected]
            if others:
                marks = ",".join("?" for _ in others)
                for scope, n, users in db.execute(
                    f"""SELECT scope,sum(n),count(DISTINCT uid) FROM daily
                        WHERE scope IN ({marks}) AND day BETWEEN ? AND ? AND n>0 GROUP BY scope""",
                    (*others, span.start.isoformat(), last.isoformat()),
                ):
                    groups[scope].update(total=n, active=users)
            for scope, day, n in db.execute(
                f"""SELECT scope,day,sum(n) FROM daily WHERE scope IN ({placeholders})
                 AND day BETWEEN ? AND ? AND n>0 GROUP BY scope,day""",
                (*batch, days[0], days[-1]),
            ):
                if day in days:
                    groups[scope]["spark"][days.index(day)] = n
        if data:
            groups[selected].update(total=data["total"], active=data["active"])
    return groups, data


def period_text(data):
    start, end = data["start"], data["end"]
    if data["period"] == "总" and not data["total"]:
        return "全部记录"
    return start if start == end else f"{start} 至 {end}"


def member_title(row):
    return row["name"] or f"QQ {row['uid']}"


def summary(data):
    name = data["group_name"] or "群 " + data["group"]
    lines = [
        f"{name} · {data['title']}  {period_text(data)}",
        f"发言 {data['total']:,} 条，活跃 {data['active']:,} 人",
        *(
            f"{r['rank']}. {member_title(r)} · {r['n']:,} 条 · {r['percent']}"
            for r in data["members"][:IMAGE_LIMIT]
        ),
    ]
    if not data["total"]:
        lines.append("本期暂无发言记录")
    return "\n".join(lines)


def picture(data):
    from .stats_image import render

    return render(data, IMAGE_LIMIT)
