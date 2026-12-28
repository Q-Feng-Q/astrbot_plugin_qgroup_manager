"""可按需引用的群规。模板只生成草稿，权限与各群现有设置由原流程管理。"""

from .community import validate
from .fixed import TEMPLATES, condition, normalize


def fixed(scene, action, *names, mode="template"):
    return [
        dict(scene=scene, mode=mode, value=name, action=action, enabled=True)
        for name in names
    ]


GENERAL = {
    "name": "通用交流群",
    "public": (
        "1. 友善交流，对事不对人，不辱骂、骚扰或冒充管理人员。\n"
        "2. 不刷屏、不重复灌水，长内容请尽量合并发送。\n"
        "3. 未经管理员同意，请勿发广告、拉人进群或私聊推销。\n"
        "4. 禁止刷单返利、博彩和诱导转账。遇到可疑消息，请联系管理员核实。\n"
        "5. 保护彼此隐私，未经同意不公开他人的联系方式、照片或聊天记录。\n"
        "6. 对处理结果有疑问，请联系管理员复核，说明时间和具体情况。"
    ),
    "message": [
        *fixed("message", "deny", "task_offer", "bet_offer"),
        *fixed("message", "human", "invite", "group", "trade", "loan"),
    ],
    "join": fixed("join", "human", "rebate", "bet", "loan", "invite", "group"),
    "identity": [
        *fixed("card", "human", "官方客服", "群主助理", mode="contains"),
        *fixed("title", "human", "官方客服", "群主助理", mode="contains"),
    ],
    "behavior": dict(flood=8, window=10, duplicate_limit=4, behavior_action="observe"),
    "llm_rules": [
        "允许：明确在提醒他人防骗、举报或分析广告，且没有招揽、引流和索款意图",
        "允许：正常求助、讨论或分享与话题有关的资料，没有推销、骚扰或诱导私下交易",
        "拒绝：以兼职、奖励或高收益为诱饵，明确招揽刷单、博彩、垫资或私下汇款",
        "拒绝：冒充群主、群管或客服，要求成员转账或提供账号登录凭据",
        "拒绝：明确针对具体成员进行人身侮辱、威胁或恶意公开其个人隐私，排除引用举报",
    ],
    "join_llm_rules": [
        "拒绝：申请者明确说明进群目的是招募刷单、推广博彩、诈骗或批量拉人，排除求助和举报",
        "拒绝：申请者明确表示要冒充管理员向成员收费或收集成员的个人登录凭据",
    ],
}
RULE_TEMPLATES = {"general": GENERAL}
PARTS = (
    "public",
    "message",
    "join",
    "identity",
    "behavior",
    "llm_rules",
    "join_llm_rules",
)


def language_condition(rule):
    # 相同描述即使处理方向不同，也须保留在先的规则。
    return normalize(rule).split(":", 1)[1].strip()


def quote(name, parts, scope, shared, draft):
    """合并到当前表单，不写数据库，也不调用模型或协议端。"""
    if (
        not isinstance(name, str)
        or name not in RULE_TEMPLATES
        or not isinstance(parts, list)
        or not parts
        or any(part not in PARTS for part in parts)
        or len(parts) != len(set(parts))
    ):
        raise ValueError("请选择有效的规则模板和引用范围")
    if scope == "*" and "public" in parts:
        raise ValueError("公开群规需在具体群中设置")
    validate(draft)
    original = shared | draft
    cfg = validate(original)
    template = RULE_TEMPLATES[name]
    patch, skipped = {}, []
    added = 0
    if "public" in parts:
        if cfg["group_rules"].strip():
            skipped.append("已有本群公开群规")
        else:
            patch["group_rules"] = template["public"]
            added += 1
    if "behavior" in parts:
        if (template["behavior"].keys() | {"night"}) & original.keys():
            skipped.append("已有行为检测设置")
        else:
            patch.update(template["behavior"])
            added += 1
    rows = cfg["fixed_rules"]
    seen = {condition(row) for row in rows}
    additions = []
    for part in ("message", "join", "identity"):
        if part not in parts:
            continue
        for row in template[part]:
            key = condition(row)
            if key in seen:
                label = (
                    TEMPLATES[row["value"]][0]
                    if row["mode"] == "template"
                    else row["value"]
                )
                scene = {
                    "message": "群消息",
                    "join": "入群",
                    "card": "名片",
                    "title": "头衔",
                }[row["scene"]]
                skipped.append(f"{scene}已设置「{label}」")
                continue
            seen.add(key)
            additions.append(row.copy())
    if additions:
        if len(rows) + len(additions) > 48:
            raise ValueError("合并后超过 48 条固定规则，请减少引用范围或整理已有规则")
        patch["fixed_rules"] = rows + additions
        added += len(additions)
    for field in ("llm_rules", "join_llm_rules"):
        if field not in parts:
            continue
        label = "群消息" if field == "llm_rules" else "入群"
        existing = {language_condition(rule) for rule in cfg[field]}
        new = [
            rule for rule in template[field] if language_condition(rule) not in existing
        ]
        duplicates = len(template[field]) - len(new)
        if duplicates:
            skipped.append(f"{label}已有 {duplicates} 条相同描述的模型规则")
        if new:
            if len(cfg[field]) + len(new) > 12:
                raise ValueError(
                    f"合并后超过 12 条{label}模型规则，请减少引用范围或整理已有规则"
                )
            patch[field] = cfg[field] + new
            added += len(new)
    validate(original | patch)
    return dict(patch=patch, added=added, skipped=skipped)
