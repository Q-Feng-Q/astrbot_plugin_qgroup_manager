"""按群存储、静态规则、发言统计。消息正文不落盘。"""

import asyncio
import json
import re
import sqlite3
import time
from collections import OrderedDict
from contextlib import closing, contextmanager
from datetime import datetime
from typing import NamedTuple

from . import discipline, group_admins, insights, review_queue, review_texts
from .delivery import has_review, message_change, same_rules
from .discipline import BEHAVIOR
from .fixed import first, match_word, normalize, review_label, validate_rules
from .notices import DEFAULTS as NOTICE_DEFAULTS
from .notices import Notices, active
from .onebot import OneBot
from .policy import group_allowed, resolve
from .stats_periods import PERIODS, TZ, local_time, parse_period

SCENES = ("message", "join", "command", "card", "appeal", "title")
ISSUES = {
    "failed": "failure",
    "invalid": "failure",
    "limited": "quota",
    "sensitive": "sensitive",
}


def resolve_fallback(cfg, scene, verdict):
    # 已失效的请求不代表规则未匹配，不能触发默认动作或转交人工。
    if verdict == "stale":
        return "ignore"
    issue = ISSUES.get(verdict)
    if issue:
        choice = cfg[issue + "_policy"]
        if choice == "human":
            return "human" if fallback(cfg, scene) == "human" else "ignore"
        if choice == "ignore":
            return "ignore"
    return fallback(cfg, scene)


def fallback(cfg, scene):
    if cfg[scene + "_human"] and has_review(cfg):
        return "human"
    return cfg[scene + "_default"]


DEFAULT = dict(
    **{
        scene + suffix: value
        for scene in SCENES
        for suffix, value in (
            ("_model", True),
            ("_human", True),
            ("_default", "ignore"),
        )
    },
    failure_policy="human",
    quota_policy="human",
    sensitive_policy="human",
    delivery_policy="audit",
    timeout_policy="audit",
    **discipline.DEFAULTS,
    duplicate_limit=0,
    behavior_action="enforce",
    fixed_rules=[],
    fuse_limit=3,
    fuse_minutes=5,
    stats=False,
    llm_rules=[],
    join_llm_rules=[],
    llm_all=False,
    model_limit=-1,
    model_cache_seconds=60,
    debug_mode=False,
    review_mode="auto",
    review_group="",
    review_users=[],
    review_reminder=0,
    review_role_watch=False,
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
    **NOTICE_DEFAULTS,
    join_allow=[],
    join_deny=[],
    join_mode="off",
    repeat=1,
    milestone=0,
    votes=0,
    report_at="",
    report_image=False,
    period="日",
)
DEFAULT.update(message_default="allow", card_default="allow")
CONTENT = ("card", "appeal", "title")
for scene in CONTENT:
    DEFAULT.update(
        {scene + "_allow": [], scene + "_deny": [], scene + "_llm_rules": []}
    )
    DEFAULT[scene + "_enabled"] = False


