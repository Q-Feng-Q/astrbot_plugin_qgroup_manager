"""按群存储、静态规则、发言统计。消息正文不落盘。"""

import asyncio
import json
import re
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone

from .onebot import OneBot
from .policy import resolve

DEFAULT = dict(
    stats=False,
    review_group="",
    review_users=[],
    builtin=False,
    recall=False,
    escalate=False,
    join_level=0,
    join_attempts=0,
    newcomer=0,
    join_block=[],
    leave_review=False,
    words=[],
    exempt=[],
    flood=0,
    window=10,
    night="",
    seconds=60,
    punish=False,
    welcome="",
    farewell="",
    join_allow=[],
    join_deny=[],
    join_mode="off",
    repeat=1,
    milestone=0,
    votes=0,
    report_at="",
    period="日",
)
TZ = timezone(timedelta(hours=8))
PERIODS = ("昨日", "日", "周", "月", "年", "总")


def validate(data):
    if not isinstance(data, dict) or data.keys() - DEFAULT.keys():
        raise ValueError("配置项无效")
    for k, v in data.items():
        if type(v) is not type(DEFAULT[k]):
            raise ValueError("配置类型错误")
        if isinstance(v, list) and (
            len(v) > 200 or any(not isinstance(w, str) or not w.strip() or len(w) > 80 for w in v)
        ):
            raise ValueError("每个列表最多200项，每项1至80字")
        if isinstance(v, str) and len(v) > 300:
            raise ValueError("内容太长")
    row = DEFAULT | data
    targets = row["review_users"]
    if (
        len(targets) > 20
        or len(set(targets)) != len(targets)
        or any(
            not re.fullmatch("[1-9][0-9]{4,11}", v)
            for v in targets + ([row["review_group"]] if row["review_group"] else [])
        )
    ):
        raise ValueError("请填写正确的审核群号和审核 QQ，最多 20 个不重复的账号")
    for k, low, high in (
        ("join_level", 0, 200),
        ("join_attempts", 0, 100),
        ("newcomer", 0, 3600),
        ("flood", 0, 100),
        ("window", 1, 600),
        ("seconds", 1, 3600),
        ("repeat", 1, 10),
        ("milestone", 0, 100000),
    ):
        if not low <= row[k] <= high:
            raise ValueError(f"{k} 超出范围")
    if row["night"] and not re.fullmatch(
        r"(?:[01]\d|2[0-3]):[0-5]\d-(?:[01]\d|2[0-3]):[0-5]\d", row["night"]
    ):
        raise ValueError("宵禁时间格式应为 23:00-06:00")
    if not 0 <= row["votes"] <= 100 or row["period"] not in PERIODS:
        raise ValueError("票数或榜单范围有误")
    if row["report_at"] and not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", row["report_at"]):
        raise ValueError("推送时间格式为 HH:MM")
    if row["join_mode"] not in ("off", "manual", "rules"):
        raise ValueError("审核模式无效")
    return row


def check(cfg, actor, text, count, clock):
    if str(actor) in cfg["exempt"]:
        return "exempt"
    if cfg["builtin"] and re.search(r"免费领取红包|兼职刷单返利|加群领福利|代开发票", text):
        return "builtin"
    if any(w.casefold() in text.casefold() for w in cfg["words"]):
        return "word"
    if cfg["flood"] and count >= cfg["flood"]:
        return "flood"
    if cfg["night"]:
        start, end = cfg["night"].split("-")
        if start <= clock < end or (start > end and (clock >= start or clock < end)):
            return "night"
    return "clear"


