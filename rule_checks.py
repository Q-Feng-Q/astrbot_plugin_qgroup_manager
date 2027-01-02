"""只读规则检查。按执行顺序解释确定的重叠，不调用模型或协议端。"""

from .community import BUILTIN_WORDS, CONTENT
from .fixed import ACTIONS, TEMPLATES, match_word, normalize, position

SCENES = {
    "join": "入群",
    "message": "群消息",
    "card": "群名片",
    "title": "头衔",
    "appeal": "申诉",
}


def language_condition(rule):
    return normalize(rule).split(":", 1)[1].strip()


def rule_title(row):
    return TEMPLATES[row["value"]][0] if row["mode"] == "template" else row["value"]


def action_text(row):
    return ACTIONS[row["action"]] if row["enabled"] else "停用"


def conflict_hints(cfg):
    """提示有证据的冲突和明确覆盖关系，保留已有规则的执行优先级。"""
    issues = []
    for scene in ("join", "message", *CONTENT):

        def warn(key, reason):
            issues.append(
                dict(scene=scene, field=key, text=SCENES[scene] + " · " + reason)
            )

        deny = cfg[scene + "_deny"] if scene != "message" else cfg["words"]
        if scene == "message" and cfg["builtin"]:
            deny = [*BUILTIN_WORDS, *deny]
        allowed = (
            {}
            if scene == "message"
            else {a.casefold(): a for a in cfg[scene + "_allow"]}
        )
        for answer in allowed.values():
            if term := match_word(deny, answer):
                warn(
                    scene + "_allow",
                    f"允许的「{answer}」包含拒绝词「{term}」，先按拒绝词处理。",
                )
        previous = []
        for i, row in enumerate(cfg["fixed_rules"], 1):
            if not row["enabled"] or row["scene"] != scene or row["mode"] == "template":
                continue
            i = position(cfg, scene, i)
            name = rule_title(row)
            term = normalize(name).strip()
            label = f"固定规则第 {i} 条「{name}」设为{action_text(row)}"
            blocked = match_word(deny, term)
            if blocked and row["action"] != "deny":
                warn("fixed_rules", f"{label}，先按拒绝词「{blocked}」处理。")
            elif (
                row["mode"] == "exact"
                and name.strip().casefold() in allowed
                and row["action"] != "allow"
            ):
                warn("fixed_rules", f"{label}，原文与允许名单相同，先按允许名单处理。")
            else:
                for index, old, keyword in previous:
                    if keyword in term and old["action"] != row["action"]:
                        warn(
                            "fixed_rules",
                            f"{label}，先命中第 {index} 条「{rule_title(old)}」，按{action_text(old)}处理。",
                        )
                        break
            if row["mode"] == "contains":
                previous.append((i, row, term))
        field = "llm_rules" if scene == "message" else scene + "_llm_rules"
        first = {}
        for i, rule in enumerate(cfg[field], 1):
            desc = language_condition(rule)
            if desc in first:
                j, decision = first[desc]
                if decision != rule[:2]:
                    warn(
                        field,
                        f"模型规则第 {j}、{i} 条描述相同，分别要求{decision}和{rule[:2]}。请保留一种处理方式。",
                    )
            else:
                first[desc] = (i, rule[:2])
    return issues
