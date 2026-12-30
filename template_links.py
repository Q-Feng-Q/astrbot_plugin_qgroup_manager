"""按群记录实际引入的规则。只读比较模板变更，更新必须逐项选择后另行保存。"""

import json
from collections import defaultdict

from .community import DEFAULT, validate
from .fixed import condition, normalize
from .rule_checks import SCENES, action_text, language_condition, rule_title

FIXED_PARTS = ("message", "join", "identity", "appeal")
ARRAYS = ("words", "llm_rules", "join_llm_rules")
SINGLES = ("public", "behavior")
BEHAVIOR_FIELDS = ("flood", "window", "night", "duplicate_limit", "behavior_action")
LABELS = {
    "public": "公开群规",
    "words": "违禁词",
    "llm_rules": "群消息 LLM",
    "join_llm_rules": "入群 LLM",
    "behavior": "行为检测",
    **SCENES,
}


def choose(tpl, parts, picks):
    """索引只引用服务端目录中的规则。未传 picks 沿用旧版整项引用。"""
    if picks is None:
        return tpl
    if (
        not isinstance(picks, dict)
        or not picks.keys() <= set(parts)
        or picks.keys() & set(SINGLES)
    ):
        raise ValueError("请选择有效的模板子项")
    selected = dict(tpl)
    for part, indices in picks.items():
        rows = tpl[part]
        if (
            not isinstance(indices, list)
            or not indices
            or any(type(i) is not int or not 0 <= i < len(rows) for i in indices)
            or len(set(indices)) != len(indices)
        ):
            raise ValueError("模板条目无效，请重新选择")
        selected[part] = [rows[i] for i in sorted(indices)]
    return selected


def tag(part, value):
    if part in SCENES:
        return json.dumps(condition(value), ensure_ascii=False)
    if part == "words":
        return normalize(value).strip()
    if part in ARRAYS:
        return language_condition(value)
    return part


def index(tpl):
    """模板索引按名片和头衔分别跟踪，即使旧模板仍将两者存放在 identity。"""
    entries = defaultdict(dict)
    for key in (*FIXED_PARTS, *ARRAYS, *SINGLES):
        if not tpl.get(key):
            continue
        values = [tpl[key]] if key in SINGLES else tpl[key]
        for i, value in enumerate(values):
            part = value["scene"] if key in FIXED_PARTS else key
            if part == "behavior":
                value = {k: value.get(k, DEFAULT[k]) for k in BEHAVIOR_FIELDS}
            entries[part].setdefault(tag(part, value), (f"{key}:{i}", value))
    return entries


def current_items(cfg):
    result = defaultdict(dict)
    for i, row in enumerate(cfg["fixed_rules"]):
        part = row["scene"]
        result[part].setdefault(tag(part, row), []).append((i, row))
    for part in ARRAYS:
        for i, value in enumerate(cfg[part]):
            result[part].setdefault(tag(part, value), []).append((i, value))
    result["public"]["public"] = [(0, cfg["group_rules"])]
    result["behavior"]["behavior"] = [(0, {k: cfg[k] for k in BEHAVIOR_FIELDS})]
    return result


def receipt(key, tpl, cfg, patch):
    """只为实际新增的项目记录来源，避免把群内的旧规则认作模板副本。"""
    added = {}
    for field in ("fixed_rules", *ARRAYS):
        if field in patch:
            for row in patch[field][len(cfg[field]) :]:
                part = row["scene"] if field == "fixed_rules" else field
                added[part, tag(part, row)] = row
    if "group_rules" in patch:
        added["public", "public"] = patch["group_rules"]
    if set(patch).intersection(BEHAVIOR_FIELDS):
        added["behavior", "behavior"] = {
            k: patch.get(k, DEFAULT[k]) for k in BEHAVIOR_FIELDS
        }
    items = []
    for part, items_by_tag in index(tpl).items():
        for identity, (ref, value) in items_by_tag.items():
            if added.get((part, identity)) == value:
                items.append(ref)
    return {"template": key, "items": items}


def attach(db, scope, catalog, receipts):
    """与保存群配置共用事务。来源和基线只从可信模板重建。"""
    if scope == "*" or not isinstance(receipts, list) or len(receipts) > 300:
        raise ValueError("模板来源无效")
    for item in receipts:
        if not isinstance(item, dict) or not isinstance(item.get("template"), str):
            raise ValueError("模板来源无效")
        key = item["template"]
        if key not in catalog:
            raise ValueError("草稿引用的模板已更改或删除，请重新引用或仅保存本群规则")
        tpl = catalog[key]
        family = tpl.get("family", key)
        chosen = item.get("items")
        if (
            not isinstance(chosen, list)
            or not chosen
            or any(not isinstance(i, str) for i in chosen)
        ):
            raise ValueError("模板条目无效")
        pending = set(chosen)
        for part, available in index(tpl).items():
            entries = {t: v for t, (name, v) in available.items() if name in pending}
            if not entries:
                continue
            pending.difference_update(available[t][0] for t in entries)
            row = db.execute(
                "SELECT baseline,known FROM template_links WHERE scope=? AND family=? AND part=?",
                (scope, family, part),
            ).fetchone()
            baseline = json.loads(row[0]) if row else {}
            # 首次引用时未选的旧项保持隐藏，后续新增但暂未选的项目下次仍可更新。
            known = row[1] if row else json.dumps(list(available), ensure_ascii=False)
            # 同一个条件被移除再从别处引用时，改用新来源。
            for other, raw in db.execute(
                "SELECT family,baseline FROM template_links WHERE scope=? AND family<>? AND part=?",
                (scope, family, part),
            ).fetchall():
                previous = json.loads(raw)
                if not previous.keys() & entries.keys():
                    continue
                remaining = {k: v for k, v in previous.items() if k not in entries}
                if remaining:
                    db.execute(
                        "UPDATE template_links SET baseline=? WHERE scope=? AND family=? AND part=?",
                        (json.dumps(remaining, ensure_ascii=False), scope, other, part),
                    )
                else:
                    db.execute(
                        "DELETE FROM template_links WHERE scope=? AND family=? AND part=?",
                        (scope, other, part),
                    )
            db.execute(
                """INSERT OR REPLACE INTO template_links(scope,family,part,title,baseline,known)
                VALUES(?,?,?,?,?,?)""",
                (
                    scope,
                    family,
                    part,
                    tpl["name"],
                    json.dumps(baseline | entries, ensure_ascii=False),
                    known,
                ),
            )
        if pending:
            raise ValueError("模板条目已变化，请重新引用")


