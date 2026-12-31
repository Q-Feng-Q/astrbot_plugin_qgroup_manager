"""可按需引用的群规。单群生成草稿，批量引用校验所有群版本后一次提交。"""

import json
import secrets

from .community import validate
from .fixed import TEMPLATES, condition, normalize
from .risk_templates import RISK_TEMPLATES
from .rule_checks import SCENES, action_text, conflict_hints, language_condition
from .template_links import BEHAVIOR_FIELDS, attach, choose, receipt, update_plan


def fixed(scene, action, *names, mode="template"):
    return [
        dict(scene=scene, mode=mode, value=name, action=action, enabled=True)
        for name in names
    ]


COMMON_RISKS = (
    "gambling_lure",
    "bet_leads",
    "illegal_recruit",
    "money_mule",
    "card_trade",
    "income_lure",
)
RECRUITMENT_RULE = "拒绝：以暗语、谐音或拆字明确招揽赌博、洗钱或其他违法活动，诱导加好友、看主页或转群参与，排除提醒和求助"
JOIN_RECRUITMENT_RULE = "拒绝：申请者明确表示来拉人参赌、参与跑分洗钱、租售银行卡或买卖实名账号，排除举报、求助和正常讨论"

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
        *fixed("message", "human", "invite", "group", "trade", "loan", *COMMON_RISKS),
    ],
    "join": fixed(
        "join", "human", "rebate", "bet", "loan", "invite", "group", *COMMON_RISKS
    ),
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
        RECRUITMENT_RULE,
    ],
    "join_llm_rules": [
        "拒绝：申请者明确说明进群目的是招募刷单、推广博彩、诈骗或批量拉人，排除求助和举报",
        "拒绝：申请者明确表示要冒充管理员向成员收费或收集成员的个人登录凭据",
        JOIN_RECRUITMENT_RULE,
    ],
}
ANTI_LURE = {
    "name": "防赌博与违法引流",
    "message": fixed("message", "human", *RISK_TEMPLATES),
    "join": fixed("join", "human", *RISK_TEMPLATES),
    "llm_rules": [
        GENERAL["llm_rules"][0],
        RECRUITMENT_RULE,
        "拒绝：以游戏、赛事预测、带单或翻本为名，明确引诱他人到站外充值、下注或参赌，排除正常游戏交流和反赌提醒",
        "拒绝：打着兼职、日结或轻松赚钱的旗号，招人代收转账、垫资刷单、租售银行卡或实名账号，排除举报和咨询风险",
        "拒绝：以高薪出境或发展下线返佣为诱饵，明确拉人参与诈骗、传销，排除正规招聘、提醒和求助",
        "拒绝：明确招揽他人参与诈骗、买卖个人信息、违禁品或假证，诱导私聊接单或付费入群，排除求助和提醒",
        "拒绝：冒充客服或追损团队，诱导受害者私聊、先交费用或共享屏幕来退款、找回损失，排除举报和求助",
    ],
    "join_llm_rules": [
        JOIN_RECRUITMENT_RULE,
        "拒绝：明确自称入群是为了招募诈骗人员、拉人垫资刷单、售卖违禁品或他人隐私，排除受害者求助和防骗宣传",
    ],
}
RULE_TEMPLATES = {"general": GENERAL, "anti_lure": ANTI_LURE}
PARTS = (
    "public",
    "message",
    "join",
    "identity",
    "behavior",
    "llm_rules",
    "join_llm_rules",
)
CUSTOM_PARTS = (*PARTS, "words", "appeal")
TEMPLATE_FIELDS = frozenset(
    (
        "group_rules",
        "fixed_rules",
        "words",
        "llm_rules",
        "join_llm_rules",
        *BEHAVIOR_FIELDS,
    )
)


