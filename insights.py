"""按北京时间汇总规则命中。只保存规则类别和编号，不保存消息、申请回答或模型原文。"""

import logging
import sqlite3
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone

from .discipline import BEHAVIOR
from .fixed import TEMPLATES
from .policy import resolve

TZ = timezone(timedelta(hours=8))
log = logging.getLogger(__name__)


def migrate(db):
    db.execute("""CREATE TABLE IF NOT EXISTS rule_daily(
        scope TEXT,day TEXT,scene TEXT,layer TEXT,label TEXT,action TEXT,
        hits INTEGER NOT NULL,bypassed INTEGER NOT NULL,
        PRIMARY KEY(scope,day,scene,layer,label,action))""")


def usage_total(usage):
    """AstrBot TokenUsage.total 与部分适配器的 total_tokens。缺失不估算。"""
    for key in ("total", "total_tokens"):
        value = (
            usage.get(key) if isinstance(usage, Mapping) else getattr(usage, key, None)
        )
        if type(value) is int and 0 <= value < 2**63:
            return value
    return None


def fixed_label(cfg, index):
    row = cfg["fixed_rules"][index - 1]
    if row["mode"] == "template":
        name = TEMPLATES[row["value"]][0]
    else:
        name = "精确匹配" if row["mode"] == "exact" else "包含文字"
    return f"固定规则 {index} · {name}"


def message_label(cfg, reason):
    if reason.startswith("rule:"):
        _, index, action = reason.split(":")
        return fixed_label(cfg, int(index)), action
    if reason in BEHAVIOR:
        return BEHAVIOR[reason], cfg["behavior_action"]
    return {
        "builtin": ("内置广告词", "deny"),
        "word": ("群内违禁词", "deny"),
        "exempt": ("免检名单", "allow"),
    }[reason]


def candidate_skipped(config, scope, cfg, scene, text):
    """符合预筛和模型配置的候选量，不推测额度、并发冷却或实际节省的 Token。"""
    from .semantics import candidate, daily_budget, excerpt

    rules = cfg["llm_rules" if scene == "message" else scene + "_llm_rules"]
    budget = daily_budget(config, cfg)
    provider = config.get("fallback_provider")
    return bool(
        cfg[scene + "_model"]
        and rules
        and scope in config.get("semantic_groups", [])
        and isinstance(provider, str)
        and provider.strip()
        and type(budget) is int
        and budget > 0
        and (scene != "message" or candidate(config, scope, text, cfg["llm_all"]))
        and text.strip()
        and excerpt(text)
        and all(excerpt(rule) for rule in rules)
    )


def record(store, config, scope, scene, label, action, *, cfg=None, text=""):
    if scene not in ("message", "join", "title", "card", "appeal"):
        return
    op = {"message": "mute", "appeal": "mute", "title": "ask_title"}.get(scene, scene)
    policy = resolve(config, *scope.split(":"), op)
    if not policy.enabled or policy.simulate:
        return
    layer = "fixed" if cfg is not None else "llm"
    skipped = int(
        cfg is not None and candidate_skipped(config, scope, cfg, scene, text)
    )
    today = str(datetime.now(TZ).date())
    try:
        with store.db() as db:
            db.execute(
                """INSERT INTO rule_daily VALUES(?,?,?,?,?,?,1,?)
                ON CONFLICT(scope,day,scene,layer,label,action)
                DO UPDATE SET hits=hits+1,bypassed=bypassed+excluded.bypassed""",
                (scope, today, scene, layer, label, action, skipped),
            )
    except sqlite3.Error as exc:
        # 统计失败不改变规则判定。
        log.warning("群规则汇总写入失败 %s", type(exc).__name__)


def report(store, scopes, days):
    if type(days) is not int or days not in (1, 7, 30):
        raise ValueError("请选择今天、近 7 天或近 30 天")
    today = datetime.now(TZ).date()
    start = today - timedelta(days=days - 1)
    since = int(datetime.combine(start, datetime.min.time(), tzinfo=TZ).timestamp())
    summary = dict(
        hits=0, bypassed=0, calls=0, tokens=0, missing=0, corrected=0, penalties=0
    )
    rules, calls = [], []
    with store.db() as db:
        db.execute("BEGIN")
        has_model = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='model_calls'"
        ).fetchone()
        for scope in scopes:
            period = (scope, str(start), str(today))
            for row in db.execute(
                """SELECT scene,layer,label,action,sum(hits),sum(bypassed)
                FROM rule_daily WHERE scope=? AND day BETWEEN ? AND ?
                GROUP BY scene,layer,label,action""",
                period,
            ):
                rules.append((scope, *row))
                summary["hits"] += row[4]
                summary["bypassed"] += row[5]
            penalties, corrected = db.execute(
                """SELECT count(*) FILTER(WHERE result='success' AND corrected_at IS NULL),
                count(*) FILTER(WHERE corrected_at IS NOT NULL)
                FROM violations WHERE scope=? AND t>=?""",
                (scope, since),
            ).fetchone()
            summary["penalties"] += penalties
            summary["corrected"] += corrected
            if not has_model:
                continue
            for row in db.execute(
                """SELECT purpose,count(*),coalesce(sum(tokens),0),
                count(*) FILTER(WHERE tokens IS NULL OR tokens=0),
                count(*) FILTER(WHERE result IN ('failed','invalid','pending'))
                FROM model_calls WHERE scope=? AND day BETWEEN ? AND ? GROUP BY purpose""",
                period,
            ):
                calls.append((scope, *row))
                summary["calls"] += row[1]
                summary["tokens"] += row[2]
                summary["missing"] += row[3]
    rules.sort(key=lambda r: (-r[5], r[0], r[3]))
    calls.sort(key=lambda r: (-r[2], r[0], r[1]))
    return dict(
        summary=summary, rules=rules, calls=calls, start=str(start), end=str(today)
    )