class Community:
    def __init__(self, path):
        self.path = path
        self._serial = asyncio.Lock()
        with self.db() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
            CREATE TABLE IF NOT EXISTS settings(scope TEXT,rev INTEGER,data TEXT,
              PRIMARY KEY(scope,rev));
            CREATE TABLE IF NOT EXISTS attempts(scope TEXT,uid INTEGER,t INTEGER);
            CREATE INDEX IF NOT EXISTS attempts_time ON attempts(scope,uid,t);
            CREATE TABLE IF NOT EXISTS departed(scope TEXT,uid INTEGER,PRIMARY KEY(scope,uid));
            CREATE TABLE IF NOT EXISTS daily(scope TEXT,day TEXT,uid INTEGER,n INTEGER,
              PRIMARY KEY(scope,day,uid));
            CREATE TABLE IF NOT EXISTS recent(scope TEXT,mid TEXT,uid INTEGER,t INTEGER,
              PRIMARY KEY(scope,mid));
            CREATE INDEX IF NOT EXISTS recent_time ON recent(t);
            CREATE INDEX IF NOT EXISTS recent_user ON recent(scope,uid,t);
            CREATE TABLE IF NOT EXISTS violations(scope TEXT,uid INTEGER,t INTEGER,reason TEXT,result TEXT);
            CREATE INDEX IF NOT EXISTS violations_t ON violations(scope,t);
            """)

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path, timeout=1)) as db, db:
            yield db

    def attempt(self, scope, uid):
        with self.db() as db:
            now = int(time.time())
            db.execute("DELETE FROM attempts WHERE t<=?", (now - 86400,))
            db.execute("INSERT INTO attempts VALUES(?,?,?)", (scope, uid, now))
            return db.execute(
                "SELECT count(*) FROM attempts WHERE scope=? AND uid=?", (scope, uid)
            ).fetchone()[0]

    async def changed_membership(self, api, manager, config, bot, uid, field, stamp):
        scope = f"{bot}:{api.group}"
        cfg = self.config(scope)
        state = resolve(config, bot, api.group, "mute")
        if not state.enabled or state.simulate or scope not in config.get("auto_groups", []):
            return
        if field == "farewell" and cfg["leave_review"]:
            with self.db() as db:
                db.execute("INSERT OR IGNORE INTO departed VALUES(?,?)", (scope, uid))
        if field == "welcome":
            with self.db() as db:
                db.execute("DELETE FROM departed WHERE scope=? AND uid=?", (scope, uid))
            if (
                stamp
                and 0 < cfg["newcomer"] <= state.limit
                and await api.rank(uid) == 1
                and await api.rank(bot) >= 2
                and state == resolve(config, bot, api.group, "mute")
                and cfg == self.config(scope)
                and scope in config.get("auto_groups", [])
            ):
                await manager.invoke(
                    api,
                    bot,
                    bot,
                    uid,
                    f"new:{uid}:{stamp}",
                    "set_group_ban",
                    dict(group_id=api.group, user_id=uid, duration=cfg["newcomer"]),
                    False,
                )

    def current(self, scope):
        with self.db() as db:
            row = db.execute(
                "SELECT rev,data FROM settings WHERE scope=? ORDER BY rev DESC LIMIT 1", (scope,)
            ).fetchone()
        return (row[0], json.loads(row[1])) if row else (0, {})

    def config(self, scope):
        with self.db() as db:
            rows = dict(
                db.execute(
                    """SELECT scope,data FROM settings AS s
                WHERE scope IN ('*',?) AND rev=(SELECT max(rev) FROM settings WHERE scope=s.scope)""",
                    (scope,),
                )
            )
        return validate(json.loads(rows.get("*", "{}")) | json.loads(rows.get(scope, "{}")))

    def save(self, scope, rev, data):
        validate(data)
        if scope == "*" and (data.get("review_group") or data.get("review_users")):
            raise ValueError("请为每个群单独配置审核通知")
        if scope != "*" and (
            data.get("review_group") == scope.split(":")[-1]
            or scope.split(":")[0] in data.get("review_users", [])
        ):
            raise ValueError("不能将原群或机器人自身设为审核目标")
        if scope != "*" and not re.fullmatch(r"[1-9]\d*:[1-9]\d*", scope):
            raise ValueError("群范围无效")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if self.current(scope)[0] != rev:
                raise ValueError("配置已变化，请刷新")
            db.execute("INSERT INTO settings VALUES(?,?,?)", (scope, rev + 1, json.dumps(data)))

    def report(self, scope, uid, period, personal=False, now=None):
        if period not in PERIODS:
            return "请选择日、周、月、年或总榜"
        day = (now or datetime.now(TZ)).date()
        if period == "昨日":
            day -= timedelta(days=1)
        first = {
            "昨日": day,
            "日": day,
            "周": day - timedelta(days=day.weekday()),
            "月": day.replace(day=1),
            "年": day.replace(month=1, day=1),
            "总": "0000-01-01",
        }[period]
        with self.db() as db:
            rows = db.execute(
                """SELECT uid,sum(n) AS total FROM daily WHERE scope=? AND day>=?
                  AND day<=? GROUP BY uid ORDER BY total DESC,uid""",
                (scope, str(first), str(day)),
            ).fetchall()
        if personal:
            return next(
                (f"{period}榜第{i}名，发言{n}次" for i, (u, n) in enumerate(rows, 1) if u == uid),
                "本期暂无发言记录",
            )
        return f"发言{period}榜\n" + (
            "\n".join(f"{i}. {u} · {n}次" for i, (u, n) in enumerate(rows[:10], 1)) or "暂无记录"
        )

    def observe(self, scope, uid, mid, text, cfg, now):
        ts = int(now.timestamp())
        with self.db() as db:
            db.execute("DELETE FROM recent WHERE t<?", (ts - 86400,))
            if not db.execute(
                "INSERT OR IGNORE INTO recent VALUES(?,?,?,?)", (scope, str(mid), uid, ts)
            ).rowcount:
                return "duplicate", 0
            n = 0
            if cfg["stats"]:
                n = db.execute(
                    """INSERT INTO daily VALUES(?,?,?,1) ON CONFLICT(scope,day,uid)
                    DO UPDATE SET n=n+1 RETURNING n""",
                    (scope, str(now.date()), uid),
                ).fetchone()[0]
            count = (
                db.execute(
                    "SELECT count(*) FROM recent WHERE scope=? AND uid=? AND t>?",
                    (scope, uid, ts - cfg["window"]),
                ).fetchone()[0]
                if cfg["flood"]
                else 0
            )
            return check(cfg, uid, text, count, now.strftime("%H:%M")), n

    async def process(self, call, config, bot, gid, uid, mid, text):
        scope = f"{bot}:{gid}"
        state = resolve(config, bot, gid, "mute")
        if not state.enabled or not mid or uid == bot:
            return
        cfg = await asyncio.to_thread(self.config, scope)
        triggers = config.get("semantic_triggers", [])
        candidate = scope in config.get("semantic_groups", []) and any(
            isinstance(w, str) and w.strip() and w in text for w in triggers
        )
        if not candidate and not any(
            cfg[k] for k in ("stats", "words", "night", "flood", "builtin")
        ):
            return
        now = datetime.now(TZ)
        async with self._serial:
            reason, n = await asyncio.to_thread(self.observe, scope, uid, mid, text, cfg, now)
        if resolve(config, bot, gid, "mute") != state:
            return
        if reason == "clear" and candidate and hasattr(self, "semantic"):
            if await self.semantic.ask(scope, uid, "message", text) == "review":
                with self.db() as db:
                    db.execute(
                        "INSERT INTO violations VALUES(?,?,?,?,?)",
                        (scope, uid, int(time.time()), "semantic", "review"),
                    )
        if reason in ("clear", "exempt", "duplicate"):
            if (
                scope in config.get("auto_groups", [])
                and n
                and cfg["milestone"]
                and n % cfg["milestone"] == 0
                and not state.simulate
            ):
                return f"{uid} 今日发言已达 {n} 次"
            return
        api = OneBot(call, gid)
        result = "observed"
        if cfg["punish"] and cfg["seconds"] <= state.limit:
            if await api.rank(uid) != 1 or await api.rank(bot) < 2:
                result = "protected"
            elif state.simulate:
                result = "simulated"
            elif (
                resolve(config, bot, gid, "mute") == state
                and self.config(scope) == cfg
                and scope in config.get("auto_groups", [])
            ):
                result = "pending"
        async with self._serial:
            row, result, duration = await asyncio.to_thread(
                self.reserve, scope, uid, cfg, state, reason, result
            )
        if result == "pending":
            try:
                if (
                    resolve(config, bot, gid, "mute") != state
                    or self.config(scope) != cfg
                    or scope not in config.get("auto_groups", [])
                ):
                    raise ValueError
                if cfg["recall"] and scope in config.get("message_groups", []):
                    try:
                        await api.call_private("delete_msg", message_id=int(mid))
                        recalled = "success"
                    except Exception:
                        recalled = "unknown"
                    with self.db() as db:
                        db.execute(
                            "INSERT INTO violations VALUES(?,?,?,?,?)",
                            (scope, uid, int(time.time()), "recall", "recall_" + recalled),
                        )
                    if (
                        resolve(config, bot, gid, "mute") != state
                        or self.config(scope) != cfg
                        or scope not in config.get("auto_groups", [])
                    ):
                        raise ValueError
                await api.change("mute", uid, duration, "")
                result = "success"
            except Exception:
                result = "unknown"
            with self.db() as db:
                db.execute("UPDATE violations SET result=? WHERE rowid=?", (result, row))

    def reserve(self, scope, uid, cfg, state, reason, result):
        ts = int(time.time())
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            duration = cfg["seconds"]
            if cfg["escalate"]:
                strikes = db.execute(
                    """SELECT count(*) FROM violations
                    WHERE scope=? AND uid=? AND t>? AND result='success'""",
                    (scope, uid, ts - 86400),
                ).fetchone()[0]
                duration = min(state.limit, duration * 2 ** min(strikes, 6))
            previous = db.execute(
                """SELECT uid,result FROM violations WHERE scope=? AND t>?""", (scope, ts - 60)
            ).fetchall()
            live = [u for u, r in previous if r in ("pending", "success", "unknown")]
            if result == "pending":
                if uid in live or len(live) >= 3:
                    result = "limited"
                elif (
                    sum(u == uid and not r.startswith("recall_") for u, r in previous) + 1
                    < cfg["repeat"]
                ):
                    result = "counting"
            row = db.execute(
                "INSERT INTO violations VALUES(?,?,?,?,?)", (scope, uid, ts, reason, result)
            ).lastrowid
        return row, result, duration

    def snapshot(self, scopes):
        output = {}
        with self.db() as db:
            for scope in ["*", *scopes]:
                rev, values = self.current(scope)
                item = dict(rev=rev, values=values, effective=self.config(scope))
                item["history"] = [
                    (r, json.loads(s))
                    for r, s in db.execute(
                        "SELECT rev,data FROM settings WHERE scope=? ORDER BY rev DESC LIMIT 8",
                        (scope,),
                    )
                ]
                if scope != "*":
                    item["violations"] = db.execute(
                        """SELECT t,uid,reason,result FROM violations
                        WHERE scope=? ORDER BY rowid DESC LIMIT 30""",
                        (scope,),
                    ).fetchall()
                output[scope] = item
        return output
