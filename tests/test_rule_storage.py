"""直接验证规则函数和真实 SQLite 事务，不连接协议端或模型。"""

import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from astrbot_plugin_qgroup_manager import discipline, insights
from astrbot_plugin_qgroup_manager.community import Community, check, fallback, validate
from astrbot_plugin_qgroup_manager.fixed import TEMPLATES
from astrbot_plugin_qgroup_manager.monitor import ReminderLog
from astrbot_plugin_qgroup_manager.policy import resolve
from astrbot_plugin_qgroup_manager.review import hard_join, join_fallback, join_policy
from astrbot_plugin_qgroup_manager.rule_templates import Library, fixed, quote
from astrbot_plugin_qgroup_manager.semantics import Semantic

A = "10001:12345"
B = "10001:12346"
C = "10002:12347"
CONFIG = dict(enabled_groups=[A, B, C], emergency_stop=False, dry_run=False)
POLICY = resolve(CONFIG, 10001, 12345, "mute")


class Rules(unittest.TestCase):
    def test_content_and_behavior(self):
        cfg = validate(quote("general", ["message", "behavior"], A, {}, {})["patch"])
        offer = TEMPLATES["task_offer"][2]
        self.assertEqual(check(cfg, 10, offer, 8, "12:00", 4), "rule:1:deny")
        self.assertEqual(check(cfg, 10, offer, 1, "12:00", 4), "rule:1:deny")
        self.assertEqual(check(cfg, 10, "兼职刷单返佣", 1, "12:00"), "clear")
        self.assertEqual(
            check(cfg, 10, "加群：123456", 8, "12:00", 4).split(":")[-1], "human"
        )
        self.assertEqual(check(cfg, 10, "普通内容", 8, "12:00", 4), "flood")
        self.assertEqual(check(cfg, 10, "普通内容", 1, "12:00", 4), "repeated")
        self.assertEqual(
            check(cfg | {"exempt": ["10"]}, 10, offer, 8, "12:00"), "exempt"
        )

    def test_fallback(self):
        cfg = validate(
            dict(
                join_mode="rules",
                join_human=False,
                join_default="allow",
                message_human=False,
                message_default="ignore",
                review_group="12345",
            )
        )
        self.assertEqual(fallback(cfg, "message"), "ignore")
        self.assertEqual(join_fallback(cfg, "uncertain", False), "allow")
        self.assertEqual(join_fallback(cfg, "uncertain", True), "ignore")
        self.assertEqual(join_fallback(cfg, "failed", False), "ignore")
        self.assertEqual(
            join_fallback(cfg | {"join_default": "deny"}, "disabled", True), "deny"
        )
        self.assertEqual(
            join_fallback(cfg | {"join_mode": "manual"}, "disabled", False), "ignore"
        )

    def test_join_priority(self):
        cfg = validate(
            dict(
                join_mode="rules",
                join_block=["10"],
                join_attempts=2,
                join_allow=["ok"],
                leave_review=True,
            )
        )
        self.assertEqual(hard_join(cfg, 10, "ok", 1, False).decision, "reject")
        self.assertEqual(hard_join(cfg, 11, "ok", 2, False).decision, "pass")
        self.assertTrue(hard_join(cfg, 11, "ok", 3, False).blocked)
        self.assertTrue(hard_join(cfg, 11, "ok", 1, True).forced)
        self.assertTrue(
            hard_join(cfg | {"join_mode": "manual"}, 10, "ok", 1, False).blocked
        )
        self.assertNotEqual(join_policy(cfg), join_policy(cfg | {"join_block": []}))
        self.assertNotEqual(
            join_policy(cfg), join_policy(cfg | {"review_users": ["12345"]})
        )
        self.assertEqual(join_policy(cfg), join_policy(cfg | {"welcome": "欢迎"}))

    def test_receipts(self):
        from astrbot_plugin_qgroup_manager.mentions import parse
        from astrbot_plugin_qgroup_manager.routing import receipt

        for text in ("纠正误判 12345 0abd2456ef", "违规记录 12345 23456"):
            args = parse([("at", "10001"), ("text", text)], 10001, {})
            self.assertEqual(args, text.split())
            self.assertTrue(receipt(args))
            self.assertIsNone(parse([("text", text)], 10001, {}))

    def test_limits(self):
        for values in (
            dict(points_review=4),
            dict(points_hours=721),
            dict(points_behavior=0),
            dict(points_content=True),
            dict(review_reminder=15),
            dict(review_role_watch=1),
        ):
            with self.assertRaises(ValueError):
                validate(values)

    def test_usage_formats(self):
        self.assertEqual(insights.usage_total({"total": 8}), 8)
        self.assertEqual(insights.usage_total({"total_tokens": 13}), 13)
        self.assertIsNone(insights.usage_total(None))
        self.assertIsNone(insights.usage_total({"total": -1}))


