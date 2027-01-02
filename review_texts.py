"""全局审核文案。模板只替换白名单字段，不保存真实通知、审核凭据或示例数据。"""

import re
import sqlite3
import unicodedata
from dataclasses import dataclass
from functools import lru_cache

from . import review_card
from .delivery import tag_message

TOKEN = re.compile(r"\{([^{}\n]+)\}")
UNSAFE = re.compile(
    r"[\x00-\x09\x0b-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2066-\u2069\ufeff]"
)
PRIVATE = re.compile(
    r"(?i)cookie|bearer|token|password|密钥|验证码|密码|口令|api[_ -]?key|"
    r"sk-[a-z0-9_-]{12,}|eyJ[\w-]+\.[\w-]+\.[\w-]+|-----BEGIN .*? KEY"
)
MAX_LENGTH = 420
HISTORY = 20
LAYOUT = "_message_layout"


@dataclass(frozen=True)
class Scene:
    name: str
    category: str
    text: str
    extra: tuple[str, ...] = ()
    required: tuple[str, ...] = ()

    @property
    def variables(self):
        return list(dict.fromkeys((*TOKEN.findall(self.text), *self.extra)))


TASK = "待审核通知"
NOTICE = "结果与提醒"
MEMBER = ("昵称", "群号", "机器人")
APPLICANT = (
    "申请人　{昵称}（QQ {QQ}）\nQQ 等级　{等级}　·　性别　{性别}\n入群申请　{申请内容}"
)
JOIN_EXTRA = ("申请次数", "群号", "机器人")
SCENES = {
    "join": Scene(
        "入群申请",
        TASK,
        "【入群审核】\n" + APPLICANT + "\n\n{原因}",
        JOIN_EXTRA,
    ),
    "message": Scene(
        "群消息复核",
        TASK,
        "【群消息复核】{提及}（QQ {QQ}）\n「{消息摘要}」\n{原因}\n\n{处理说明}",
        MEMBER,
    ),
    "appeal": Scene(
        "成员申诉",
        TASK,
        "【成员申诉】\n申诉人　{提及}（QQ {QQ}）\n申诉理由　{申诉理由}\n请管理员复核处罚记录。",
        MEMBER,
    ),
    "card": Scene(
        "群名片修改",
        TASK,
        "【群名片审核】\n申请人　{提及}（QQ {QQ}）\n目标成员　QQ {目标QQ}\n新名片　{新名片}\n请确认是否允许修改。",
        MEMBER,
    ),
    "command": Scene(
        "管理指令",
        TASK,
        "【指令复核】\n发起人　{提及}（QQ {QQ}）\n{指令内容}\n批准后只提示正确写法，不执行操作。",
        MEMBER,
    ),
    "risk": Scene(
        "头衔申请与待办",
        TASK,
        "【操作审批】\n发起人　{提及}（QQ {QQ}）\n操作　{操作内容}\n请管理员核实后决定。",
        MEMBER,
    ),
    "friend": Scene(
        "好友申请",
        TASK,
        "【好友申请】\n申请人　QQ {QQ}\n申请内容　{申请内容}\n请管理员决定是否添加好友。",
        ("机器人",),
    ),
    "response": Scene(
        "审核操作反馈", NOTICE, "{处理结果}", ("任务", "群号", "机器人"), ("处理结果",)
    ),
    "join_result": Scene(
        "入群审核结果",
        NOTICE,
        "【入群审核结果】\n" + APPLICANT + "\n\n{审核结论}",
        ("审核结果", "审核方式", "审核依据", *JOIN_EXTRA),
    ),
    "reminder": Scene(
        "审核到期提醒",
        NOTICE,
        "【审核即将到期】\n{任务}　{编号}\n北京时间 {到期时间} 到期。{回复方式}{选项}。\n指令示例　{指令}\n超时不会自动执行。",
        ("群号", "机器人"),
        ("编号", "到期时间"),
    ),
    "role_watch": Scene(
        "机器人权限异常",
        NOTICE,
        "【机器人权限异常】\n机器人　{机器人}\n{异常说明}",
        ("群号",),
    ),
    "alert": Scene(
        "处罚暂停",
        NOTICE,
        "【处罚暂停】\n已达到每分钟处罚上限，暂停禁言和撤回 {暂停分钟} 分钟。\n请管理员核对近期记录。",
        ("群号", "机器人"),
    ),
    "actions": Scene(
        "通用回复提示",
        "通用设置",
        "{有效期}内{回复方式}{选项}\n指令示例　{指令}",
        required=("有效期", "选项", "指令"),
    ),
}