def quote(name, parts, scope, shared, draft, *, catalog=None, picks=None):
    """合并到当前表单，不写数据库，也不调用模型或协议端。"""
    if catalog is None:
        catalog = RULE_TEMPLATES
    if isinstance(name, str) and name.startswith("custom_") and name not in catalog:
        raise ValueError("模板已更改或删除，请刷新后重新选择")
    if (
        not isinstance(name, str)
        or name not in catalog
        or not isinstance(parts, list)
        or not parts
        or any(
            part not in CUSTOM_PARTS or not catalog[name].get(part) for part in parts
        )
        or len(parts) != len(set(parts))
    ):
        raise ValueError("请选择有效的规则模板和引用范围")
    if scope == "*" and "public" in parts:
        raise ValueError("公开群规需在具体群中设置")
    validate(draft, partial=True)
    original = shared | draft
    cfg = validate(original)
    template = choose(catalog[name], parts, picks)
    patch, skipped, conflicts = {}, [], []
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
    seen = {condition(row): row for row in rows if not row["enabled"]}
    seen.update({condition(row): row for row in rows if row["enabled"]})
    additions = []
    for part in ("message", "join", "identity", "appeal"):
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
                scene = SCENES[row["scene"]]
                current = seen[key]
                if action_text(current) != action_text(row):
                    conflicts.append(
                        f"{scene}「{label}」模板为{action_text(row)}，保留本群的{action_text(current)}。"
                    )
                skipped.append(f"{scene}已设置「{label}」")
                continue
            seen[key] = row
            additions.append(row.copy())
    if additions:
        if len(rows) + len(additions) > 48:
            raise ValueError("合并后超过 48 条固定规则，请减少引用范围或整理已有规则")
        patch["fixed_rules"] = rows + additions
        added += len(additions)
    if "words" in parts:
        words = {normalize(word).strip() for word in cfg["words"]}
        new_words = []
        for word in template["words"]:
            if (term := normalize(word).strip()) and term not in words:
                new_words.append(word)
                words.add(term)
        if new_words:
            patch["words"] = cfg["words"] + new_words
            added += len(new_words)
        if len(new_words) < len(template["words"]):
            skipped.append("保留已有的相同违禁词")
    for field in ("llm_rules", "join_llm_rules"):
        if field not in parts:
            continue
        label = "群消息" if field == "llm_rules" else "入群"
        existing = {language_condition(rule): rule[:2] for rule in cfg[field]}
        new = []
        for rule in template[field]:
            description = language_condition(rule)
            if description not in existing:
                existing[description] = rule[:2]
                new.append(rule)
            elif existing[description] != rule[:2]:
                conflicts.append(
                    f"{label}模型规则「{description}」模板为{rule[:2]}，保留在先的{existing[description]}。"
                )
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
    updated = validate(original | patch)
    if added:
        previous = {item["text"] for item in conflict_hints(cfg)}
        conflicts.extend(
            item["text"]
            for item in conflict_hints(updated)
            if item["text"] not in previous
        )
    return dict(
        patch=patch,
        added=added,
        skipped=skipped,
        conflicts=conflicts,
        receipt=receipt(name, catalog[name], cfg, patch),
    )


def extract(name, cfg):
    """只保留可复用的规则，不复制审核去向、权限和通知。"""
    if (
        not isinstance(name, str)
        or not 1 <= len(name.strip()) <= 32
        or not name.isprintable()
    ):
        raise ValueError("模板名称请填写 1 至 32 个可见字符")
    template = {"name": name.strip(), "public": cfg["group_rules"].strip()}
    for field in ("llm_rules", "join_llm_rules", "words"):
        template[field] = cfg[field].copy()
    for part, scenes in (
        ("message", ("message",)),
        ("join", ("join",)),
        ("identity", ("card", "title")),
        ("appeal", ("appeal",)),
    ):
        template[part] = [
            row.copy() for row in cfg["fixed_rules"] if row["scene"] in scenes
        ]
    template["behavior"] = {}
    if cfg["flood"] or cfg["duplicate_limit"] or cfg["night"]:
        template["behavior"] = {field: cfg[field] for field in BEHAVIOR_FIELDS}
    if not any(template.get(key) for key in CUSTOM_PARTS):
        raise ValueError("请先添加至少一条可复用的规则或公开群规")
    return template


