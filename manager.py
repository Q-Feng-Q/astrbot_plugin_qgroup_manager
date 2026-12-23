from .names import Choices, matches
from .approvals import Approvals, LABELS, DECISIONS
from .onebot import OneBot
from .rules import actor_rule, commands, classify
from .policy import resolve
import re
import time
import sqlite3
from contextlib import closing

HELP = ("先在群里 @我，再说指令。@群友 可换成 QQ 号、昵称或群名片，重名时回复“选 序号”。\n"
        "状态｜查成员 @群友｜改名片 @群友 新名片\n"
        "禁言 @群友 10分钟｜禁言 10分钟 @群友｜解禁 @群友\n"
        "全群禁言 维护｜解除全群禁言 恢复（理由也可选刷屏、活动）\n"
        "批准 编号｜拒绝 编号｜忽略 编号")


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
            if version > 2:
                raise RuntimeError("Unsupported database version")
            if version < 2 and db.execute("SELECT 1 FROM sqlite_master WHERE name='audit'").fetchone():
                with closing(sqlite3.connect(str(path) + f".before-v{version+1}-{time.time_ns()}")) as backup:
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
            if version < 2:
                Approvals.migrate(db)
                db.execute("PRAGMA user_version=2")
            db.commit()
        self.approvals = Approvals(path)
        self.choices = Choices()

    def record(self, *values):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""INSERT INTO audit(bot,gid,actor,target,operation,seconds,
                       hit_layer,rule_id,action,result,request_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)""", values)

    async def handle(self, call, config, bot, gid, actor, superuser, args, message_id=None, model=None):
        request_id = f"aiocqhttp:{bot}:{gid}:{message_id}" if message_id and str(message_id) != "0" else None

        api = OneBot(call, gid)

        def permitted_scope(field):
            entries = config.get(field, [])
            return isinstance(entries, list) and f"{bot}:{gid}" in entries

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
            for label, action, field in (("改名片", "card", "card_groups"),
                                         ("全群禁言", "lock", "whole_ban_groups"),
                                         ("解除全群禁言", "unlock", "whole_ban_groups")):
                state = policy(action)
                mode = "关闭"
                if state and state.enabled and permitted_scope(field):
                    mode = "模拟" if state.simulate else "执行"
                lines.append(label + " " + mode)
            return "，".join(lines)
        op = "unknown"
        layer = "fixed"
        target = seconds = 0

        def finish(rule, action, result, reply):
            self.record(bot, gid, actor, target, op, seconds, layer, rule, action, result, request_id)
            return reply

        denied = actor_rule(config, bot, gid, actor)
        if denied:
            return finish(denied, "reject", "blocked", "当前账号不可使用管理操作")
        scope = (bot, gid, actor)
        chosen = None
        if args == ["取消选择"]:
            self.choices.items.pop(scope, None)
            return finish("cancel_choice", "ignore", "cancelled", "已清除待选操作")
        if args[0] in ("选", "选择"):
            chosen = self.choices.get(scope)
            if not chosen:
                return finish("expired", "ignore", "skipped", "没有待选操作或已过期")
            if (len(args) != 2 or not re.fullmatch(r"[1-9][0-9]?", args[1])
                    or int(args[1]) > len(chosen.members)):
                return finish("bad_choice", "reject", "blocked", chosen.prompt())
            selected = list(chosen.members)[int(args[1])-1]
            self.choices.items.pop(scope)
            args = list(chosen.args)
            request_id = chosen.source
        try:
            op = commands(config).get(args[0])
        except ValueError:
            return finish("bad_alias", "reject", "blocked", "指令别名配置有误")
        if chosen and op != chosen.operation:
            return finish("changed", "reject", "blocked", "指令已变化，请重新发送")
        unresolved = op is None
        provider = config.get("fallback_provider")
        if unresolved:
            op = "unknown"
            if not (model and isinstance(provider, str) and provider.strip()
                    and len(args) in (2, 3) and re.fullmatch(r"[一-鿿A-Za-z]{1,24}", args[0])):
                return finish("no_match", "ignore", "skipped", None)
            # 参数只决定允许建议哪种格式，模型不能改变目标和时长。
            op = "mute" if len(args) == 3 else "release"
        decision = op if op in DECISIONS else None
        key = None
        requester = actor
        if decision:
            if len(args) != 2 or not re.fullmatch("[0-9a-f]{12}", args[1]):
                return finish("bad_id", "reject", "blocked", "需要完整审批编号")
            key = args[1]
            task = self.approvals.lookup(key, bot, gid)
            if not task:
                return finish("missing", "reject", "blocked", "审批不存在、已过期或已处理")
            requester, op = task
            layer = "human"
        state = policy(op)
        if not state or not state.enabled:
            return finish(state.reason if state else "config", "reject", "blocked", "本群管理操作已关闭")
        card = ""
        if op in LABELS:
            target = requester
            if not permitted_scope("whole_ban_groups") or not request_id:
                return finish("risk", "reject", "blocked", "全群操作未开放或消息编号缺失")
            if not decision and (len(args) != 2 or args[1] not in ("刷屏", "维护", "活动", "恢复")):
                return finish("reason", "reject", "blocked", "请选择理由：刷屏、维护、活动、恢复")
            if decision and actor == requester:
                return finish("self_review", "reject", "blocked", "不能审批自己的申请")
            try:
                role = await api.rank(actor)
                allowed = (role == 3 or superuser) if decision else role >= 2
                if not decision or decision == "approve":
                    allowed = allowed and await api.rank(bot) >= 2
                    if decision:
                        allowed = allowed and await api.rank(requester) >= 2
            except Exception:
                return finish("lookup", "reject", "failed", "无法核实身份，未执行")
            if (not allowed or policy(op) != state or not permitted_scope("whole_ban_groups")
                    or actor_rule(config, bot, gid, actor)
                    or actor_rule(config, bot, gid, requester)):
                return finish("risk_check", "reject", "blocked", "权限不足或配置已变化")
            if state.simulate:
                return finish("simulation", "pass", "simulated", f"模拟 {LABELS[op]}，未创建或处理审批")
            if not decision:
                task_id = self.approvals.create(bot, gid, actor, op, args[1], request_id)
                if not task_id:
                    return finish("duplicate", "ignore", "skipped", "重复申请或已有任务处理中")
                return finish("review", "undecided", "waiting",
                              f"{LABELS[op]}（{args[1]}）等待另一位群主或超管审批，15 分钟内有效。"
                              f"请发送 @机器人 批准 {task_id}，也可将批准换成拒绝或忽略")
            if not self.approvals.decide(key, bot, gid, actor, decision, request_id):
                return finish("duplicate", "ignore", "skipped", "任务已处理或已过期")
            if decision != "approve":
                return finish("review", decision, DECISIONS[decision], "已拒绝" if decision == "reject" else None)
        else:
            if op == "card" and not permitted_scope("card_groups"):
                return finish("card_disabled", "reject", "blocked", "本群未开放改名片")
            try:
                if len(args) != (3 if op in ("mute", "card") else 2):
                    raise ValueError
                name = args[1].strip()
                if not name or len(name) > 80:
                    raise ValueError
                if re.fullmatch(r"[1-9][0-9]{4,11}", name):
                    target = int(name)
                elif unresolved:
                    raise ValueError
                if op == "mute":
                    seconds = duration(args[2])
                    if not 1 <= seconds <= state.limit:
                        raise ValueError
                if op == "card":
                    card = args[2]
                    if not re.fullmatch(r"[一-鿿A-Za-z0-9_-]{1,20}", card):
                        raise ValueError
            except ValueError:
                return finish("invalid", "reject", "blocked", "参数或时长超限，请检查参数或发送 @机器人 状态\n" + HELP)
            if not target:
                if name.startswith("名字:") or name.startswith("名字："):
                    name = name[3:].strip()
                if not name:
                    return finish("empty_name", "reject", "blocked", "请提供昵称或群名片")
                try:
                    if await api.rank(actor) < 2 and not superuser:
                        return finish("member", "reject", "blocked", "需要群管理权限")
                    found = await matches(api, name)
                except Exception:
                    return finish("list_failed", "reject", "failed", "无法读取本群成员，请直接 @群友")
                if policy(op) != state or actor_rule(config, bot, gid, actor):
                    return finish("changed", "reject", "blocked", "配置已变化，请重试")
                if chosen:
                    if (found != chosen.members or chosen.simulate != state.simulate
                            or time.monotonic() >= chosen.expires):
                        return finish("changed", "reject", "blocked", "候选、模式已变化或已过期，请重新发送")
                    target = int(selected)
                elif not found:
                    return finish("missing_name", "ignore", "skipped", "未找到同名成员，请检查昵称或直接 @群友")
                elif len(found) > 1:
                    prompt = self.choices.begin(scope, args, op, found, request_id, state.simulate)
                    return finish("ambiguous", "undecided", "waiting", prompt)
                else:
                    target = int(next(iter(found)))
            if op != "member" and target in (bot, actor):
                return finish("protected", "reject", "blocked", "不能操作机器人或自己")
            try:
                allowed = await api.permitted(actor, bot, target, superuser, op == "member")
                if allowed and op == "member":
                    role = {1: "成员", 2: "管理员", 3: "群主"}[await api.rank(target)]
            except Exception:
                return finish("lookup", "reject", "failed", "无法核实群权限，未执行")
            if not allowed:
                return finish("hierarchy", "reject", "blocked", "操作者或机器人权限不足")
            if (policy(op) != state or actor_rule(config, bot, gid, actor)
                    or (op == "card" and not permitted_scope("card_groups"))):
                return finish("changed", "reject", "blocked", "配置已变化，请重试")
            if op == "member":
                return finish("query", "pass", "success", f"{target} 本群身份为{role}")
        if unresolved:
            finish("no_match", "undecided", "fallback", None)
            layer = "llm"
            label = await classify(model, provider.strip(), args[0])
            if label != op or policy(op) != state or actor_rule(config, bot, gid, actor):
                return finish("semantic_" + label, "ignore", "skipped", None)
            canonical = "禁言" if op == "mute" else "解禁"
            command = " ".join([canonical, *args[1:]])
            return finish("semantic_" + label, "pass", "suggested",
                          f"未执行。如确认，请发送 @机器人 {command}")
        if state.simulate:
            detail = f" {seconds}秒" if op == "mute" else ""
            return finish("authorized", "pass", "simulated", f"模拟通过，未执行 {args[0]} {target}{detail}")
        if not request_id:
            return finish("missing_id", "reject", "blocked", "缺少消息编号，未执行")
        try:
            finish("authorized", "pass", "pending", None)
        except sqlite3.IntegrityError:
            return finish("duplicate", "ignore", "skipped", None)
        try:
            await api.change(op, target, seconds, card)
        except Exception:
            if key:
                self.approvals.complete(key, "unconfirmed")
            return finish("authorized", "pass", "unconfirmed", "操作未确认，请检查群内状态")
        if key:
            self.approvals.complete(key, "success")
        reply = {"mute": f"已禁言 {target}，时长 {seconds} 秒", "release": f"已解禁 {target}",
                 "card": f"已修改 {target} 的群名片", "lock": "已开启全群禁言",
                 "unlock": "已解除全群禁言"}[op]
        return finish("authorized", "pass", "success", reply)