CHOICES = {
    "message": ("违规", "正常", "忽略"),
    "join": ("通过", "拒绝", "忽略"),
    "appeal": ("处理申诉",),
    "card": ("批准", "拒绝", "忽略"),
    "risk": ("批准", "拒绝", "忽略"),
    "command": ("批准", "拒绝", "忽略"),
}


def choices(kind, blocked=False):
    return ("拒绝", "忽略") if blocked and kind == "join" else CHOICES[kind]


def choice_text(kind, blocked=False):
    return "、".join(f"「{v}」" for v in choices(kind, blocked))


def field(value, limit=64):
    """动态值不能创建换行、消息段、模板变量或真实提及。"""
    text = " ".join(str(value or "").split())
    text = UNSAFE.sub("", text)
    if PRIVATE.search(unicodedata.normalize("NFKC", text)):
        return "已隐藏敏感信息"
    text = re.sub(r"(?i)\[CQ:[^\]]*\]", "（非文字）", text)
    text = text.translate(str.maketrans({"[": "［", "]": "］", "@": "＠"}))
    return text if len(text) <= limit else text[: limit - 1] + "…"


def snippet(value, limit=160, *, empty="未填写"):
    """保留申请说明和普通文字，避免把联系方式和推广链接再次发到群里。"""
    if not isinstance(value, str) or not value.strip():
        return empty
    # 给截断边界的联系方式留出识别空间，避免在超长消息上重复匹配。
    text = field(value, limit + 160)
    text = re.sub(
        r"(?i)(?:https?://|www\.|mqqapi://)[^\s，。；]+", "（链接已隐藏）", text
    )
    text = re.sub(r"[\w.+-]+＠[\w.-]+\.[\w-]+", "（邮箱已隐藏）", text)
    text = re.sub(r"\d(?:[ -]?\d){4,}", "（数字已隐藏）", text)
    return field(text, limit) or empty


def join_verdict(decision, layer, hit="", level_issue=""):
    """实发和预览共用。只描述最后生效的判定，不显示模型规则和内部回答。"""
    result = "已通过入群" if decision == "pass" else "已拒绝入群"
    details = [f"命中硬规则{hit}"] if hit else []
    if level_issue:
        details.append(level_issue)
    if layer == "human":
        method = "人工复核"
        conclusion = f"经人工复核，{result}。"
    elif layer == "default" or level_issue:
        method = "默认策略"
        conclusion = f"按本群默认设置，{result}。"
    elif layer == "llm":
        method = "群助手"
        conclusion = "群助手判断通过。" if decision == "pass" else "群助手判断拒绝。"
    else:
        method = "硬规则"
        conclusion = result + "。"
    return {
        "审核结论": "\n".join([*details, conclusion]),
        "审核结果": result,
        "审核方式": method,
        "审核依据": "，".join(details) or conclusion.rstrip("。"),
    }