class Library:
    def __init__(self, store):
        self.store = store

    def catalog(self, db=None):
        if db is None:
            with self.store.db() as conn:
                return self.catalog(conn)
        return RULE_TEMPLATES | {
            key: json.loads(raw)
            for key, raw in db.execute(
                "SELECT id,body FROM rule_library ORDER BY rowid DESC"
            )
        }

    def checked(self, db, scope, expected):
        rev, data = self.store.current(scope, db)
        if type(expected) is not int or rev != expected:
            group = "全局默认设置" if scope == "*" else f"群 {scope} 的配置"
            raise ValueError(f"{group}已变化，请刷新后重试")
        return data

    def preview(self, scope, body):
        """在同一读事务中核对群版本和模板内容，只返回草稿差异。"""
        if scope == "*":
            raise ValueError("请先选择具体群")
        with self.store.db() as db:
            db.execute("BEGIN")
            shared = self.checked(db, "*", body.get("shared_rev"))
            self.checked(db, scope, body.get("rev"))
            if body.get("action") == "template_diff":
                validate(body.get("values"), partial=True)
                return update_plan(
                    db, scope, self.catalog(db), validate(shared | body["values"]), body
                )
            return quote(
                body.get("template"),
                body.get("parts"),
                scope,
                shared,
                body.get("values"),
                catalog=self.catalog(db),
                picks=body.get("picks"),
            )

    def create(self, scope, body):
        if scope == "*":
            raise ValueError("请先选择具体群")
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            shared = self.checked(db, "*", body.get("shared_rev"))
            local = self.checked(db, scope, body.get("rev"))
            template = extract(body.get("name"), validate(shared | local))
            return self._write(db, template)

    def save(self, body):
        """在模板库独立编写，既不读取群设置也不写入群配置。"""
        values = body.get("values")
        if not isinstance(values, dict) or not values.keys() <= TEMPLATE_FIELDS:
            raise ValueError("模板只能保存通用规则和公开群规")
        template = extract(body.get("name"), validate(values))
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            return self._write(db, template, body.get("template"))

    def _write(self, db, template, previous=None):
        catalog = self.catalog(db)
        if previous is not None:
            if not isinstance(previous, str) or previous in RULE_TEMPLATES:
                raise ValueError("内置模板只读，请复制后编辑")
            if previous not in catalog:
                raise ValueError("模板已更改或删除，请刷新后重试")
            template["family"] = catalog[previous].get("family", previous)
        elif len(catalog) - len(RULE_TEMPLATES) >= 30:
            raise ValueError("最多可保存 30 个自定义模板")
        name = template["name"]
        if any(
            key != previous and name.casefold() == item["name"].casefold()
            for key, item in catalog.items()
        ):
            raise ValueError("此模板名称已存在，请使用其他名称")
        # 群里只保存规则副本。编辑后换用新 ID，让旧预览无法误用新内容。
        key = "custom_" + secrets.token_hex(8)
        data = (key, name, json.dumps(template, ensure_ascii=False))
        if previous is None:
            db.execute("INSERT INTO rule_library VALUES(?,?,?)", data)
        else:
            db.execute(
                "UPDATE rule_library SET id=?,name=?,body=? WHERE id=?",
                (*data, previous),
            )
        return dict(template=key, rule_templates=self.catalog(db))

    def remove(self, key):
        if not isinstance(key, str) or key in RULE_TEMPLATES:
            raise ValueError("不能删除内置模板")
        with self.store.db() as db:
            if not db.execute("DELETE FROM rule_library WHERE id=?", (key,)).rowcount:
                raise ValueError("模板已更改或删除，请刷新后重试")
            return dict(rule_templates=self.catalog(db))

    def batch(self, body, allowed, *, commit=False):
        targets = body.get("targets")
        if not isinstance(targets, dict) or not 1 <= len(targets) <= 50:
            raise ValueError("请选择 1 至 50 个已管理群")
        if "*" in targets or not targets.keys() <= set(allowed):
            raise ValueError("存在不在管理范围内的群，请刷新")
        if commit and body.get("confirmed") is not True:
            raise ValueError("请先检查变更清单再确认")
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE" if commit else "BEGIN")
            shared = self.checked(db, "*", body.get("shared_rev"))
            catalog = self.catalog(db)
            rows, changes = [], []
            for scope, rev in targets.items():
                local = self.checked(db, scope, rev)
                try:
                    plan = quote(
                        body.get("template"),
                        body.get("parts"),
                        scope,
                        shared,
                        local,
                        catalog=catalog,
                        picks=body.get("picks"),
                    )
                except ValueError as exc:
                    raise ValueError(f"群 {scope} 无法引用，{exc}") from exc
                patch = plan["patch"]
                if patch:
                    changes.append((scope, rev + 1, json.dumps(local | patch)))
                    if commit and plan["receipt"]["items"]:
                        attach(db, scope, catalog, [plan["receipt"]])
                cfg = validate(shared | local)
                rows.append(
                    dict(
                        scope=scope,
                        added=plan["added"],
                        skipped=plan["skipped"],
                        conflicts=plan["conflicts"],
                        fields=list(patch),
                        punish=cfg["punish"],
                        points=cfg["points_enabled"],
                        join=cfg["join_mode"] == "rules",
                    )
                )
            if commit:
                db.executemany("INSERT INTO settings VALUES(?,?,?)", changes)
            return dict(rows=rows, changed=len(changes))