def validate(data, *, partial=False):
    if not isinstance(data, dict) or data.keys() - DEFAULT.keys():
        raise ValueError("配置项无效")
    for k, v in data.items():
        if type(v) is not type(DEFAULT[k]):
            raise ValueError("配置类型错误")
        if k == "fixed_rules":
            validate_rules(v)
            continue
        if isinstance(v, list) and (
            len(v) > 200
            or any(not isinstance(w, str) or not w.strip() or len(w) > 80 for w in v)
        ):
            raise ValueError("每个列表最多200项，每项1至80字")
        if isinstance(v, str) and len(v) > 300:
            raise ValueError("内容太长")
    row = DEFAULT | data
    for field in ("failure_policy", "quota_policy", "sensitive_policy"):
        if row[field] not in ("human", "default", "ignore"):
            raise ValueError("异常方式不正确")
    if any(
        row[k] not in ("audit", "ignore") for k in ("delivery_policy", "timeout_policy")
    ):
        raise ValueError("投递策略不正确")
    if row["behavior_action"] not in ("enforce", "observe", "human"):
        raise ValueError("行为处理方式不正确")
    for rules in (
        row["llm_rules"],
        row["join_llm_rules"],
        *(row[k + "_llm_rules"] for k in CONTENT),
    ):
        if len(rules) > 12 or any(
            not re.fullmatch(r"(允许|拒绝)[：:]\s*\S.*", rule) for rule in rules
        ):
            raise ValueError("每组最多 12 条 LLM 规则，每行以允许：或拒绝：开头")
    if any(
        row[scene + "_default"] not in ("allow", "deny", "ignore") for scene in SCENES
    ):
        raise ValueError("默认方式需为放行、拒绝或忽略")
    targets = row["review_users"]
    if row["review_mode"] not in ("auto", "current", "custom", "none"):
        raise ValueError("审核通知方式无效")
    if not partial and row["review_mode"] == "custom" and not row["review_group"]:
        raise ValueError("请选择审核群或填写群号")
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
        ("points_hours", 1, 720),
        ("points_content", 1, 100),
        ("points_behavior", 1, 100),
        ("points_mute", 1, 999),
        ("points_review", 2, 1000),
        ("notice_cooldown", 5, 300),
        ("review_reminder", 0, 14),
        ("join_level", 0, 200),
        ("join_attempts", 0, 100),
        ("newcomer", 0, 3600),
        ("fuse_limit", 1, 3),
        ("fuse_minutes", 1, 60),
        ("flood", 0, 100),
        ("model_limit", -1, 100000),
        ("model_cache_seconds", 0, 600),
        ("duplicate_limit", 0, 100),
        ("window", 1, 600),
        ("seconds", 1, 3600),
        ("repeat", 1, 10),
        ("milestone", 0, 100000),
    ):
        if not low <= row[k] <= high:
            raise ValueError(f"{k} 超出范围")
    if not partial and row["points_mute"] >= row["points_review"]:
        raise ValueError("人工复核积分必须高于禁言积分")
    if row["night"] and not re.fullmatch(
        r"(?:[01]\d|2[0-3]):[0-5]\d-(?:[01]\d|2[0-3]):[0-5]\d", row["night"]
    ):
        raise ValueError("宵禁时间格式应为 23:00-06:00")
    if not 0 <= row["votes"] <= 100 or row["period"] not in PERIODS:
        raise ValueError("票数或榜单范围有误")
    if row["report_at"] and not re.fullmatch(
        r"(?:[01]\d|2[0-3]):[0-5]\d", row["report_at"]
    ):
        raise ValueError("推送时间格式为 HH:MM")
    if row["join_mode"] not in ("off", "manual", "rules"):
        raise ValueError("审核模式无效")
    return row


def behavior(cfg, count, clock, streak):
    if cfg["flood"] and count >= cfg["flood"]:
        return "flood"
    if cfg["night"]:
        start, end = cfg["night"].split("-")
        if start <= clock < end or (start > end and (clock >= start or clock < end)):
            return "night"
    if cfg["duplicate_limit"] and streak >= cfg["duplicate_limit"]:
        return "repeated"


BUILTIN_WORDS = ("免费领取红包", "兼职刷单返利", "加群领福利", "代开发票")


def check(cfg, actor, text, count, clock, streak=0):
    """同一消息只处理一次。固定列表仍按顺序，内容拒绝不会被仅记录覆盖。"""
    if str(actor) in cfg["exempt"]:
        return "exempt"
    if cfg["builtin"] and match_word(BUILTIN_WORDS, text):
        return "builtin"
    if match_word(cfg["words"], text):
        return "word"
    event = behavior(cfg, count, clock, streak)
    hit = first(cfg, "message", text)
    if hit:
        i, row = hit
        action = row["action"]
        if (
            not event
            or action == "deny"
            or (action == "human" and cfg["behavior_action"] != "enforce")
        ):
            return f"rule:{i}:{action}"
    return event or "clear"


class SettingsChanged(ValueError):
    """保存时该群或共享配置已有更新，供面板保留草稿并重新比对。"""


def effective_config(shared, values):
    """通知只从当前群的配置中读取。面板快照和运行时采用相同的合并规则。"""
    defaults = {
        key: value for key, value in shared.items() if key not in NOTICE_DEFAULTS
    }
    return validate(defaults | values)


class Enforcement(NamedTuple):
    result: str
    recall: str | None = None
    explanation: str = ""