def validate(kind, value):
    if not isinstance(kind, str) or kind not in SCENES:
        raise ValueError("未知审核场景")
    if not isinstance(value, str):
        raise ValueError("请填写文案")
    value = value.replace("\r\n", "\n").strip()
    if not value or len(value) > MAX_LENGTH or value.count("\n") > 15:
        raise ValueError(f"请填写 1 至 {MAX_LENGTH} 个字，最多 16 行")
    if UNSAFE.search(value) or re.search(r"(?i)\[CQ:", value):
        raise ValueError("文案不能包含控制字符或 CQ 码，请使用变量插入提及")
    try:
        value.encode("utf-8")
    except UnicodeError as exc:
        raise ValueError("文案含有无效字符") from exc
    rest = TOKEN.sub("", value)
    if "{" in rest or "}" in rest:
        raise ValueError("请检查变量的花括号是否完整")
    spec = SCENES[kind]
    tokens = TOKEN.findall(value)
    for name in tokens:
        if name not in spec.variables:
            raise ValueError("含有本场景不支持的变量，请点击下方变量插入")
    if len(tokens) > 22 or tokens.count("提及") > 1:
        raise ValueError("每条最多使用 22 个变量，只能提及同一人一次")
    for name in spec.required:
        if tokens.count(name) != 1:
            raise ValueError(f"请保留一个 {{{name}}}")
    if kind == "message" and "提及" not in tokens:
        raise ValueError("请保留 {提及}，用于在本群提醒发言人")
    if kind in CHOICES and not {"QQ", "提及"}.intersection(tokens):
        raise ValueError("请保留 {QQ} 或 {提及} 以识别当事人")
    if kind == "friend" and "QQ" not in tokens:
        raise ValueError("请保留 {QQ} 以识别申请人")
    return value


def _fill(template, values):
    # 只扫描模板一次。申请人提交的字面量 {QQ} 等原样显示。
    return TOKEN.sub(lambda m: str(values[m[1]]), template)


def message_layout(templates):
    # 老版本已经自定义过正文时，保留原来的展示方式。
    default = SCENES["message"].text
    fallback = "card" if templates.get("message", default) == default else "text"
    return templates.get(LAYOUT, fallback)


def _requested_layout(patch, text):
    layout = patch.get("layout", message_layout({"message": text}))
    if layout not in ("card", "text"):
        raise ValueError("请选择彩色卡片或简洁文字")
    return layout


def render(
    kind,
    templates,
    gid,
    dest,
    key,
    values,
    *,
    bot,
    blocked=False,
    can_quote=True,
    picture=None,
):
    """服务端实发与预览共用。仅在来源群为已入群成员生成一个真实 at。"""
    local = dest == -gid and gid > 0
    data = dict(values, 群号=str(gid), 机器人=str(bot))
    uid = str(data.get("QQ", ""))
    name = str(data.get("昵称") or "")
    data["昵称"] = name or "未获取"
    template = templates.get(kind, SCENES[kind].text)
    show_card = kind == "message" and bool(picture)
    if show_card:
        template = "发言人　{提及}（QQ {QQ}）"
    mention = (
        local
        and "{提及}" in template
        and kind in ("message", "card", "command", "risk", "appeal")
    )
    if mention and not re.fullmatch(r"[1-9]\d{4,11}", uid):
        raise ValueError("待提及的成员无效")
    data["提及"] = name or ("该成员" if "{QQ}" in template else f"QQ {uid}")
    if not mention and "{QQ}" not in template and name:
        data["提及"] = f"{name}（QQ {uid}）"
    if kind in CHOICES or kind == "reminder":
        task = data.get("task_kind", "join") if kind == "reminder" else kind
        options = choices(task, blocked)
        prefix = "@机器人 " if dest < 0 else ""
        hints = dict(
            回复方式="可引用回复" if can_quote else "请选择",
            有效期="24 小时" if kind == "appeal" else "15 分钟",
            选项=choice_text(task, blocked),
            指令=f"{prefix}{options[0]} {key}",
        )
        # 旧自定义模板可能写死了引用指引。在未确认协议能力时，降级为编号指令。
        if kind == "reminder":
            if not can_quote and ("引用" in template or "{指令}" not in template):
                template = SCENES["reminder"].text
            data.update(hints)
            footer = ""
        else:
            prompt = templates.get("actions", SCENES["actions"].text)
            if not can_quote and (
                "引用" in prompt or ("回复" in prompt and "{回复方式}" not in prompt)
            ):
                prompt = SCENES["actions"].text
            if kind == "message" and prompt == SCENES["actions"].text:
                hints["选项"] = "".join(f"「{word}」" for word in options)
                prompt = "{有效期}内{回复方式}{选项}\n" + (
                    "或发 {指令}" if can_quote else "示例　{指令}"
                )
            footer = _fill(prompt, hints)
    elif kind == "friend":
        footer = f"15 分钟内回复 同意好友 {key} 或 拒绝好友 {key}"
    else:
        footer = ""
    # 群号和回执编号由机器人写入，不能被申请正文替换。
    header = (
        f"来源群 {gid}\n"
        if gid and not local and kind != "response" and "{群号}" not in template
        else ""
    )
    before, at, after = template.partition("{提及}") if mention else (template, "", "")
    left = header + _fill(before, data)
    right = _fill(after, data) if at else ""
    suffix = ("\n" if show_card else "\n\n") + footer if footer else ""
    out = []
    if show_card:
        out.append({"type": "image", "data": {"file": "base64://" + picture}})
        left = "\n" + left
    elif not at:
        return left.rstrip() + suffix
    if not at:
        left += suffix
    if left:
        out.append({"type": "text", "data": {"text": left}})
    if at:
        out.append({"type": "at", "data": {"qq": uid}})
        if right or suffix:
            out.append({"type": "text", "data": {"text": right + suffix}})
    return out