class Storage(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "community.db"
        self.store = Community(self.path)
        self.library = Library(self.store)

    def reserve(self, cfg, reason="word", status="pending", approved=False):
        return self.store.reserve(A, 20, cfg, POLICY, reason, status, approved)

    def ticket(self, row):
        with self.store.db() as db:
            return db.execute(
                "SELECT ticket FROM violations WHERE rowid=?", (row,)
            ).fetchone()[0]

    def test_reminder_claim_checks_route_and_expiry(self):
        journal = ReminderLog(self.store)
        now = int(time.time())
        route = (10001, 12345, "task", "join", -23456, now + 90)
        with self.store.db() as db:
            db.execute("INSERT INTO routes VALUES(?,?,?,?,?,?)", route)
        self.assertEqual(journal.due(now), [route])
        self.assertFalse(journal.claim(*route, now + 90))
        self.assertFalse(journal.claim(*route[:4], -23457, now + 90, now))
        self.assertFalse(journal.claim(*route[:3], "risk", *route[4:], now))
        self.assertTrue(journal.claim(*route, now))
        self.assertFalse(journal.claim(*route, now))
        self.assertEqual(ReminderLog(self.store).due(now), [])
        with self.store.db() as db:
            self.assertEqual(db.execute("SELECT * FROM routes").fetchone(), route)

    def test_role_cooldown_is_per_scope(self):
        journal = ReminderLog(self.store)
        now = int(time.time())
        self.assertFalse(journal.record_role(A, "offline", now))
        self.assertFalse(journal.record_role(A, "owner", now))
        self.assertFalse(journal.record_role(A, "member", now, can_send=False))
        self.assertTrue(journal.record_role(A, "member", now + 1))
        self.assertFalse(journal.record_role(A, "member", now + 60))
        self.assertTrue(journal.record_role(B, "member", now + 60))
        self.assertTrue(journal.record_role(A, "member", now + 3601))
        self.assertFalse(journal.record_role(A, "admin", now + 3602))
        self.assertTrue(journal.record_role(A, "member", now + 3603))

    def test_warning_cooldown_is_never_a_punishment(self):
        cfg = validate(dict(repeat=2))
        self.reserve(cfg, status="warning")
        self.reserve(cfg, status="warning_cooldown")
        self.assertEqual(self.reserve(cfg, status="warning").count, 3)
        plan = self.reserve(cfg | {"punish": True})
        self.assertEqual((plan.result, plan.count), ("counting", 1))

    def test_old_database_preserves_rows_without_points(self):
        path = self.path.with_name("old.db")
        with sqlite3.connect(path) as db:
            db.execute(
                "CREATE TABLE violations(scope TEXT,uid INTEGER,t INTEGER,reason TEXT,result TEXT)"
            )
            db.executemany(
                "INSERT INTO violations VALUES(?,?,?,'word',?)",
                [
                    (A, 20, int(time.time()), r)
                    for r in (
                        "observed",
                        "simulated",
                        "protected",
                        "tripped",
                        "paused",
                        "limited",
                        "recall_success",
                        "recall_unknown",
                        "blocked",
                    )
                ],
            )
        db.close()
        Community(path)
        store = Community(path)
        copies = list(path.parent.glob("old.db.bak-before-0.12.0-*"))
        self.assertEqual(len(copies), 1)
        saved = sqlite3.connect(copies[0])
        try:
            self.assertEqual(
                len(saved.execute("PRAGMA table_info(violations)").fetchall()), 5
            )
            self.assertEqual(
                saved.execute("SELECT count(*) FROM violations").fetchone()[0], 9
            )
        finally:
            saved.close()
        cfg = validate(dict(repeat=2, punish=True))
        with store.db() as db:
            self.assertEqual(
                db.execute(
                    "SELECT count(*),sum(points),count(ticket) FROM violations"
                ).fetchone(),
                (9, 0, 0),
            )
        plan = store.reserve(A, 20, cfg, POLICY, "word", "pending")
        self.assertEqual((plan.result, plan.count), ("counting", 1))
        self.assertEqual(
            store.reserve(A, 20, cfg, POLICY, "word", "pending").result, "pending"
        )

    def test_points_and_human_review(self):
        cfg = validate(dict(points_enabled=True, punish=True, review_group="34567"))
        self.store.save(A, 0, cfg)
        first = self.reserve(cfg)
        self.assertEqual((first.result, first.score), ("counting", 2))
        second = self.reserve(cfg)
        self.assertEqual((second.result, second.score), ("pending", 4))
        self.assertEqual(self.reserve(cfg).result, "limited")
        with self.store.db() as db:
            db.execute(
                "UPDATE violations SET result='success',t=t-62 WHERE rowid=?",
                (second.row,),
            )
        review = self.reserve(cfg)
        self.assertEqual((review.result, review.score), ("review", 6))
        self.assertIsNone(self.ticket(review.row))
        self.assertEqual(self.reserve(cfg).result, "limited")
        self.assertEqual(self.reserve(cfg, approved=True).score, 6)
        with self.store.db() as db:
            self.assertEqual(discipline.total(db, A, 20, cfg, int(time.time())), 6)

    def test_hold_and_expiry(self):
        cfg = validate(
            dict(
                points_enabled=True,
                points_hours=1,
                points_mute=2,
                points_review=3,
                review_mode="none",
            )
        )
        self.assertEqual(self.reserve(cfg, "night", "warning").score, 1)
        self.assertEqual(self.reserve(cfg, status="warning").result, "held")
        with self.store.db() as db:
            self.assertEqual(discipline.total(db, A, 20, cfg, int(time.time())), 1)
            db.execute("UPDATE violations SET t=t-3601")
        self.assertEqual(self.reserve(cfg, status="warning").score, 2)

    def test_correction_is_scoped_and_idempotent(self):
        cfg = validate(dict(points_enabled=True, punish=True))
        self.store.save(A, 0, cfg)
        ticket = self.ticket(self.reserve(cfg).row)
        with self.assertRaises(ValueError):
            discipline.correct(self.store, B, ticket, 30)
        with self.assertRaises(ValueError):
            discipline.correct(self.store, A, ticket, 20)
        self.assertEqual(discipline.correct(self.store, A, ticket, 30), (20, 0))
        with self.assertRaises(ValueError):
            discipline.correct(self.store, A, ticket, 31)
        plan = self.reserve(cfg)
        self.assertEqual((plan.result, plan.count, plan.score), ("counting", 1, 2))
        self.assertIn("已纠正", discipline.history(self.store, A, 20))
        self.assertEqual(insights.report(self.store, [A], 1)["summary"]["corrected"], 1)

    def test_correction_keeps_rate_limit(self):
        cfg = validate(dict(escalate=True, punish=True))
        plan = self.reserve(cfg)
        with self.store.db() as db:
            db.execute(
                "UPDATE violations SET result='success' WHERE rowid=?", (plan.row,)
            )
        discipline.correct(self.store, A, self.ticket(plan.row), 30)
        second = self.reserve(cfg)
        self.assertEqual((second.result, second.seconds), ("limited", cfg["seconds"]))
        self.assertEqual(insights.report(self.store, [A], 1)["summary"]["penalties"], 0)

    def test_join_read_has_no_side_effect(self):
        self.assertEqual(self.store.join_facts(A, 20), (0, None, 0))
        first = self.store.join_facts(A, 20, record=True)
        self.assertEqual(first, self.store.join_facts(A, 20))
        self.assertNotEqual(first[1], self.store.join_facts(A, 20, record=True)[1])
        with self.store.db() as db:
            db.execute("INSERT INTO departed VALUES(?,?)", (A, 20))
            db.execute("UPDATE attempts SET t=t-86401")
        self.assertEqual(self.store.join_facts(A, 20), (0, None, 1))
        self.assertEqual(self.store.join_facts(B, 20), (0, None, 0))

    def test_standalone_template_versions_are_isolated_from_groups(self):
        values = dict(
            group_rules="友善交流",
            fixed_rules=fixed("message", "human", "invite"),
            words=["广告"],
            llm_rules=["允许：正常提问"],
            night="23:00-06:00",
        )
        request = dict(name="独立模板", values=values)
        first = self.library.save(request)["template"]
        self.assertEqual(self.store.current("*"), (0, {}))
        self.assertEqual(self.store.current(A), (0, {}))
        self.assertEqual(
            self.library.catalog()[first]["behavior"]["night"], values["night"]
        )
        params = dict(
            template=first,
            parts=["public", "message", "words"],
            shared_rev=0,
            targets={A: 0, B: 0},
            confirmed=True,
        )
        self.library.batch(params, [A, B], commit=True)
        self.assertEqual(self.store.config(A)["group_rules"], "友善交流")
        preview = params | {"targets": {A: 1, B: 1}, "parts": ["llm_rules"]}
        self.assertEqual(self.library.batch(preview, [A, B])["changed"], 2)
        updated = self.library.save(
            request | {"template": first, "values": {"group_rules": "新版"}}
        )
        second = updated["template"]
        self.assertNotIn(first, updated["rule_templates"])
        self.assertEqual(self.library.catalog()[second]["public"], "新版")
        with self.assertRaises(ValueError):
            self.library.batch(preview, [A, B], commit=True)
        with self.assertRaises(ValueError):
            self.library.save(request | {"template": first})
        with self.assertRaises(ValueError):
            self.library.remove(first)
        self.library.remove(second)
        for scope in (A, B):
            self.assertEqual(self.store.current(scope)[0], 1)
            self.assertEqual(self.store.config(scope)["group_rules"], "友善交流")
            self.assertFalse(self.store.config(scope)["llm_rules"])
            self.assertEqual(
                self.store.config(scope)["fixed_rules"], values["fixed_rules"]
            )

    def test_template_preview_merges_repeated_model_conditions_once(self):
        key = self.library.save(
            dict(
                name="讨论组",
                values={"llm_rules": ["允许：日常讨论", "拒绝: 日常讨论"]},
            )
        )["template"]
        result = self.library.preview(
            A, dict(template=key, parts=["llm_rules"], rev=0, shared_rev=0, values={})
        )
        self.assertEqual(result["patch"]["llm_rules"], ["允许：日常讨论"])
        self.assertEqual(result["added"], 1)
        self.assertTrue(result["skipped"])
        self.assertEqual(self.store.current(A), (0, {}))

    def test_template_fields_names_and_limits(self):
        values = dict(group_rules="欢迎")
        for invalid in (
            {},
            [],
            {"fixed_rules": [{}]},
            {"words": [""]},
            {"llm_rules": ["不合格式"]},
            *[
                values | {k: v}
                for k, v in dict(
                    review_group="12345",
                    review_users=["12345"],
                    debug_mode=True,
                    punish=True,
                    join_allow=["答案"],
                    welcome="仅限本群",
                    stats=True,
                ).items()
            ],
        ):
            with self.assertRaises(ValueError):
                self.library.save(dict(name="不能保存", values=invalid))
        for invalid in (
            dict(name="通用交流群"),
            dict(name="防赌博与违法引流"),
            dict(template="general"),
            dict(template="anti_lure"),
            dict(template=[]),
        ):
            with self.assertRaises(ValueError):
                self.library.save(dict(name="规则", values=values) | invalid)
        self.assertEqual(set(self.library.catalog()), {"general", "anti_lure"})
        for i in range(30):
            key = self.library.save(dict(name=f"群规{i}", values=values))["template"]
        with self.assertRaises(ValueError):
            self.library.save(dict(name="额外模板", values=values))
        with self.assertRaises(ValueError):
            self.library.save(dict(name="群规1", values=values, template=key))
        self.library.save(dict(name="改名", values=values, template=key))
        self.assertEqual(len(self.library.catalog()), 32)
        with self.assertRaises(ValueError):
            self.library.remove("anti_lure")

    def test_library_is_an_independent_copy(self):
        self.store.save(
            A,
            0,
            dict(
                group_rules="公开准则",
                review_users=["98765"],
                review_group="67890",
                welcome="本群欢迎语",
                exempt=["55555"],
                join_block=["66666"],
                join_allow=["第三个答案"],
                recall=True,
                punish=True,
                points_enabled=True,
                join_mode="rules",
                words=["旧词"],
                fixed_rules=fixed("message", "deny", "task_offer"),
                review_role_watch=True,
                review_reminder=3,
            ),
        )
        params = dict(name="项目组", rev=1, shared_rev=0)
        key = self.library.create(A, params)["template"]
        with self.assertRaises(ValueError):
            self.library.create(A, params)
        with self.assertRaises(ValueError):
            self.library.create(A, params | {"name": "新版本", "rev": 0})
        self.store.save(A, 1, dict(group_rules="另一套群规"))
        tpl = self.library.catalog()[key]
        self.assertFalse(
            set(tpl)
            & {
                "review_users",
                "review_group",
                "welcome",
                "exempt",
                "join_allow",
                "join_block",
                "recall",
                "punish",
                "points_enabled",
                "join_mode",
                "review_role_watch",
                "review_reminder",
            }
        )
        self.assertEqual(tpl["public"], "公开准则")
        self.store.save(
            B, 0, dict(welcome="独立文案", review_group="99999", words=["现有词"])
        )
        body = dict(
            template=key,
            targets={B: 1, C: 0},
            parts=["public", "words", "message"],
            shared_rev=0,
            confirmed=True,
        )
        self.assertEqual(self.library.batch(body, [B, C])["changed"], 2)
        self.assertEqual(self.store.current(C), (0, {}))
        self.assertEqual(self.library.batch(body, [B, C], commit=True)["changed"], 2)
        self.assertEqual(self.store.config(B)["welcome"], "独立文案")
        self.assertEqual(self.store.config(B)["review_group"], "99999")
        self.assertEqual(self.store.config(B)["words"], ["现有词", "旧词"])
        self.assertFalse(self.store.config(C)["punish"])
        self.assertEqual(self.store.current(B)[0], 2)
        self.assertEqual(
            self.store.snapshot([B])[B]["history"][1][1]["words"], ["现有词"]
        )
        self.assertEqual(
            self.library.batch(body | {"targets": {B: 2, C: 1}}, [B, C], commit=True)[
                "changed"
            ],
            0,
        )
        self.assertEqual(self.store.current(B)[0], 2)
        self.library.remove(key)
        self.assertNotIn(key, self.library.catalog())
        self.assertEqual(self.store.config(C)["group_rules"], "公开准则")
        with self.assertRaises(ValueError):
            self.library.remove("general")

    def test_batch_rejects_stale_or_forbidden_targets(self):
        self.store.save(C, 0, dict(flood=4))
        body = dict(
            template="general",
            targets={A: 0, B: 0, C: 0},
            shared_rev=0,
            parts=["message"],
            confirmed=True,
        )
        for override in (
            {},
            {"targets": {A: 0, "*": 0}},
            {"targets": {A: 0, "10009:10000": 0}},
            {"shared_rev": 1},
            {"confirmed": False},
            {"parts": ["review_group"]},
        ):
            with self.assertRaises(ValueError):
                self.library.batch(body | override, [A, B, C], commit=True)
            self.assertEqual(self.store.current(A), (0, {}))
            self.assertEqual(self.store.current(B), (0, {}))
        self.assertEqual(self.store.current(C), (1, dict(flood=4)))

    def test_batch_capacity_is_atomic(self):
        rows = fixed(
            "message", "deny", *(f"规则{i}" for i in range(48)), mode="contains"
        )
        self.store.save(C, 0, dict(fixed_rules=rows))
        body = dict(
            template="general",
            targets={A: 0, C: 1},
            shared_rev=0,
            parts=["message"],
            confirmed=True,
        )
        with self.assertRaises(ValueError):
            self.library.batch(body, [A, C], commit=True)
        self.assertEqual(self.store.current(A), (0, {}))
        self.assertEqual(self.store.current(C)[0], 1)

    def test_inherited_threshold_cannot_break_a_group(self):
        self.store.save("*", 0, dict(points_review=12))
        self.store.save(A, 0, dict(points_mute=8))
        with self.assertRaises(ValueError):
            self.store.save("*", 1, dict(points_review=6))
        self.assertEqual(self.store.current("*")[0], 1)
        self.assertEqual(self.store.config(A)["points_review"], 12)
        for key, value in (("review_reminder", 2), ("review_role_watch", True)):
            with self.assertRaises(ValueError):
                self.store.save("*", 1, {key: value})

    def test_insights_scope_usage_and_privacy(self):
        cfg = validate(dict(message_model=True, llm_rules=["拒绝：引流"], llm_all=True))
        config = CONFIG | dict(semantic_groups=[A], fallback_provider="configured")
        Semantic(self.store, None, config)
        for scope in (A, A, B):
            insights.record(
                self.store,
                config,
                scope,
                "message",
                "群内违禁词",
                "deny",
                cfg=cfg,
                text="不可存储的原文",
            )
        insights.record(self.store, config, A, "message", "LLM 规则 1", "deny")
        with self.store.db() as db:
            self.assertNotIn(
                "不可存储", str(db.execute("SELECT * FROM rule_daily").fetchall())
            )
            db.executemany(
                """INSERT INTO model_calls(scope,day,actor,t,purpose,result,tokens)
                VALUES(?,date('now','+8 hours'),0,0,'message','allow',?)""",
                [(A, 42), (A, None), (B, 99)],
            )
        report = insights.report(self.store, [A], 7)
        self.assertEqual(
            report["summary"],
            dict(
                hits=3,
                bypassed=2,
                calls=2,
                tokens=42,
                missing=1,
                corrected=0,
                penalties=0,
            ),
        )
        self.assertEqual(insights.report(self.store, [B], 1)["summary"]["bypassed"], 0)
        self.assertEqual(
            insights.report(self.store, [A, B], 30)["summary"]["tokens"], 141
        )
        with self.assertRaises(ValueError):
            insights.report(self.store, [A], True)
