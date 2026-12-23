from .policy import resolve
import re
import time
import sqlite3
from contextlib import closing

HELP = "群助手 状态｜群助手 禁言 QQ号 10分钟｜群助手 解禁 QQ号"
ACTIONS = {"禁言": "mute", "禁言成员": "mute", "解禁": "release", "解除禁言": "release"}
RANK = {"owner": 3, "admin": 2, "member": 1}


def duration(value):
    if value == "半小时":
        return 1800
    match = re.fullmatch(r"([1-9][0-9]{0,6})(秒|分钟?|小时|天)?", value)
    if not match:
        raise ValueError
    return int(match[1]) * {None: 1, "秒": 1, "分": 60, "分钟": 60,
                           "小时": 3600, "天": 86400}[match[2]]


class Manager:
    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path)) as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > 1:
                raise RuntimeError("Unsupported database version")
            if not version and db.execute("SELECT 1 FROM sqlite_master WHERE name='audit'").fetchone():
                with closing(sqlite3.connect(str(path) + f".before-v1-{time.time_ns()}")) as backup:
                    db.backup(backup)
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS audit(
                id INTEGER PRIMARY KEY, created TEXT DEFAULT CURRENT_TIMESTAMP,
                bot INTEGER, gid INTEGER, actor INTEGER, target INTEGER,
                operation TEXT, seconds INTEGER, hit_layer TEXT, rule_id TEXT,
                action TEXT, result TEXT)""")
            if not version:
                db.execute("ALTER TABLE audit ADD COLUMN request_id TEXT")
                db.execute("CREATE UNIQUE INDEX once_only ON audit(request_id) WHERE result='pending'")
                db.execute("PRAGMA user_version=1")
            db.commit()

    def record(self, *values):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""INSERT INTO audit(bot,gid,actor,target,operation,seconds,
                       hit_layer,rule_id,action,result,request_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)""", values)

    async def handle(self, call, config, bot, gid, actor, superuser, args, message_id=None):
        request_id = f"aiocqhttp:{bot}:{gid}:{message_id}" if message_id and str(message_id) != "0" else None

        def policy(action):
            try:
                return resolve(config, bot, gid, action)
            except (ValueError, TypeError):
                return None

        if not args or args == ["帮助"]:
            return HELP
        if args == ["状态"]:
            lines = []
            for label, action in (("禁言", "mute"), ("解禁", "release")):
                state = policy(action)
                if not state:
                    return "配置无效，已停止操作"
                mode = "模拟" if state.simulate else "执行"
                if not state.enabled:
                    mode = {"disabled": "未开放", "conflict": "账号冲突", "emergency": "急停"}[state.reason]
                lines.append(label + " " + mode)
                if action == "mute" and state.enabled:
                    lines.append(f"上限 {state.limit} 秒")
            return "，".join(lines)
        op = ACTIONS.get(args[0], "unknown")
        target = seconds = 0

        def finish(rule, action, result, reply):
            self.record(bot, gid, actor, target, op, seconds, "fixed", rule, action, result, request_id)
            return reply

        if op == "unknown":
            return finish("no_match", "ignore", "skipped", None)
        state = policy(op)
        if not state or not state.enabled:
            return finish(state.reason if state else "config", "reject", "blocked", "本群管理操作已关闭")
        try:
            if len(args) != (3 if op == "mute" else 2) or not re.fullmatch(
                r"[1-9][0-9]{4,11}", args[1]
            ):
                raise ValueError
            target = int(args[1])
            if op == "mute":
                seconds = duration(args[2])
                if not 1 <= seconds <= state.limit:
                    raise ValueError
        except ValueError:
            return finish("invalid", "reject", "blocked", "参数或时长超限，请检查群助手状态\n" + HELP)
        if target in (bot, actor):
            return finish("protected", "reject", "blocked", "不能操作机器人或自己")

        async def rank(uid):
            info = await call("get_group_member_info", group_id=gid, user_id=uid, no_cache=True)
            if int(info["user_id"]) != uid or int(info["group_id"]) != gid:
                raise ValueError
            return RANK[info["role"]]

        try:
            sender = await rank(actor)
            if superuser:
                sender = 4
            if sender < 2:
                return finish("member", "reject", "blocked", "需要群管理权限")
            allowed = await rank(target) < min(sender, await rank(bot))
        except Exception:
            return finish("lookup", "reject", "failed", "无法核实群权限，未执行")
        if not allowed:
            return finish("hierarchy", "reject", "blocked", "操作者或机器人权限不足")
        if policy(op) != state:
            return finish("changed", "reject", "blocked", "配置已变化，请重试")
        if state.simulate:
            return finish("authorized", "pass", "simulated", f"模拟通过，未执行 {args[0]} {target} {seconds}秒")
        if not request_id:
            return finish("missing_id", "reject", "blocked", "缺少消息编号，未执行")
        try:
            finish("authorized", "pass", "pending", None)
        except sqlite3.IntegrityError:
            return finish("duplicate", "ignore", "skipped", None)
        try:
            await call("set_group_ban", group_id=gid, user_id=target, duration=seconds)
        except Exception:
            return finish("authorized", "pass", "unconfirmed", "操作未确认，请检查群内状态")
        reply = f"已禁言 {target}，时长 {seconds} 秒" if seconds else f"已解禁 {target}"
        return finish("authorized", "pass", "success", reply)