def migrate(db):
    db.execute("""CREATE TABLE IF NOT EXISTS review_templates(
        kind TEXT NOT NULL, rev INTEGER NOT NULL, body TEXT,
        PRIMARY KEY(kind,rev))""")


def upgrade_join_profile(db):
    """只升级旧内置正文及其紧凑排版，原文留在历史版本中。"""
    old = "【入群审核】\n申请人　{昵称}（QQ {QQ}）\nQQ 等级　{等级}\n入群申请　{申请内容}\n\n{原因}"
    row = db.execute(
        "SELECT rev,body FROM review_templates WHERE kind='join' ORDER BY rev DESC LIMIT 1"
    ).fetchone()
    if not row or row[1] not in (old, old.replace("\n\n", "\n")):
        return
    rev, body = row
    updated = None if body == old else SCENES["join"].text.replace("\n\n", "\n")
    db.execute("INSERT INTO review_templates VALUES('join',?,?)", (rev + 1, updated))


def latest(db):
    rows = db.execute("""SELECT kind,rev,body FROM review_templates AS r
        WHERE rev=(SELECT max(rev) FROM review_templates WHERE kind=r.kind)""")
    result = {}
    for kind, rev, body in rows:
        if kind == LAYOUT and body in ("card", "text"):
            result[kind] = (rev, body)
            continue
        if kind not in SCENES:
            continue
        try:
            value = validate(kind, body) if body is not None else SCENES[kind].text
        except ValueError:
            value = SCENES[kind].text
        result[kind] = (rev, value)
    if LAYOUT in result and result[LAYOUT][0] != result.get("message", (0,))[0]:
        # 兼容临时回退旧版后又在旧版修改了文案。
        del result[LAYOUT]
    return result


def active(store):
    if store is None:
        return {}
    with store.db() as db:
        return {kind: value for kind, (_, value) in latest(db).items()}


def catalog(rows):
    items = []
    for kind, spec in SCENES.items():
        rev, value = rows.get(kind, (0, spec.text))
        items.append(
            dict(
                kind=kind,
                title=spec.name,
                category=spec.category,
                default=spec.text,
                text=value,
                rev=rev,
                variables=spec.variables,
            )
        )
        if kind == "message":
            items[-1]["layout"] = message_layout({k: v for k, (_, v) in rows.items()})
    return dict(items=items, limit=MAX_LENGTH)


