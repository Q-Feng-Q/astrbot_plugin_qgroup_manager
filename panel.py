import asyncio
import base64
import sqlite3
from contextlib import closing

from .community import DEFAULT, check, validate
from .review import classify


class Panel:
    def __init__(self, plugin):
        self.plugin = plugin
        self.group_names = {}

    def state(self):
        p = self.plugin
        p.review.expire()
        groups = p.store.snapshot(p.config.get("enabled_groups", []))
        with closing(sqlite3.connect(p.manager.path)) as db:
            for scope, item in groups.items():
                if scope == "*":
                    continue
                ids = scope.split(":")
                item["name"] = self.group_names.get(scope, "")
                item["audit"] = db.execute(
                    """SELECT created,actor,target,operation,rule_id,result
                    FROM audit WHERE bot=? AND gid=? ORDER BY id DESC LIMIT 50""",
                    ids,
                ).fetchall()
                item["usage"] = db.execute(
                    """SELECT hit_layer,count(*) FROM audit WHERE bot=? AND gid=?
                    AND result NOT IN ('pending','fallback') GROUP BY hit_layer""",
                    ids,
                ).fetchall()
                with p.store.db() as community:
                    item["today_rules"] = community.execute(
                        """SELECT count(*) FROM violations WHERE scope=? AND t>=
                        strftime('%s','now','+8 hours','start of day','-8 hours')""",
                        (scope,),
                    ).fetchone()[0]
                    if hasattr(p, "semantic"):
                        item["models"] = community.execute(
                            """SELECT day,purpose,count(*),sum(tokens)
                            FROM model_calls WHERE scope=? GROUP BY day,purpose ORDER BY day DESC LIMIT 30""",
                            (scope,),
                        ).fetchall()
        return dict(
            groups=groups,
            defaults=DEFAULT,
            stop=p.config.get("emergency_stop", True),
            simulate=p.config.get("dry_run", True),
        )

    async def action(self, body):
        p = self.plugin
        scope = body["scope"]
        if scope != "*" and scope not in p.config.get("enabled_groups", []):
            raise ValueError("群不在管理范围")
        action = body["action"]
        if action == "dashboard":
            from .dashboard import picture, snapshot, summary

            if scope == "*" or not p.store.config(scope)["stats"]:
                raise ValueError("请先为本群开启发言统计")
            data = await asyncio.to_thread(
                snapshot, p.store, scope, body.get("days", 7)
            )
            try:
                png = base64.b64encode(await asyncio.to_thread(picture, data)).decode(
                    "ascii"
                )
            except (ImportError, OSError):
                png = ""
            return dict(png=png, text=summary(data))
        if action == "sync":
            from .onebot import OneBot

            for bot in {k[0] for k in p.activities.calls}:
                call = next(c for (b, _), c in p.activities.calls.items() if b == bot)
                groups = await OneBot(call, 0).call_private("get_group_list")
                for row in groups:
                    k = f"{bot}:{row['group_id']}"
                    if k in p.config.get("enabled_groups", []):
                        self.group_names[k] = row["group_name"]
        elif action == "save":
            p.store.save(scope, body["rev"], body["values"])
        elif action == "test":
            cfg = validate(body["values"])
            return dict(
                rule=check(
                    cfg, body["actor"], body["text"], int(body["count"]), body["clock"]
                ),
                join=classify(cfg, body["text"]),
            )
        else:
            raise ValueError("未知请求")
        return self.state()