def describe(part, value):
    if value is None:
        return "无"
    if part in SCENES:
        return f"{rule_title(value)} · {action_text(value)}"
    if part == "behavior":
        action = {"enforce": "按处罚设置", "human": "转人工", "observe": "仅记录"}[
            value["behavior_action"]
        ]
        return f"{value['window']} 秒内 {value['flood']} 条，重复 {value['duplicate_limit']} 条，宵禁 {value['night'] or '关闭'}，{action}"
    return value


def compare(db, scope, catalog, cfg, *, details=False):
    """检查未被本群改写的条目。模板删除或条目消失时，保留此前的本群副本。"""
    saved = db.execute(
        "SELECT family,part,title,baseline,known FROM template_links WHERE scope=? ORDER BY rowid",
        (scope,),
    ).fetchall()
    if not saved:
        return []
    resolved = {tpl.get("family", key): (key, tpl) for key, tpl in catalog.items()}
    current = current_items(cfg)
    reports = {}
    available = {}
    for family, part, title, base, known in saved:
        version, tpl = resolved.get(family, (None, {}))
        if family not in reports:
            reports[family] = dict(
                family=family,
                template=version,
                name=tpl.get("name", title),
                total=0,
                local=0,
                updates=0,
                removed=0,
                fixed=[],
            )
            if details:
                reports[family]["rows"] = []
            available[family] = index(tpl)
        report = reports[family]
        baseline = json.loads(base)
        candidates = available[family][part]
        for identity, old in baseline.items():
            report["total"] += 1
            matches = current[part].get(identity, [])
            position, local = matches[0] if len(matches) == 1 else (None, None)
            ref, new = candidates.get(identity, (None, None))
            if part in SCENES and position is not None:
                report["fixed"].append([position, local != old])
            if local != old:
                status = "本群已改" if local is not None else "本群已移除或更改条件"
                report["local"] += 1
            elif new is None:
                report["removed"] += 1
                status = "模板已移除，本群保留"
            elif new != old:
                status = "可更新"
                report["updates"] += 1
            else:
                status = "一致"
            if details:
                report["rows"].append(
                    dict(
                        part=LABELS[part],
                        status=status,
                        ref=ref if status == "可更新" else None,
                        original=describe(part, old),
                        current=describe(part, local),
                        latest=describe(part, new),
                    )
                )
        seen = set(json.loads(known)) | baseline.keys() | current[part].keys()
        for identity in candidates:
            if identity in seen:
                continue
            ref, new = candidates[identity]
            report["updates"] += 1
            if details:
                report["rows"].append(
                    dict(
                        part=LABELS[part],
                        status="新增",
                        ref=ref,
                        original="无",
                        current="无",
                        latest=describe(part, new),
                    )
                )
    return list(reports.values())


def update_plan(db, scope, catalog, cfg, body):
    """返回可选的变更或生成本群草稿。始终重算差异，忽略客户端提供的规则正文。"""
    family = body.get("family")
    report = next(
        (
            r
            for r in compare(db, scope, catalog, cfg, details=True)
            if r["family"] == family
        ),
        None,
    )
    if not report:
        raise ValueError("本群没有此模板的引用记录")
    if "items" not in body:
        return report
    key = report["template"]
    if not key or key != body.get("template"):
        raise ValueError("模板已更改或删除，请重新预览")
    selected = body["items"]
    allowed = {row["ref"] for row in report["rows"] if row["ref"]}
    if (
        not isinstance(selected, list)
        or not selected
        or any(not isinstance(ref, str) or ref not in allowed for ref in selected)
        or len(set(selected)) != len(selected)
    ):
        raise ValueError("只能勾选未被本群改写的可更新项")
    current = current_items(cfg)
    patch = {}
    for part, available in index(catalog[key]).items():
        for identity, (ref, new) in available.items():
            if ref not in selected:
                continue
            if part == "public":
                patch["group_rules"] = new
            elif part == "behavior":
                patch.update(new)
            else:
                field = "fixed_rules" if part in SCENES else part
                rows = patch.setdefault(field, list(cfg[field]))
                if identity in current[part]:
                    rows[current[part][identity][0][0]] = new
                else:
                    rows.append(new)
    validate(cfg | patch)
    return dict(patch=patch, receipt={"template": key, "items": selected})