def save(store, changes):
    if not isinstance(changes, dict) or not changes:
        raise ValueError("没有要保存的文案")
    with store.db() as db:
        db.execute("BEGIN IMMEDIATE")
        rows = latest(db)
        validated = {}
        for kind, patch in changes.items():
            if (
                kind not in SCENES
                or not isinstance(patch, dict)
                or not (
                    set(patch) == {"text", "rev"}
                    or (kind == "message" and set(patch) == {"text", "rev", "layout"})
                )
            ):
                raise ValueError("文案修改格式无效")
            rev, _ = rows.get(kind, (0, SCENES[kind].text))
            if type(patch["rev"]) is not int or patch["rev"] != rev:
                return {
                    "error": SCENES[kind].name + "已被其他页面修改，请先核对最新文案",
                    "code": "conflict",
                    "kind": kind,
                    "latest": catalog(rows),
                }
            try:
                value = validate(kind, patch["text"])
            except ValueError as exc:
                return {"error": f"{SCENES[kind].name} · {exc}", "kind": kind}
            validated[kind] = (rev, value)
            if kind == "message":
                # 正文和样式共用版本号，在同一个事务保存，不改变旧版表结构。
                validated[LAYOUT] = (rev, _requested_layout(patch, value))
        for kind, (rev, value) in validated.items():
            # 追加版本，保留原文作为备份。恢复默认后跟随内置文案升级。
            db.execute(
                "INSERT INTO review_templates VALUES(?,?,?)",
                (
                    kind,
                    rev + 1,
                    None if kind != LAYOUT and value == SCENES[kind].text else value,
                ),
            )
            db.execute(
                "DELETE FROM review_templates WHERE kind=? AND rev<=?",
                (kind, rev + 1 - HISTORY),
            )
        return catalog(latest(db))


SAMPLE_APPLICANT = {
    "昵称": "山茶",
    "QQ": "10002345",
    "等级": "32 级",
    "性别": "女",
    "申请内容": "朋友推荐，想一起交流游戏攻略。",
    "申请次数": "1",
}
JOIN_EXAMPLES = {
    "fixed": join_verdict("pass", "fixed", "「通过回答」第 2 条"),
    "template": dict(
        join_verdict("reject", "fixed", "「刷单返利」（固定规则第 3 条）"),
        申请内容="做单日结赚佣金",
    ),
    "assistant": join_verdict("pass", "llm"),
    "denied": dict(join_verdict("reject", "llm"), 申请内容="想来群里招人做推广。"),
    "human": join_verdict("pass", "human"),
    "default": join_verdict("reject", "default"),
}
SAMPLES = {
    "join": dict(
        SAMPLE_APPLICANT,
        原因="硬规则和模型均未匹配，我无法自主判断。请管理员审核。",
    ),
    "message": dict(
        昵称="小林",
        QQ="10003678",
        消息摘要="返利",
        原因="模型规则未匹配，无法自主判断是否违规",
        处理说明="确认违规后，尝试撤回原消息，达到处罚条件时禁言，基础时长 60 秒。",
        处理项=("尝试撤回原消息", "达到处罚条件时禁言，基础时长 60 秒"),
    ),
    "appeal": dict(昵称="小林", QQ="10003678", 申诉理由="讨论攻略时误触发了刷屏规则。"),
    "card": dict(昵称="山茶", QQ="10002345", 目标QQ="10002345", 新名片="山茶 · 新人"),
    "command": dict(
        昵称="小林", QQ="10003678", 指令内容="未识别的动词「暂停」 · 建议使用「禁言」"
    ),
    "risk": {"昵称": "山茶", "QQ": "10002345", "操作内容": "申请头衔 热心群友"},
    "friend": dict(QQ="10002345", 申请内容="你好，我是群里的山茶。"),
    "response": dict(
        任务="群消息复核",
        处理结果="你不能复核自己发出的消息。只有 AstrBot 管理员可自审群消息，请其他管理员或群主处理。",
    ),
    "join_result": SAMPLE_APPLICANT | JOIN_EXAMPLES["fixed"],
    "reminder": dict(
        任务="入群申请",
        编号="a12bc345de67",
        到期时间="18:30:00",
        选项=choice_text("join"),
    ),
    "role_watch": dict(异常说明="当前是普通成员，无法执行禁言等管理操作。"),
    "alert": dict(暂停分钟="5"),
}


