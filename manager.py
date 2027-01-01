import json
import re
import sqlite3
import time
from contextlib import closing

from . import group_admins, resources, review_texts
from . import operations as ops
from .approvals import DECISIONS, LABELS, Approvals
from .kick_guard import LIMIT, WINDOW, KickGuard, Stopped
from .names import Choices, matches, optional_reason_matches
from .onebot import OneBot, Rejected
from .policy import config_list, group_allowed, resolve
from .rules import actor_rule, classify, commands

HELP = (
    "在群里 @我 或用「唤醒词，指令」。@群友 可换成 QQ 号、昵称或群名片，重名时回复“选 序号”。\n"
    "状态｜群规｜查成员 @群友｜改名片 @群友 新名片｜改自己名片 名片｜申请头衔 头衔\n"
    "禁言 @群友 10分钟｜禁言 10分钟 @群友｜解禁 @群友\n"
    "群主可用：添加机器人管理员 @群友｜移除机器人管理员 @群友｜机器人管理员列表\n"
    "踢人 @群友｜拉黑 @群友｜设管理员 @群友｜取消管理员 @群友\n"
    "全群禁言｜解除全群禁言（以上操作可附理由，获授权后直接执行）\n"
    "踢人状态｜恢复踢人（仅 QQ 群主）｜踢人、拉黑和清理共用 10 分钟 5 人限额\n"
    "群消息复核：违规 编号｜正常 编号｜忽略 编号\n其他审核：批准 编号｜拒绝 编号｜忽略 编号\n设置头衔 成员 头衔\n改群名｜发公告｜提醒全体｜群信息｜群文件｜群公告｜群精华\n点赞｜戳一戳｜自禁 时长｜发言榜｜我的统计\n发送群聊统计（默认总榜，可加今天、本周、本月、今年）｜开启群聊统计｜关闭群聊统计\n引用原消息：撤回、设精华、取消精华｜批量撤回 群友 条数\n投票禁言｜赞同｜反对｜申诉｜管理日报｜不活跃成员｜清理不活跃\n上传群文件｜删除群文件｜改群头像｜发图片公告"
)


def duration(value):
    if value == "半小时":
        return 1800
    match = re.fullmatch(r"([1-9][0-9]{0,6})(秒|分钟?|小时|天)?", value)
    if not match:
        raise ValueError
    return (
        int(match[1])
        * {None: 1, "秒": 1, "分": 60, "分钟": 60, "小时": 3600, "天": 86400}[match[2]]
    )


