"""按列表顺序匹配固定规则，模板由服务端维护，输入不作为正则执行。"""

import re
import unicodedata

from .risk_templates import RISK_TEMPLATES, compact

TEMPLATES = {
    "link": (
        "外部网址",
        r"(?:https?://|www\.)[a-z0-9][a-z0-9._-]*",
        "https://example.com",
    ),
    "short": (
        "常见短链接",
        r"(?<![a-z0-9.])(?:t\.cn|url\.cn|suo\.im|bit\.ly|dwz\.cn|v\.douyin\.com)/[a-z0-9_-]+",
        "t.cn/Ab123",
    ),
    "invite": (
        "QQ群邀请链接",
        r"(?:qm\.qq\.com/(?:q/|cgi-bin/qm/)|jq\.qq\.com/|qun\.qq\.com/universal-share/)",
        "qm.qq.com/q/Example",
    ),
    "group": (
        "拉群引流",
        r"(?:加|进|入|搜)\s*(?:qq|q|扣扣)?\s*群(?:号)?\s*[:：]?\s*[1-9]\d{4,11}(?!\d)",
        "加群：123456",
    ),
    "wechat": (
        "微信联系方式",
        r"(?:加我?|联系|私聊)?\s{0,3}(?:微信|微[信芯]|v[x信]|w[x信])(?:号)?\s{0,4}[:：+ ]?\s{0,4}[a-z][a-z0-9_-]{5,19}(?![a-z0-9_-])",
        "加微信：demo_123",
    ),
    "phone": (
        "大陆手机号",
        r"(?<!\d)(?:\+?86[ -]?)?1[3-9]\d[ -]?\d{4}[ -]?\d{4}(?!\d)",
        "138 0000 0000",
    ),
    "email": (
        "电子邮箱",
        r"(?<![\w.+-])[a-z0-9_.+-]{1,64}@[a-z0-9.-]{1,100}\.[a-z]{2,20}\b",
        "demo@example.com",
    ),
    "rebate": (
        "刷单返利",
        r"(?:刷单|做单|垫付|点赞任务).{0,12}(?:返利|佣金|日结|返现|赚钱)",
        "做单日结赚佣金",
    ),
    "bet": (
        "博彩推广",
        r"(?:博彩|棋牌|百家乐|体育投注).{0,12}(?:开户|送彩金|充值|代理|返水)",
        "棋牌代理充值",
    ),
    "loan": (
        "贷款引流",
        r"(?:无抵押|免征信|低息|秒批).{0,10}(?:贷款|放款|借款)",
        "免征信秒批贷款",
    ),
    "trade": (
        "私下转账交易",
        r"(?:私聊|私下|加我).{0,10}(?:转账|付款|收款码|买号|卖号)",
        "私聊发收款码",
    ),
    "spam": ("连续重复字符", r"([^\s])\1{7,}", "哈哈哈哈哈哈哈哈"),
    "task_offer": (
        "招募刷单返佣",
        r"^(?:急招|诚招|招募|高薪招)(?:线上|兼职)?(?:刷单|做单|点赞任务)(?:员|兼职|人员)?"
        r"[\s,，、:：!！-]{0,4}(?:日结返佣|日结佣金|返利|返佣|赚佣金|日结)"
        r"[\s,，、:：!！-]{0,4}(?:私聊|私信|加我|联系我)(?:报名|咨询|加入|领取)?[!！。.\s]*$",
        "招募刷单兼职，日结返佣，私聊报名",
    ),
    "bet_offer": (
        "招揽博彩开户",
        r"^(?:博彩|百家乐|体育投注)(?:平台|网站)?(?:新用户|新人|首次)?(?:开户|充值)"
        r"[\s,，、:：!！-]{0,4}(?:送彩金|送现金|高额返水)"
        r"[\s,，、:：!！-]{0,4}(?:私聊|私信|加我|联系我)(?:注册|领取|拿链接|开户)?[!！。.\s]*$",
        "博彩平台新人开户送彩金，私信领取",
    ),
    **RISK_TEMPLATES,
}
PATTERNS = {k: re.compile(v[1], re.I) for k, v in TEMPLATES.items()}
SCOPES = ("message", "join", "card", "title", "appeal")
ACTIONS = {"allow": "放行", "deny": "拒绝", "human": "人工复核"}


_INVISIBLE = dict.fromkeys(map(ord, "\u200b\u200c\u200d\ufeff"))


def clean_text(text):
    return unicodedata.normalize("NFKC", text.translate(_INVISIBLE))


def normalize(text):
    return clean_text(text).casefold()


def match_word(terms, text):
    """拒绝词、预筛词共用匹配口径。精确放行名单单独校验。"""
    if not terms:
        return None
    content = normalize(text)
    for term in terms:
        if (
            isinstance(term, str)
            and (key := normalize(term).strip())
            and key in content
        ):
            return term
    return None


def condition(row):
    """引用模板和手工编辑按同一标准识别重复条件。"""
    return row["scene"], row["mode"], normalize(row["value"]).strip()


def validate_rules(rows):
    if not isinstance(rows, list) or len(rows) > 48:
        raise ValueError("最多 48 条固定规则")
    seen = set()
    for row in rows:
        if (
            not isinstance(row, dict)
            or set(row) != {"scene", "mode", "value", "action", "enabled"}
            or type(row["enabled"]) is not bool
            or any(
                not isinstance(row[k], str)
                for k in ("scene", "mode", "value", "action")
            )
            or row["scene"] not in SCOPES
            or row["action"] not in ACTIONS
            or row["mode"] not in ("template", "exact", "contains")
        ):
            raise ValueError("规则字段无效")
        key = condition(row)
        _, mode, text = key
        if (
            not text
            or len(row["value"]) > 100
            or (mode == "template" and row["value"] not in PATTERNS)
        ):
            raise ValueError("请选择模板或填写 1 至 100 个字符")
        if row["enabled"] and key in seen:
            raise ValueError("同一场景存在重复或冲突的固定规则")
        if row["enabled"]:
            seen.add(key)


def matches(cfg, scene, text):
    if not cfg.get("fixed_rules"):
        return
    normalized = normalize(text).strip()
    condensed = None
    for i, row in enumerate(cfg.get("fixed_rules", ()), 1):
        if not row["enabled"] or row["scene"] != scene:
            continue
        mode, value = row["mode"], row["value"]
        if mode == "template":
            if value in RISK_TEMPLATES:
                if condensed is None:
                    condensed = compact(normalized)
                hit = PATTERNS[value].search(condensed)
            else:
                hit = PATTERNS[value].search(normalized)
        else:
            term = normalize(value).strip()
            hit = term == normalized if mode == "exact" else term in normalized
        if hit:
            yield i, row


def first(cfg, scene, text):
    return next(matches(cfg, scene, text), None)


def review_label(index, row):
    """仅展示内置名称，不把自定义关键词或精确回答发到群里。"""
    label = f"固定规则第 {index} 条"
    if row["mode"] == "template":
        label += f"「{TEMPLATES[row['value']][0]}」"
    return label


def position(cfg, scene, index):
    """入群设置单独列出规则，编号包含本页停用项，不计入其他场景。"""
    if scene != "join":
        return index
    return sum(row["scene"] == scene for row in cfg["fixed_rules"][:index])


def explain(cfg, scene, text):
    return [
        f"第 {position(cfg, scene, i)} 条 · "
        + (TEMPLATES[r["value"]][0] if r["mode"] == "template" else r["value"])
        + " · "
        + ACTIONS[r["action"]]
        for i, r in matches(cfg, scene, text)
    ]