class Community:
    def __init__(self, path):
        self.path = path
        self.streaks = {}
        self.speakers = OrderedDict()
        self.notices = Notices(self)
        self.admins = group_admins.Admins(self)
        self._serial = asyncio.Lock()
        with self.db() as db:
            discipline.backup_legacy(db, path)
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
            CREATE TABLE IF NOT EXISTS breakers(scope TEXT PRIMARY KEY,until INTEGER);
            CREATE TABLE IF NOT EXISTS settings(scope TEXT,rev INTEGER,data TEXT,
              PRIMARY KEY(scope,rev));
            CREATE TABLE IF NOT EXISTS rule_library(
              id TEXT PRIMARY KEY,name TEXT UNIQUE COLLATE NOCASE,body TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS template_links(
              scope TEXT,family TEXT,part TEXT,title TEXT,baseline TEXT,known TEXT,
              PRIMARY KEY(scope,family,part));
            CREATE TABLE IF NOT EXISTS attempts(scope TEXT,uid INTEGER,t INTEGER);
            CREATE INDEX IF NOT EXISTS attempts_time ON attempts(scope,uid,t);
            CREATE TABLE IF NOT EXISTS departed(scope TEXT,uid INTEGER,PRIMARY KEY(scope,uid));
            CREATE TABLE IF NOT EXISTS daily(scope TEXT,day TEXT,uid INTEGER,n INTEGER,
              PRIMARY KEY(scope,day,uid));
            CREATE TABLE IF NOT EXISTS speech_hours(scope TEXT,day TEXT,hour INTEGER,n INTEGER,
              PRIMARY KEY(scope,day,hour));
            CREATE TABLE IF NOT EXISTS recent(scope TEXT,mid TEXT,uid INTEGER,t INTEGER,
              PRIMARY KEY(scope,mid));
            CREATE INDEX IF NOT EXISTS recent_time ON recent(t);
            CREATE INDEX IF NOT EXISTS recent_user ON recent(scope,uid,t);
            CREATE TABLE IF NOT EXISTS violations(scope TEXT,uid INTEGER,t INTEGER,reason TEXT,result TEXT);
            CREATE INDEX IF NOT EXISTS violations_t ON violations(scope,t);
            """)

            discipline.migrate(db)
            insights.migrate(db)
            review_texts.migrate(db)
            review_queue.migrate(db)
            self.admins.migrate(db)
            # 仅首次升级时补齐旧版入群模板。之后手动移除性别，重启也会保留。
            db.execute("BEGIN IMMEDIATE")
            if db.execute("PRAGMA user_version").fetchone()[0] == 0:
                review_texts.upgrade_join_profile(db)
                db.execute("PRAGMA user_version=1")

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.path, timeout=1)) as db, db:
            yield db

    def join_facts(self, scope, uid, *, record=False):
        """预览只读。申请编号用于使同一成员的旧申请失效。"""
        with self.db() as db:
            now = int(time.time())
            if record:
                db.execute("DELETE FROM attempts WHERE t<=?", (now - 86400,))
                db.execute("INSERT INTO attempts VALUES(?,?,?)", (scope, uid, now))
            return db.execute(
                """SELECT count(*),max(rowid),
                EXISTS (SELECT 1 FROM departed WHERE scope=? AND uid=?)
                FROM attempts WHERE scope=? AND uid=? AND t>?""",
                (scope, uid, scope, uid, now - 86400),
            ).fetchone()

    async def changed_membership(self, api, manager, config, bot, uid, field, stamp):
        if field not in ("welcome", "farewell"):
            return
        scope = f"{bot}:{api.group}"
        state = resolve(config, bot, api.group, field)
        if (
            not state.enabled
            or state.simulate
            or not group_allowed(config, scope, "auto_groups")
        ):
            return
        cfg = self.config(scope)
        if not self.notices.claim(
            (scope, uid, field, str(stamp or "")), 3600 if stamp else 5
        ):
            return
        keys = [field]
        member = None
        if field == "farewell" and cfg["leave_review"]:
            with self.db() as db:
                db.execute("INSERT OR IGNORE INTO departed VALUES(?,?)", (scope, uid))
        if field == "welcome":
            with self.db() as db:
                db.execute("DELETE FROM departed WHERE scope=? AND uid=?", (scope, uid))
            state = resolve(config, bot, api.group, "mute")
            if stamp and not state.simulate and 0 < cfg["newcomer"] <= state.limit:
                try:
                    member, rank = await api.member(uid)
                    can_mute = rank == 1 and await api.rank(bot) >= 2
                except Exception:
                    can_mute = False
            else:
                can_mute = False
            if (
                can_mute
                and state == resolve(config, bot, api.group, "mute")
                and self.unchanged(scope, cfg)
                and group_allowed(config, scope, "auto_groups")
            ):
                result = await manager.invoke_status(
                    api,
                    bot,
                    bot,
                    uid,
                    f"new:{uid}:{stamp}",
                    "set_group_ban",
                    dict(group_id=api.group, user_id=uid, duration=cfg["newcomer"]),
                    False,
                )
                if result == "success":
                    keys.append("newcomer_notice")
        await self.notices.send(
            api, config, bot, uid, cfg, keys, member=member, seconds=cfg["newcomer"]
        )

    def current(self, scope, db=None):
        if db is None:
            with self.db() as conn:
                return self.current(scope, conn)
        row = db.execute(
            "SELECT rev,data FROM settings WHERE scope=? ORDER BY rev DESC LIMIT 1",
            (scope,),
        ).fetchone()
        return (row[0], json.loads(row[1])) if row else (0, {})

    def migrate_notices(self, managed_scopes):
        """将旧版共享文案一次性复制给已有群，保留旧版本和各群的显式覆盖。"""
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT rev,data FROM settings WHERE scope='*' ORDER BY rev DESC LIMIT 1"
            ).fetchone()
            if not row:
                return
            defaults = json.loads(row[1])
            inherited = {
                key: defaults.pop(key) for key in NOTICE_DEFAULTS if key in defaults
            }
            if not inherited:
                return
            rows = {
                scope: (rev, json.loads(raw))
                for scope, rev, raw in db.execute(
                    """SELECT scope,rev,data FROM settings AS s WHERE scope!='*'
                    AND rev=(SELECT max(rev) FROM settings WHERE scope=s.scope)"""
                )
            }
            for scope in set(managed_scopes) | rows.keys():
                rev, values = rows.get(scope, (0, {}))
                merged = inherited | values
                if merged != values:
                    db.execute(
                        "INSERT INTO settings VALUES(?,?,?)",
                        (scope, rev + 1, json.dumps(merged)),
                    )
            db.execute(
                "INSERT INTO settings VALUES('*',?,?)",
                (row[0] + 1, json.dumps(defaults)),
            )

    def config(self, scope):
        with self.db() as db:
            rows = dict(
                db.execute(
                    """SELECT scope,data FROM settings AS s
                WHERE scope IN ('*',?) AND rev=(SELECT max(rev) FROM settings WHERE scope=s.scope)""",
                    (scope,),
                )
            )
        return effective_config(
            json.loads(rows.get("*", "{}")),
            json.loads(rows.get(scope, "{}")) if scope != "*" else {},
        )

    def unchanged(self, scope, previous):
        return same_rules(self.config(scope), previous)

    def save(self, scope, rev, data, *, sources=None, shared_rev=None):
        validate(data, partial=scope != "*")
        if scope == "*" and data.keys() & NOTICE_DEFAULTS.keys():
            raise ValueError("请先选择具体群，再设置群内通知")
        if scope == "*" and any(k.startswith("review_") and v for k, v in data.items()):
            raise ValueError("请为每个群单独配置审核通知")
        if scope == "*" and data.keys() & {"model_limit", "model_cache_seconds"}:
            raise ValueError("请为每个群单独设置模型额度和缓存")
        if scope == "*" and data.get("debug_mode"):
            raise ValueError("请为每个群单独设置调试模式")
        if scope != "*" and scope.split(":")[0] in data.get("review_users", []):
            raise ValueError("不能将机器人自身设为审核 QQ")
        if scope != "*" and not re.fullmatch(r"[1-9]\d*:[1-9]\d*", scope):
            raise ValueError("群范围无效")
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if self.current(scope, db)[0] != rev:
                raise SettingsChanged("配置已变化，请刷新")
            if shared_rev is not None and self.current("*", db)[0] != shared_rev:
                raise SettingsChanged("全局设置已变化，请刷新后重试")
            if scope != "*":
                validate(self.current("*", db)[1] | data)
            else:
                for key, raw in db.execute(
                    """SELECT scope,data FROM settings s WHERE scope!='*'
                    AND rev=(SELECT max(rev) FROM settings WHERE scope=s.scope)"""
                ):
                    try:
                        validate(data | json.loads(raw))
                    except ValueError as error:
                        raise ValueError(f"与群 {key} 的设置冲突，{error}") from error
            db.execute(
                "INSERT INTO settings VALUES(?,?,?)", (scope, rev + 1, json.dumps(data))
            )
            if sources:
                from .rule_templates import Library
                from .template_links import attach

                attach(db, scope, Library(self).catalog(db), sources)

    def report(self, scope, uid, period, personal=False, now=None):
        if period not in PERIODS:
            return "请选择日、周、月、年或总榜"
        span = parse_period(period, now)
        with self.db() as db:
            rows = db.execute(
                """SELECT uid,sum(n) AS total FROM daily WHERE scope=? AND day BETWEEN ? AND ?
                  AND n>0 GROUP BY uid ORDER BY total DESC,uid""",
                (scope, span.start.isoformat(), span.end.isoformat()),
            ).fetchall()
        if personal:
            return next(
                (
                    f"{period}榜第{i}名，发言{n}次"
                    for i, (u, n) in enumerate(rows, 1)
                    if u == uid
                ),
                "本期暂无发言记录",
            )
        return f"发言{period}榜\n" + (
            "\n".join(f"{i}. {u} · {n}次" for i, (u, n) in enumerate(rows[:10], 1))
            or "暂无记录"
        )

    def observe(self, scope, uid, mid, text, cfg, now):
        now = local_time(now)
        ts = int(now.timestamp())
        with self.db() as db:
            db.execute("DELETE FROM recent WHERE t<?", (ts - 86400,))
            if not db.execute(
                "INSERT OR IGNORE INTO recent VALUES(?,?,?,?)",
                (scope, str(mid), uid, ts),
            ).rowcount:
                return "duplicate", 0
            n = 0
            if cfg["stats"]:
                n = db.execute(
                    """INSERT INTO daily VALUES(?,?,?,1) ON CONFLICT(scope,day,uid)
                    DO UPDATE SET n=n+1 RETURNING n""",
                    (scope, str(now.date()), uid),
                ).fetchone()[0]
                db.execute(
                    """INSERT INTO speech_hours VALUES(?,?,?,1) ON CONFLICT(scope,day,hour)
                    DO UPDATE SET n=n+1""",
                    (scope, str(now.date()), now.hour),
                )
            count = (
                db.execute(
                    "SELECT count(*) FROM recent WHERE scope=? AND uid=? AND t>?",
                    (scope, uid, ts - cfg["window"]),
                ).fetchone()[0]
                if cfg["flood"]
                else 0
            )
            repeat = 0
            if cfg["duplicate_limit"] and (content := normalize(text).strip()):
                # 只保留当前进程内的文本指纹，不保存正文。
                fingerprint = hash(content)
                last, stamp, repeat = self.streaks.get((scope, uid), (None, 0, 0))
                repeat = (
                    repeat + 1
                    if fingerprint == last and ts - stamp <= cfg["window"]
                    else 1
                )
                if len(self.streaks) >= 10000:
                    self.streaks.pop(next(iter(self.streaks)))
                self.streaks[scope, uid] = (fingerprint, ts, repeat)
            return check(cfg, uid, text, count, now.strftime("%H:%M"), repeat), n

    async def process(self, call, config, bot, gid, uid, mid, text, *, speaker=""):
        scope = f"{bot}:{gid}"
        state = resolve(config, bot, gid, "mute")
        if not state.enabled or not mid or uid == bot:
            return
        cfg = await asyncio.to_thread(self.config, scope)
        from .semantics import LABELS, candidate

        eligible = candidate(config, scope, text, cfg["llm_all"])
        if (
            not eligible
            and not any(
                cfg[k]
                for k in (
                    "stats",
                    "words",
                    "night",
                    "flood",
                    "builtin",
                    "duplicate_limit",
                )
            )
            and not any(
                row["enabled"] and row["scene"] == "message"
                for row in cfg["fixed_rules"]
            )
        ):
            return
        now = datetime.now(TZ)
        async with self._serial:
            reason, n = await asyncio.to_thread(
                self.observe, scope, uid, mid, text, cfg, now
            )
            if n and speaker:
                key = (scope, str(uid))
                self.speakers[key] = (time.monotonic(), speaker)
                self.speakers.move_to_end(key)
                if len(self.speakers) > 4096:
                    self.speakers.popitem(last=False)
        if resolve(config, bot, gid, "mute") != state:
            return
        if reason not in ("duplicate", "clear") and not state.simulate:
            label, action = insights.message_label(cfg, reason)
            insights.record(
                self, config, scope, "message", label, action, cfg=cfg, text=text
            )
        human_label = None
        if reason.startswith("rule:"):
            _, number, action = reason.split(":")
            if action == "allow":
                reason = "clear"
                eligible = False
            elif action == "human":
                index = int(number)
                human_label = review_label(index, cfg["fixed_rules"][index - 1])
        elif reason in BEHAVIOR:
            if cfg["behavior_action"] == "observe":
                with self.db() as db:
                    db.execute(
                        "INSERT INTO violations(scope,uid,t,reason,result) VALUES(?,?,?,?,?)",
                        (scope, uid, int(time.time()), reason, "observed"),
                    )
                return
            if cfg["behavior_action"] == "human":
                human_label = BEHAVIOR[reason]
        if human_label:
            choice = fallback(cfg, "message")
            if choice == "human":
                if (
                    not state.simulate
                    and hasattr(self, "router")
                    and group_allowed(config, scope, "auto_groups")
                    and self.unchanged(scope, cfg)
                ):
                    await self.router.flag(
                        call,
                        bot,
                        gid,
                        uid,
                        mid,
                        text,
                        human_label,
                        cfg,
                        state,
                        behavior=True,
                        source=reason,
                        speaker=speaker,
                    )
                return
            if choice != "deny":
                return
            if reason not in BEHAVIOR:
                reason = "default"
        if reason == "clear" and eligible and hasattr(self, "semantic"):
            verdict = (
                await self.semantic.ask(scope, uid, "message", text, cfg["llm_rules"])
                if cfg["message_model"]
                else "disabled"
            )
            if verdict == "stale":
                return
            layer = "llm"
            if verdict not in ("allow", "deny"):
                default = resolve_fallback(cfg, "message", verdict)
                if default != "human":
                    verdict = default
                    layer = "default"
                    if hasattr(self, "router"):
                        self.router.p.manager.record(
                            bot,
                            gid,
                            0,
                            uid,
                            "message",
                            0,
                            layer,
                            "unmatched",
                            default,
                            "selected",
                            None,
                        )
            if verdict == "deny":

                def guard():
                    return (
                        candidate(config, scope, text, cfg["llm_all"])
                        and self.unchanged(scope, cfg)
                        and resolve(config, bot, gid, "mute") == state
                    )

                if guard():
                    await self.enforce(
                        call,
                        config,
                        bot,
                        gid,
                        uid,
                        mid,
                        cfg,
                        state,
                        layer,
                        guard,
                        text=text,
                        require_semantic=True,
                        speaker=speaker,
                    )
                return
            if verdict == "ignore":
                return
            if verdict != "allow":
                if (
                    not state.simulate
                    and hasattr(self, "router")
                    and group_allowed(config, scope, "auto_groups")
                    and candidate(config, scope, text, cfg["llm_all"])
                    and resolve(config, bot, gid, "mute") == state
                    and self.unchanged(scope, cfg)
                ):
                    await self.router.flag(
                        call,
                        bot,
                        gid,
                        uid,
                        mid,
                        text,
                        LABELS[verdict],
                        cfg,
                        state,
                        speaker=speaker,
                    )
                return
        if reason in ("clear", "exempt", "duplicate"):
            if (
                group_allowed(config, scope, "auto_groups")
                and n
                and cfg["milestone"]
                and n % cfg["milestone"] == 0
                and not state.simulate
            ):
                return f"{uid} 今日发言已达 {n} 次"
            return
        await self.enforce(
            call,
            config,
            bot,
            gid,
            uid,
            mid,
            cfg,
            state,
            reason,
            text=text,
            speaker=speaker,
        )

    async def enforce(
        self,
        call,
        config,
        bot,
        gid,
        uid,
        mid,
        cfg,
        state,
        reason,
        guard=lambda: True,
        *,
        text="",
        approved=False,
        require_semantic=False,
        speaker="",
    ):
        scope = f"{bot}:{gid}"
        api = OneBot(call, gid, self, bot)
        result = "observed"
        member = None
        recalled = False
        recall_status = None
        explanation = ""
        auto = group_allowed(config, scope, "auto_groups")
        punish = cfg["punish"] and cfg["seconds"] <= state.limit

        def recall_enabled():
            return cfg["recall"] and group_allowed(config, scope, "message_groups")

        reviewed_recall = approved and recall_enabled()
        if approved:
            recall_status = (
                "disabled"
                if not cfg["recall"]
                else ("unauthorized" if not reviewed_recall else "skipped")
            )
        warn = not cfg["punish"] and (
            cfg["points_enabled"] or active(cfg, "warning_notice")
        )
        warning_claimed = False
        if (
            auto
            and not state.simulate
            and warn
            and not cfg["points_enabled"]
            and not approved
        ):
            # 纯提醒模式下先做冷却判断，避免重复查询 QQ 群身份。
            warning_claimed = self.notices.claim(
                (scope, uid, "warning"), cfg["notice_cooldown"]
            )
            warn = warning_claimed
            if not warn:
                result = "warning_cooldown"
        if state.simulate and (punish or warn or reviewed_recall):
            result = "simulated"
        elif auto and (punish or warn or reviewed_recall):
            checking = "发言人"
            try:
                member, rank = await api.member(uid)
                if rank != 1:
                    result = "protected"
                    explanation = review_queue.Refusal(
                        "发言人是群主或管理员",
                        "发言人是群主或管理员，已保护该成员，未撤回或禁言。",
                    )
                else:
                    checking = "机器人"
                    if (punish or reviewed_recall) and await api.rank(bot) < 2:
                        result = "protected"
                        explanation = review_queue.Refusal(
                            "机器人是普通成员",
                            "机器人在来源群是普通成员，无法撤回或禁言。请先为机器人授予管理员权限。",
                        )
                    elif punish:
                        result = "pending"
                    elif warn:
                        result = "warning"
            except Exception:
                explanation = review_queue.Refusal(
                    checking + "身份查询失败",
                    f"暂时无法核实{checking}在来源群的身份，未撤回或禁言。",
                    "lookup_failed",
                )
                if approved:
                    # 仅在查询身份阶段失败时才允许重试，此时尚未计分，也未发出写请求。
                    return Enforcement("lookup_failed", None, explanation)
                result = "protected"

        def current():
            return (
                guard()
                and resolve(config, bot, gid, "mute") == state
                and (
                    not message_change(self.config(scope), cfg)
                    if approved
                    else self.unchanged(scope, cfg)
                )
                and (group_allowed(config, scope, "auto_groups")) == auto
            )

        async with self._serial:
            if not current():
                # 此时没有落处罚记录，也尚未对 QQ 写入。其他审核人可继续处理。
                if approved:
                    return Enforcement("precheck_blocked")
                return Enforcement("blocked", recall_status)
            plan = await asyncio.to_thread(
                self.reserve, scope, uid, cfg, state, reason, result, approved
            )
        row, result, duration, count = plan.row, plan.result, plan.seconds, plan.count
        if result == "review" and hasattr(self, "router") and current():
            await self.router.flag(
                call,
                bot,
                gid,
                uid,
                mid,
                text,
                f"本次计入后将达 {plan.score} 分，需人工确认",
                cfg,
                state,
                behavior=not require_semantic,
                source=reason,
                speaker=speaker,
            )
            return Enforcement(result, recall_status, explanation)
        if (
            result == "tripped"
            and hasattr(self, "router")
            and self.unchanged(scope, cfg)
        ):
            await self.router.alert(call, bot, gid, cfg["fuse_minutes"])
        # 人工确认违规后才允许单独撤回。自动路径仍仅在执行处罚时撤回。
        manual_delete = (
            reviewed_recall
            and auto
            and not state.simulate
            and result in ("observed", "counting", "warning", "warning_cooldown")
        )
        if manual_delete:
            with self.db() as db:
                paused = db.execute(
                    "SELECT 1 FROM breakers WHERE scope=? AND until>?",
                    (scope, int(time.time())),
                ).fetchone()
            if paused:
                manual_delete = False
                recall_status = "paused"
        if (result == "pending" or manual_delete) and not current():
            with self.db() as db:
                db.execute(
                    "UPDATE violations SET result='blocked',points=0,ticket=NULL WHERE rowid=?",
                    (row,),
                )
            return Enforcement("blocked", recall_status)
        if (
            (result == "pending" or manual_delete)
            and recall_enabled()
            and (not approved or reviewed_recall)
        ):
            try:
                if not re.fullmatch(r"-?[1-9][0-9]{0,19}", str(mid)):
                    raise ValueError("消息编号无效")
                await api.call_private("delete_msg", message_id=int(mid))
                recalled = True
            except Exception:
                recalled = False
            recall_status = "success" if recalled else "unknown"
            with self.db() as db:
                db.execute(
                    "INSERT INTO violations(scope,uid,t,reason,result) VALUES(?,?,?,?,?)",
                    (scope, uid, int(time.time()), "recall", "recall_" + recall_status),
                )
        elif reviewed_recall and not recall_enabled():
            recall_status = "unauthorized"
        if result == "pending":
            if current():
                try:
                    await api.change("mute", uid, duration, "")
                    result = "success"
                except Exception:
                    result = "unknown"
            else:
                result = "blocked"
            with self.db() as db:
                db.execute(
                    "UPDATE violations SET result=? WHERE rowid=?", (result, row)
                )

        if (result == "success" or recalled) and guard():
            await self.notices.send(
                api,
                config,
                bot,
                uid,
                cfg,
                ["penalty_notice"],
                member=member,
                reason=reason,
                count=count,
                points=plan.score,
                seconds=duration if result == "success" else 0,
                recalled=recalled,
            )
        elif (
            result in ("counting", "warning")
            and active(cfg, "warning_notice")
            and not state.simulate
            and group_allowed(config, scope, "auto_groups")
            and guard()
            and (
                warning_claimed
                or self.notices.claim((scope, uid, "warning"), cfg["notice_cooldown"])
            )
        ):
            if member is None:
                try:
                    member, rank = await api.member(uid)
                except Exception:
                    return Enforcement(result, recall_status, explanation)
                if rank != 1:
                    return Enforcement(result, recall_status, explanation)
            if guard():
                await self.notices.send(
                    api,
                    config,
                    bot,
                    uid,
                    cfg,
                    ["warning_notice"],
                    member=member,
                    reason=reason,
                    count=count,
                    points=plan.score,
                )
        return Enforcement(result, recall_status, explanation)

    def reserve(self, scope, uid, cfg, state, reason, result, approved=False):
        with self.db() as db:
            return discipline.reserve(
                db, scope, uid, cfg, state, reason, result, approved
            )

    def snapshot(self, scopes, *, include_history=True):
        output = {}
        with self.db() as db:
            # 同一事务读取版本、覆盖值和实际配置，防止切换统计时出现新旧值混合。
            db.execute("BEGIN")
            shared_rev, shared = self.current("*", db)
            today = local_time().date().isoformat()
            for scope in ["*", *scopes]:
                rev, values = (
                    (shared_rev, shared) if scope == "*" else self.current(scope, db)
                )
                item = dict(
                    rev=rev,
                    values=values,
                    effective=effective_config(shared, {} if scope == "*" else values),
                )
                if include_history:
                    item["history"] = [
                        (r, json.loads(s))
                        for r, s in db.execute(
                            "SELECT rev,data FROM settings WHERE scope=? ORDER BY rev DESC LIMIT 8",
                            (scope,),
                        )
                    ]
                if scope != "*":
                    if item["effective"]["stats"]:
                        item["today_speech"] = db.execute(
                            "SELECT coalesce(sum(n),0) FROM daily WHERE scope=? AND day=? AND n>0",
                            (scope, today),
                        ).fetchone()[0]
                    active = db.execute(
                        "SELECT until FROM breakers WHERE scope=? AND until>?",
                        (scope, int(time.time())),
                    ).fetchone()
                    item["paused_until"] = active[0] if active else 0
                    item["violations"] = db.execute(
                        """SELECT t,uid,reason,result,ticket,points,corrected_at FROM violations
                        WHERE scope=? ORDER BY rowid DESC LIMIT 30""",
                        (scope,),
                    ).fetchall()
                output[scope] = item
        return output