class Manager:
    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path)) as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > 3:
                raise RuntimeError("Unsupported database version")
            if (
                version < 3
                and db.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='audit'"
                ).fetchone()
            ):
                with closing(
                    sqlite3.connect(str(path) + f".before-v3-{time.time_ns()}")
                ) as backup:
                    db.backup(backup)
            db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS audit(
                id INTEGER PRIMARY KEY, created TEXT DEFAULT CURRENT_TIMESTAMP,
                bot INTEGER, gid INTEGER, actor INTEGER, target INTEGER,
                operation TEXT, seconds INTEGER, hit_layer TEXT, rule_id TEXT,
                action TEXT, result TEXT)""")
            if not version:
                db.execute("ALTER TABLE audit ADD COLUMN request_id TEXT")
                db.execute(
                    "CREATE UNIQUE INDEX once_only ON audit(request_id) WHERE result='pending'"
                )
            if version < 2:
                Approvals.migrate(db)
            if version < 3:
                KickGuard.migrate(db)
                db.execute("PRAGMA user_version=3")
            db.commit()
        self.approvals = Approvals(path)
        self.kicks = KickGuard(path)
        self.choices = Choices()

    def record(self, *values):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                """INSERT INTO audit(bot,gid,actor,target,operation,seconds,
                       hit_layer,rule_id,action,result,request_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                values,
            )

    async def invoke(self, api, bot, actor, target, mid, op, params, simulate):
        status = await self.invoke_status(
            api, bot, actor, target, mid, op, params, simulate
        )
        return {
            "missing_id": "消息编号缺失",
            "simulated": "模拟通过，未执行",
            "duplicate": "该请求已处理",
            "unconfirmed": "结果未知，请在 QQ 核实",
            "success": "已执行",
        }[status]

    async def invoke_status(self, api, bot, actor, target, mid, op, params, simulate):
        if not mid or str(mid) == "0":
            return "missing_id"
        rid = f"aiocqhttp:{bot}:{api.group}:{mid}"

        def log(result):
            self.record(
                bot,
                api.group,
                actor,
                target,
                op,
                0,
                "fixed",
                "explicit",
                "pass",
                result,
                rid,
            )

        if simulate:
            log("simulated")
            return "simulated"
        try:
            log("pending")
        except sqlite3.IntegrityError:
            return "duplicate"
        try:
            await api.call_private(op, **params)
        except Exception:
            log("unconfirmed")
            return "unconfirmed"
        log("success")
        return "success"

    async def handle(
        self,
        call,
        config,
        bot,
        gid,
        actor,
        superuser,
        args,
        message_id=None,
        model=None,
        review_guard=None,
        card_guard=None,
    ):
        request_id = (
            f"aiocqhttp:{bot}:{gid}:{message_id}"
            if message_id and str(message_id) != "0"
            else None
        )

        api = OneBot(
            call, gid, getattr(getattr(self, "router", None), "store", None), bot
        )

        def permitted_scope(field):
            return group_allowed(config, f"{bot}:{gid}", field)

        def policy(action):
            return resolve(config, bot, gid, action)

        def risk_enabled(action):
            return f"{bot}:{gid}:{action}" in config_list(config, "risk_permissions")

        def kick_status():
            count, left = self.kicks.status(bot, gid)
            labels = []
            for action, label in (
                ("kick", "踢人"),
                ("blacklist", "拉黑"),
                ("cleanup", "清理"),
            ):
                state = policy(action)
                mode = "未开放"
                if risk_enabled(action):
                    if not state.enabled:
                        mode = "急停" if state.reason == "emergency" else "不可用"
                    elif left:
                        mode = "暂停"
                    else:
                        mode = "模拟" if state.simulate else "执行"
                labels.append(label + " " + mode)
            if left:
                labels.append(
                    f"暂停中，约 {(left + 59) // 60} 分钟后恢复，群主可 @机器人 恢复踢人"
                )
            else:
                labels.append(f"近 {WINDOW // 60} 分钟已用 {count}/{LIMIT} 人")
            return "，".join(labels)

        if not args or args == ["帮助"]:
            return HELP
        if args == ["踢人状态"]:
            return kick_status()
        if args == ["状态"]:
            lines = []
            for label, action in (("禁言", "mute"), ("解禁", "release")):
                state = policy(action)
                if not state:
                    return "配置无效，已停止操作"
                mode = "模拟" if state.simulate else "执行"
                if not state.enabled:
                    mode = {
                        "disabled": "未开放",
                        "conflict": "账号冲突",
                        "emergency": "急停",
                        "invalid": "配置无效，已停止操作",
                    }[state.reason]
                lines.append(label + " " + mode)
                if action == "mute" and state.enabled:
                    lines.append(f"上限 {state.limit} 秒")
            for label, action, field in (
                ("改名片", "card", "card_groups"),
                ("全群禁言", "lock", "whole_ban_groups"),
                ("解除全群禁言", "unlock", "whole_ban_groups"),
            ):
                state = policy(action)
                mode = "关闭"
                if state and state.enabled and permitted_scope(field):
                    mode = "模拟" if state.simulate else "执行"
                lines.append(label + " " + mode)
            return "，".join(lines) + "\n" + kick_status()
        op = "unknown"
        layer = "fixed"
        target = seconds = 0

        def finish(rule, action, result, reply):
            self.record(
                bot,
                gid,
                actor,
                target,
                op,
                seconds,
                layer,
                rule,
                action,
                result,
                request_id,
            )
            return reply

        denied = actor_rule(config, bot, gid, actor)
        if denied:
            return finish(denied, "reject", "blocked", "当前账号不可使用管理操作")
        scope = (bot, gid, actor)
        chosen = None
        selected = None
        if args == ["取消选择"]:
            self.choices.items.pop(scope, None)
            return finish("cancel_choice", "ignore", "cancelled", "已清除待选操作")
        if args[0] in ("选", "选择"):
            chosen = self.choices.get(scope)
            if not chosen:
                return finish("expired", "ignore", "skipped", "没有待选操作或已过期")
            if (
                len(args) != 2
                or not re.fullmatch(r"[1-9][0-9]?", args[1])
                or int(args[1]) > len(chosen.members)
            ):
                return finish("bad_choice", "reject", "blocked", chosen.prompt())
            selected = list(chosen.members)[int(args[1]) - 1]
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
            if not (
                model
                and (
                    hasattr(self, "router")
                    or (isinstance(provider, str) and provider.strip())
                )
                and len(args) in (2, 3)
                and re.fullmatch(r"[一-鿿A-Za-z]{1,24}", args[0])
            ):
                return finish("no_match", "ignore", "skipped", None)
            # 参数只决定允许建议哪种格式，模型不能改变目标和时长。
            op = "mute" if len(args) == 3 else "release"
        decision = op if op in DECISIONS else None
        key = None
        requester = actor
        if decision:
            if hasattr(self, "router") and not review_guard:
                return None
            if len(args) != 2 or not re.fullmatch("[0-9a-f]{12}", args[1]):
                return finish("bad_id", "reject", "blocked", "需要完整审批编号")
            key = args[1]
            task = self.approvals.lookup(key, bot, gid)
            if not task:
                return finish(
                    "missing", "reject", "blocked", "审批不存在、已过期或已处理"
                )
            requester, op, payload = task
            if actor == requester:
                return finish(
                    "self_review",
                    "reject",
                    "blocked",
                    "不能审批自己的申请，请由有权限的其他管理员处理。",
                )
            layer = "human"

        def denied_action():
            blocked = config.get("action_deny", [])
            return (
                not api.grants_current()
                or not isinstance(blocked, list)
                or any(
                    f"{bot}:{gid}:{user}:{op}" in blocked for user in (actor, requester)
                )
            )

        def delegated():
            grants = config.get("delegates", [])
            return (
                isinstance(grants, list)
                and op in {*ops.READ, "member", "like", "poke"}
                and f"{bot}:{gid}:{actor}:{op}" in grants
                and not denied_action()
            )

        if denied_action():
            return finish("action_deny", "reject", "blocked", "没有该操作权限")
        state = policy(op)
        if not state or not state.enabled:
            return finish(
                state.reason if state else "config",
                "reject",
                "blocked",
                "本群管理操作已关闭",
            )

        def still_authorized():
            return (
                risk_enabled(op)
                and not denied_action()
                and config.get("commands_enabled", True) is True
                and policy(op) == state
                and not actor_rule(config, bot, gid, requester)
                and not actor_rule(config, bot, gid, actor)
            )

        if op == "kick_status":
            return kick_status()
        if op == "resume_kick":
            if len(args) != 1:
                return "请在本群发送「@机器人 恢复踢人」。"
            if not request_id:
                return finish(
                    "missing_id", "reject", "blocked", "缺少消息编号，未恢复。"
                )
            try:
                owner = await api.rank(actor) == 3
            except Exception:  # noqa: BLE001 - 任一协议异常都必须拒绝恢复
                return finish(
                    "lookup", "reject", "failed", "无法核实 QQ 群主身份，未恢复。"
                )
            if not owner or actor == bot:
                return finish(
                    "role", "reject", "blocked", "只有本群 QQ 群主可以提前恢复踢人。"
                )
            if (
                policy(op) != state
                or denied_action()
                or actor_rule(config, bot, gid, actor)
                or config.get("commands_enabled", True) is not True
            ):
                return finish(
                    "changed", "reject", "blocked", "权限或配置已变化，未恢复。"
                )
            if state.simulate:
                return finish(
                    "simulation", "pass", "simulated", "模拟运行，未解除暂停。"
                )
            try:
                finish("authorized", "pass", "pending", None)
            except sqlite3.IntegrityError:
                return finish("duplicate", "ignore", "skipped", None)
            if not self.kicks.resume(bot, gid):
                return finish(
                    "not_paused",
                    "ignore",
                    "skipped",
                    "本群当前没有暂停踢人，原有计数不变。",
                )
            return finish(
                "owner_resume",
                "pass",
                "success",
                "已解除本群踢人暂停，重新计算 10 分钟 5 人限额。各项授权保持不变，被拦截的操作不会重试。",
            )
        if op in group_admins.WORDS.values():
            if not getattr(api.store, "admins", None):
                return "机器人管理员服务尚未就绪"
            return await group_admins.command(
                self,
                api,
                config,
                bot,
                actor,
                args,
                op,
                request_id,
                state,
                chosen,
                selected,
            )
        card = ""

        if op in ops.READ:
            if len(args) != 1:
                return finish("syntax", "reject", "blocked", HELP)
            try:
                if (
                    await api.management_rank(actor) < 2
                    and not superuser
                    and not delegated()
                ):
                    return finish("role", "reject", "blocked", "需要群管理权限")
                data = await ops.summary(api, op)
            except Exception:
                return finish(
                    "protocol",
                    "reject",
                    "failed",
                    "无法查询，请检查协议支持和机器人权限",
                )
            if (
                policy(op) != state
                or denied_action()
                or actor_rule(config, bot, gid, actor)
            ):
                return finish("changed", "reject", "blocked", "权限已变化")
            return finish("query", "pass", "success", data)
        if op in ops.RISK or op in LABELS:
            if not request_id:
                return finish(
                    "missing_id",
                    "reject",
                    "blocked",
                    "未收到 QQ 消息编号，无法防止重复执行，请重新发送。",
                )
            opened = (
                risk_enabled(op)
                if op in ops.RISK
                else permitted_scope("whole_ban_groups")
            )
            if not opened:
                name = "踢人" if op == "kick" else (ops.RISK | LABELS)[op]
                return finish(
                    "risk",
                    "reject",
                    "blocked",
                    f"本群未开放「{name}」。请在本群「群管理 → 高危指令授权」中设置。",
                )
            if not decision and self.approvals.has_source(request_id):
                return finish(
                    "duplicate",
                    "ignore",
                    "skipped",
                    "这条指令已提交审批，请勿重复操作。",
                )
        if op in ops.OTHER and not permitted_scope("interaction_groups"):
            return finish("closed", "reject", "blocked", "互动功能未开启")
        if op in ("selfmute", "selfcard", "ask_title") and not decision:
            if len(args) != 2:
                return finish("syntax", "reject", "blocked", "请提供时长、名片或头衔")
            args = [args[0], str(actor), args[1]]
        resource = None
        if op in ops.RISK and (decision or op in ops.GROUP):
            if decision:
                target, card, resource = json.loads(payload)
            elif len(args) == 2:
                card = args[1]
        elif op in LABELS:
            target = requester
            if not decision:
                card = " ".join(args[1:]).strip()
                if len(card) > 40 or ops.safe(card, 40) != card:
                    return finish(
                        "reason",
                        "reject",
                        "blocked",
                        "理由可省略，填写时请使用 40 字以内的普通文字。",
                    )
            try:
                # AstrBot 管理员可以作为第二位审核人，发起人的群权限仍须核验。
                if decision and superuser is True:
                    allowed = True
                else:
                    role = await api.management_rank(actor)
                    allowed = role >= 2 if review_guard or not decision else role == 3
                if not decision or decision == "approve":
                    allowed = allowed and await api.rank(bot) >= 2
                    if decision:
                        allowed = allowed and await api.management_rank(requester) >= 2
            except Exception:
                return finish("lookup", "reject", "failed", "无法核实身份，未执行")
            if (
                not allowed
                or denied_action()
                or policy(op) != state
                or not permitted_scope("whole_ban_groups")
                or actor_rule(config, bot, gid, actor)
                or actor_rule(config, bot, gid, requester)
            ):
                return finish("risk_check", "reject", "blocked", "权限不足或配置已变化")
            if state.simulate:
                return finish(
                    "simulation",
                    "pass",
                    "simulated",
                    f"模拟 {LABELS[op]}，未执行",
                )
            if decision:  # 仅处理升级前已有的全群操作待办。
                if review_guard and not review_guard():
                    return finish("changed", "reject", "blocked", "审核配置已变化")
                if not self.approvals.decide(
                    key, bot, gid, actor, decision, request_id
                ):
                    return finish(
                        "duplicate", "ignore", "skipped", "任务已处理或已过期"
                    )
                if decision != "approve":
                    return finish(
                        "review",
                        decision,
                        DECISIONS[decision],
                        "已拒绝" if decision == "reject" else None,
                    )
        else:
            if op == "card" and not permitted_scope("card_groups"):
                return finish("card_disabled", "reject", "blocked", "本群未开放改名片")
            if op in ops.OPTIONAL_REASON:
                if len(args) < 2:
                    return finish(
                        "syntax",
                        "reject",
                        "blocked",
                        f"请发送「@机器人 {args[0]} @群友」，也可以在最后附上理由。",
                    )
                args = [*args[:2], " ".join(args[2:]).strip()]
            try:
                if len(args) != (
                    3
                    if op in ("mute", "card", "selfmute", "selfcard")
                    or op in ops.MEMBER
                    else 2
                ):
                    raise ValueError
                name = args[1].strip()
                if not name or len(name) > 80:
                    raise ValueError
                if re.fullmatch(r"[1-9][0-9]{4,11}", name):
                    target = int(name)
                elif unresolved:
                    raise ValueError
                if op in ops.MEMBER:
                    card = args[2]
                if op in ("mute", "selfmute"):
                    seconds = duration(args[2])
                    if not 1 <= seconds <= state.limit:
                        raise ValueError
                if op in ("card", "selfcard"):
                    card = args[2]
                    if not re.fullmatch(r"[一-鿿A-Za-z0-9_-]{1,20}", card):
                        raise ValueError
            except ValueError:
                return finish(
                    "invalid",
                    "reject",
                    "blocked",
                    "参数或时长超限，请检查参数或发送 @机器人 状态\n" + HELP,
                )
            if not target:
                if name.startswith(("名字:", "名字：")):
                    name = name[3:].strip()
                if not name:
                    return finish(
                        "empty_name", "reject", "blocked", "请提供昵称或群名片"
                    )
                try:
                    if (
                        await api.management_rank(actor) < 2
                        and not superuser
                        and not delegated()
                    ):
                        return finish("member", "reject", "blocked", "需要群管理权限")
                    if op in ops.OPTIONAL_REASON:
                        found, reasons = await optional_reason_matches(api, name, card)
                    else:
                        found = await matches(api, name)
                except Exception:
                    return finish(
                        "list_failed",
                        "reject",
                        "failed",
                        "无法读取本群成员，请直接 @群友",
                    )
                if (
                    policy(op) != state
                    or denied_action()
                    or actor_rule(config, bot, gid, actor)
                ):
                    return finish("changed", "reject", "blocked", "配置已变化，请重试")
                if chosen:
                    if (
                        found != chosen.members
                        or chosen.simulate != state.simulate
                        or time.monotonic() >= chosen.expires
                    ):
                        return finish(
                            "changed",
                            "reject",
                            "blocked",
                            "候选、模式已变化或已过期，请重新发送",
                        )
                    target = int(selected)
                elif not found:
                    return finish(
                        "missing_name",
                        "ignore",
                        "skipped",
                        "未找到同名成员，请检查昵称或直接 @群友",
                    )
                elif len(found) > 1:
                    prompt = self.choices.begin(
                        scope, args, op, found, request_id, state.simulate
                    )
                    return finish("ambiguous", "undecided", "waiting", prompt)
                else:
                    target = int(next(iter(found)))
                if op in ops.OPTIONAL_REASON:
                    card = reasons[str(target)]
            if op not in ("member", "selfmute", "ask_title", "selfcard") and target in (
                bot,
                actor,
            ):
                return finish("protected", "reject", "blocked", "不能操作机器人或自己")
            if op not in ops.MEMBER:
                try:
                    if op in ("selfmute", "selfcard"):
                        allowed = (
                            await api.rank(actor) == 1 and await api.rank(bot) >= 2
                        )
                    else:
                        allowed = await api.permitted(
                            actor,
                            bot,
                            target,
                            superuser or delegated(),
                            op == "member" or op in ops.OTHER,
                        )
                        if allowed and op in ops.OTHER:
                            await api.rank(target)
                    if allowed and op == "member":
                        member, rank = await api.member(target)
                        role = {1: "成员", 2: "管理员", 3: "群主"}[rank]
                        if (
                            rank == 1
                            and getattr(api.store, "admins", None)
                            and api.store.admins.grant(f"{bot}:{gid}", target, member)
                        ):
                            role += "，已授权为本群机器人管理员"
                except Exception:  # noqa: BLE001 - 协议实现不同，查不到身份时停止执行
                    return finish(
                        "lookup", "reject", "failed", "无法核实群权限，未执行"
                    )
                if not allowed:
                    return finish(
                        "hierarchy", "reject", "blocked", "操作者或机器人权限不足"
                    )
                if (
                    policy(op) != state
                    or denied_action()
                    or actor_rule(config, bot, gid, actor)
                    or (op == "card" and not permitted_scope("card_groups"))
                ):
                    return finish("changed", "reject", "blocked", "配置已变化，请重试")
                if op == "member":
                    return finish(
                        "query", "pass", "success", f"{target} 本群身份为{role}"
                    )
        if (
            not decision
            and not card_guard
            and op in ("card", "selfcard", "title", "ask_title")
            and hasattr(self, "router")
        ):
            scene = "card" if op in ("card", "selfcard") else "title"
            scope_id = f"{bot}:{gid}"
            cfg = self.router.store.config(scope_id)
            if scene == "card" and cfg["card_enabled"]:
                verdict, layer = await self.router.p.semantic.content(
                    scope_id, actor, scene, card, cfg
                )
                if (
                    not self.router.store.unchanged(scope_id, cfg)
                    or policy(op) != state
                    or denied_action()
                ):
                    return finish("changed", "ignore", "blocked", None)
                if verdict == "human":
                    if not state.simulate and message_id:
                        await self.router.card(
                            call, bot, gid, actor, target, op, card, cfg, message_id
                        )
                    return finish(
                        "review",
                        "undecided",
                        "simulated" if state.simulate else "waiting",
                        None,
                    )
                if verdict != "allow":
                    return finish(
                        "content",
                        verdict,
                        "blocked",
                        "名片不符合群规" if verdict == "deny" else None,
                    )
                # 模型等待期间成员权限可能改变，再次走原始权限检查。
                retry = (
                    ["改自己名片", card]
                    if op == "selfcard"
                    else ["改名片", str(target), card]
                )
                return await self.handle(
                    call,
                    config,
                    bot,
                    gid,
                    actor,
                    superuser,
                    retry,
                    message_id,
                    card_guard=lambda: (
                        self.router.store.unchanged(scope_id, cfg)
                        and policy(op) == state
                    ),
                )
        if card_guard and not card_guard():
            return finish("changed", "ignore", "blocked", "配置已变化，未修改名片")
        if op in ops.RISK:
            # 只有普通成员的头衔申请、明确要求人工核对的头衔内容仍走申请流程。
            needs_review = op == "ask_title"
            limit = {
                "ask_title": 12,
                "title": 12,
                "rename": 32,
                "notice": 400,
                "everyone": 160,
            }.get(op, 40)
            if (
                (op not in ops.OPTIONAL_REASON and not card.strip())
                or len(card) > limit
                or ops.safe(card, limit) != card
            ):
                return finish(
                    "arguments",
                    "reject",
                    "blocked",
                    "理由可省略，填写时请使用 40 字以内的普通文字。"
                    if op in ops.OPTIONAL_REASON
                    else "请填写有效的操作内容或数量。",
                )

            async def permission_issue():
                try:
                    issue = await ops.authorization_issue(
                        api,
                        op,
                        requester,
                        bot,
                        target,
                        actor if decision else None,
                        superuser,
                        routed=bool(review_guard),
                    )
                except Exception:  # noqa: BLE001 - 高危操作无法核实身份时拒绝执行
                    return "无法核实成员和机器人在本群的权限，请稍后重试。"
                if not still_authorized():
                    return "本群授权或配置已变化，未执行。"
                return issue

            if issue := await permission_issue():
                return finish("risk_check", "reject", "blocked", issue)
            checked_content = False
            if (
                not decision
                and op in ("title", "ask_title")
                and hasattr(self, "router")
                and cfg["title_enabled"]
            ):
                verdict, layer = await self.router.p.semantic.content(
                    scope_id, actor, "title", card, cfg
                )
                checked_content = True
                needs_review = needs_review or verdict == "human"
                if not self.router.store.unchanged(scope_id, cfg) or verdict in (
                    "deny",
                    "ignore",
                ):
                    return finish(
                        "content",
                        verdict,
                        "blocked",
                        "头衔不符合群规" if verdict == "deny" else None,
                    )
            if not decision or decision == "approve":
                try:
                    fresh = await resources.prepare(
                        api, config, bot, op, card, target, actor=requester
                    )
                except Exception:
                    return finish(
                        "resource",
                        "reject",
                        "blocked",
                        "未找到唯一可用的资源或参数无效",
                    )
                if decision and resource != fresh:
                    return finish(
                        "resource_changed",
                        "reject",
                        "blocked",
                        "资源或名单已变化，请拒绝旧申请后重试",
                    )
                resource = fresh
                # 只有查询资源或等待内容审核后才再次请求 QQ，普通踢人无需重复查三次身份。
                if checked_content or op in ("cleanup", "recall", "remove_file"):
                    if issue := await permission_issue():
                        return finish("risk_check", "reject", "blocked", issue)
                    if checked_content and not self.router.store.unchanged(
                        scope_id, cfg
                    ):
                        return finish(
                            "changed",
                            "reject",
                            "blocked",
                            "头衔规则已变化，请重新发送。",
                        )
                if not still_authorized():
                    return finish("changed", "reject", "blocked", "配置已变化")
            description = f"{ops.RISK[op]} {target or ''} {card}"
            if isinstance(resource, list):
                description += " · 目标编号 " + "、".join(map(str, resource))
            if state.simulate:
                return finish(
                    "simulation", "pass", "simulated", f"模拟 {description}，未执行"
                )
            if not decision and needs_review:
                data = json.dumps([target, card, resource], ensure_ascii=False)
                task_id = self.approvals.create(bot, gid, actor, op, data, request_id)
                if not task_id:
                    return finish(
                        "duplicate", "ignore", "skipped", "重复申请或已有任务处理中"
                    )
                if hasattr(self, "router"):
                    finish("review", "undecided", "waiting", None)
                    await self.router.push(
                        call,
                        bot,
                        gid,
                        task_id,
                        "risk",
                        dict(
                            QQ=str(actor), 操作内容=review_texts.field(description, 330)
                        ),
                        op,
                        public_body=dict(
                            操作内容=f"{ops.RISK[op]} {target or ''} · 请核对原指令"
                        ),
                    )
                    return None
                return finish(
                    "review",
                    "undecided",
                    "waiting",
                    f"{description}。请另一位群主或超管在15分钟内 @机器人 批准 {task_id}，也可拒绝或忽略",
                )
            if decision:
                if review_guard and not review_guard():
                    return finish("changed", "reject", "blocked", "审核配置已变化")
                if not self.approvals.decide(
                    key, bot, gid, actor, decision, request_id
                ):
                    return finish(
                        "duplicate", "ignore", "skipped", "任务已处理或已过期"
                    )
                if decision != "approve":
                    return finish(
                        "review",
                        decision,
                        DECISIONS[decision],
                        "已拒绝" if decision == "reject" else None,
                    )
        if unresolved:
            finish("no_match", "undecided", "fallback", None)
            layer = "llm"
            from .community import resolve_fallback

            cfg = (
                self.router.store.config(f"{bot}:{gid}")
                if hasattr(self, "router")
                else None
            )
            label = (
                await classify(model, provider.strip(), args[0])
                if provider and (not cfg or cfg["command_model"])
                else "ignore"
            )
            if (
                policy(op) != state
                or (cfg and not self.router.store.unchanged(f"{bot}:{gid}", cfg))
                or denied_action()
                or actor_rule(config, bot, gid, actor)
            ):
                return finish("semantic_" + label, "ignore", "skipped", None)
            canonical = "禁言" if op == "mute" else "解禁"
            command = " ".join([canonical, *args[1:]])
            if label != op:
                default = resolve_fallback(cfg, "command", label) if cfg else "ignore"
                if default == "human":
                    if not state.simulate:
                        await self.router.command(
                            call, bot, gid, actor, args[0], target, command, op, cfg
                        )
                    return finish(
                        "unmatched",
                        "undecided",
                        "simulated" if state.simulate else "waiting",
                        None,
                    )
                layer = "default"
                if default == "deny":
                    return finish(
                        "unmatched", "reject", "blocked", "未识别管理指令，已拒绝"
                    )
                if default == "ignore":
                    return finish("unmatched", "ignore", "skipped", None)
            return finish(
                "semantic_" + label,
                "pass",
                "suggested",
                f"未执行。如确认，请发送 @机器人 {command}",
            )
        if (
            config.get("commands_enabled", True) is not True
            or denied_action()
            or (op in ops.OTHER and not permitted_scope("interaction_groups"))
        ):
            return finish("changed", "reject", "blocked", "授权已变化")
        if state.simulate:
            detail = f" {seconds}秒" if op == "mute" else ""
            return finish(
                "authorized",
                "pass",
                "simulated",
                f"模拟通过，未执行 {args[0]} {target}{detail}",
            )
        if not request_id:
            return finish("missing_id", "reject", "blocked", "缺少消息编号，未执行")
        try:
            finish("authorized", "pass", "pending", None)
        except sqlite3.IntegrityError:
            return finish("duplicate", "ignore", "skipped", None)

        try:
            if op in ops.REMOVALS:
                targets = resource if op == "cleanup" else [target]
                pause = self.kicks.reserve(bot, gid, request_id, len(targets))
                if pause:
                    if key:
                        self.approvals.complete(key, "blocked")
                    finish(
                        "kick_limit" if pause.first else "kick_paused",
                        "reject",
                        "blocked",
                        None,
                    )
                    return await self.kicks.warn(api, pause, still_authorized)

                async def check_cleanup(uid):
                    return (
                        await resources.cleanup_issue(api, uid, card)
                        or await permission_issue()
                    )

                await self.kicks.execute(
                    api, request_id, targets, op, still_authorized, check_cleanup
                )
            elif resource is not None:
                await resources.execute(api, op, card, resource, still_authorized)
            elif op in ops.RISK or op in ("like", "poke", "selfcard"):
                await ops.apply(api, op, target, card)
            else:
                await api.change(
                    "mute" if op == "selfmute" else op, target, seconds, card
                )
        except Stopped as stopped:
            if key:
                self.approvals.complete(key, "blocked")
            return finish(
                "changed",
                "reject",
                "blocked",
                f"操作已停止，已移出 {stopped.completed} 人。{stopped.reason.rstrip('。')}。",
            )
        except Rejected:
            if key:
                self.approvals.complete(key, "failed")
            return finish(
                "protocol",
                "reject",
                "failed",
                "QQ 拒绝了操作，已停止。请核对已处理的成员和机器人权限。"
                if op in ("cleanup", "recall")
                else "QQ 拒绝了操作，请核对机器人和目标的群权限。",
            )
        except Exception:
            if key:
                self.approvals.complete(key, "unconfirmed")
            return finish(
                "authorized", "pass", "unconfirmed", "操作未确认，请检查群内状态"
            )
        if key:
            self.approvals.complete(key, "success")
        if op in ops.RISK or op in ops.OTHER:
            label = (ops.RISK | ops.OTHER)[op]
            detail = f" {target}" if target else ""
            if op == "cleanup":
                detail = f"，共移出 {len(targets)} 人"
            elif op in ops.OPTIONAL_REASON and card:
                detail += f"（{card}）"
            return finish("authorized", "pass", "success", f"已执行{label}{detail}")
        reply = {
            "mute": f"已禁言 {target}，时长 {seconds} 秒",
            "release": f"已解禁 {target}",
            "card": f"已修改 {target} 的群名片",
            "lock": "已开启全群禁言",
            "unlock": "已解除全群禁言",
        }[op]
        if op in LABELS and card:
            reply += f"（{card}）"
        return finish("authorized", "pass", "success", reply)