@lru_cache(maxsize=1)
def _sample_picture():
    # 只缓存固定示例。真实通知、用户的模板和审核编号均不进入缓存。
    return review_card.picture(SAMPLES["message"])


def preview(body):
    kind = body.get("kind")
    target = body.get("target", "current")
    if (
        not isinstance(kind, str)
        or kind not in SCENES
        or target not in ("current", "custom", "private")
    ):
        raise ValueError("请选择有效的场景和预览位置")
    if kind == "actions":
        body = {
            **body,
            "actions": body.get("text"),
            "text": body.get("message", SCENES["message"].text),
        }
        kind = "message"
    values = SAMPLES[kind].copy()
    if kind == "join_result":
        example = body.get("example", "fixed")
        if not isinstance(example, str) or example not in JOIN_EXAMPLES:
            raise ValueError("请选择入群审核结果示例")
        values.update(JOIN_EXAMPLES[example])
    if kind == "friend":
        target = "private"
    elif target == "current":
        values.update(PUBLIC_SAMPLES.get(kind, {}))
    templates = {kind: validate(kind, body.get("text"))}
    use_card = kind == "message" and _requested_layout(body, templates[kind]) == "card"
    if kind in CHOICES:
        templates["actions"] = validate(
            "actions", body.get("actions", SCENES["actions"].text)
        )
    picture = _sample_picture() if use_card else None
    msg = render(
        kind,
        templates,
        0 if kind == "friend" else 123456,
        {"current": -123456, "custom": -654321, "private": 223344}[target],
        "a12bc345de67",
        values,
        bot=10001234,
        can_quote=body.get("numbered") is not True,
        picture=picture,
    )
    if body.get("debug") is True and kind != "friend":
        msg = tag_message(msg)
    if isinstance(msg, str):
        msg = [{"type": "text", "data": {"text": msg}}]
    parts = []
    for part in msg:
        if part["type"] == "image":
            parts.append(
                dict(
                    mention=False,
                    image=picture,
                    text="群消息复核 · "
                    + values["消息摘要"]
                    + " · "
                    + values["原因"]
                    + " · "
                    + values["处理说明"],
                )
            )
        elif part["type"] == "at":
            parts.append(dict(mention=True, text="@" + values["昵称"]))
        else:
            parts.append(dict(mention=False, text=part["data"]["text"]))
    return dict(parts=parts, fallback=use_card and not picture)


PUBLIC_SAMPLES = {
    "appeal": {"申诉理由": "已隐藏，请私下核实"},
    "card": {"新名片": "请核对原申请"},
    "risk": {"操作内容": "申请头衔，请核对原指令"},
    "command": {"指令内容": "请核对原指令"},
}


def panel_action(store, body):
    if body.get("scope") != "*":
        return {"error": "审核文案统一在全局设置"}
    try:
        if body["action"] == "review_templates":
            with store.db() as db:
                return catalog(latest(db))
        if body["action"] == "review_template_preview":
            return preview(body)
        return save(store, body.get("changes"))
    except ValueError as exc:
        return {"error": str(exc)}
    except sqlite3.Error:
        return {"error": "暂时无法访问审核文案，请稍后重试"}
