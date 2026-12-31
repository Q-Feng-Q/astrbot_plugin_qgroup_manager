"""统计的真实 SQLite、Pillow 和本地面板测试。无网络或协议适配器。"""

import base64
import io
import sqlite3
import sys
import tempfile
import time
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from astrbot_plugin_qgroup_manager import dashboard, stats_image
from astrbot_plugin_qgroup_manager.community import Community, validate
from astrbot_plugin_qgroup_manager.delivery import PLUGIN_LABEL, tagged_params
from astrbot_plugin_qgroup_manager.manager import Manager
from astrbot_plugin_qgroup_manager.mentions import parse
from astrbot_plugin_qgroup_manager.panel import Panel
from astrbot_plugin_qgroup_manager.review import Review
from astrbot_plugin_qgroup_manager.stats_periods import (
    TZ,
    local_time,
    parse_period,
    period_for,
)
from astrbot_plugin_qgroup_manager.stats_service import (
    Preview,
    image_message,
    member_names,
    speaker_name,
)

A, B, C = "10001:12345", "10002:23456", "10002:12345"
NOW = datetime(2026, 1, 1, 9, 15, tzinfo=TZ)
UID = 71201


class Calendar(unittest.TestCase):
    def test_calendar_week_and_rolling_ranges_are_distinct(self):
        for word, first, last in (
            ("本周", "2025-12-29", "2026-01-01"),
            ("上周榜", "2025-12-22", "2025-12-28"),
            ("上个月", "2025-12-01", "2025-12-31"),
            ("去年", "2025-01-01", "2025-12-31"),
            ("昨天", "2025-12-31", "2025-12-31"),
            ("年", "2026-01-01", "2026-01-01"),
            ("近 7 天", "2025-12-26", "2026-01-01"),
            ("30天", "2025-12-03", "2026-01-01"),
            ("2024-02-29", "2024-02-29", "2024-02-29"),
        ):
            with self.subTest(word):
                span = parse_period(word, NOW)
                self.assertEqual((str(span.start), str(span.end)), (first, last))
        self.assertEqual(parse_period("", NOW).key, "总")
        self.assertEqual(parse_period("本月榜图片", NOW).key, "月")

    def test_leap_year_and_navigation(self):
        for key, anchor in (
            ("月", "2024-03-31"),
            ("年", "2024-02-29"),
            ("周", "2025-12-31"),
            ("日", "2024-03-01"),
            ("7天", "2025-10-20"),
            ("30天", "2025-02-01"),
        ):
            with self.subTest(key):
                span = period_for(key, anchor, NOW)
                before = period_for(key, span.previous, NOW)
                self.assertEqual(before.end + timedelta(days=1), span.start)
                self.assertEqual(period_for(key, before.following, NOW), span)
                self.assertFalse(period_for(key, now=NOW).following)
        self.assertEqual(period_for("月", "2024-02-08", NOW).end, date(2024, 2, 29))
        self.assertEqual(period_for("月", "2025-02-23", NOW).end, date(2025, 2, 28))
        self.assertFalse(period_for("年", "1970-01-01", NOW).previous)

    def test_beijing_and_dates(self):
        self.assertEqual(
            local_time(datetime(2025, 12, 31, 16, tzinfo=timezone.utc)).date(),
            NOW.date(),
        )
        self.assertEqual(
            local_time(datetime(2025, 12, 31, 15, 59, tzinfo=timezone.utc)).date(),
            date(2025, 12, 31),
        )
        for key, anchor in (
            ("总", "2025-03-02"),
            ("周", 123),
            ("日", "2025-02-29"),
            ("年", "1968-11-23"),
            ("月", "2026-01-02"),
            ("8天", None),
            ("日", "20260101"),
        ):
            with self.assertRaises(ValueError):
                period_for(key, anchor, NOW)
        with self.assertRaises(ValueError):
            parse_period("删除数据", NOW)

    def test_at_commands(self):
        def read(text):
            return parse([("at", "10001"), ("text", text)], 10001, {})

        for text, expected in (
            ("开启群聊统计", ["开启群聊统计"]),
            ("群聊统计关闭", ["群聊统计", "关闭"]),
            ("群统计 月", ["群统计", "月"]),
            ("群聊统计本周", ["群聊统计", "本周"]),
            ("群统计近30天", ["群统计", "近30天"]),
            ("群聊统计", ["群聊统计"]),
            ("发送群聊统计", ["发送群聊统计"]),
            ("发送群聊统计 本月", ["发送群聊统计", "本月"]),
            ("发送群聊统计上周", ["发送群聊统计", "上周"]),
            ("发送群聊统计图周榜", ["发送群聊统计图", "周榜"]),
            ("群聊统计图", ["群聊统计图"]),
            ("发统计图今天", ["发统计图", "今天"]),
            ("群聊统计图片", ["群聊统计", "图片"]),
            ("发送群聊统计关闭", None),
            ("发送群聊统计怎么用", None),
            ("/发送群聊统计", None),
            ("群聊统计怎么用", None),
            ("/群聊统计", None),
        ):
            self.assertEqual(read(text), expected)
        self.assertIsNone(parse([("text", "开启群聊统计")], 10001, {}))
        self.assertIsNone(parse([("text", "发送群聊统计")], 10001, {}))
        self.assertIsNone(parse([("at", "10002"), ("text", "群统计")], 10001, {}))

    def test_display_names_are_same_group_and_actor_only(self):
        source = {"user_id": UID, "nickname": "昵称", "card": "名片\n[CQ:test]"}
        self.assertEqual(speaker_name({"sender": source}, UID, None), "名片［CQ:test］")
        self.assertEqual(speaker_name({"sender": source}, UID + 1, None), "")
        self.assertEqual(
            speaker_name({}, UID, SimpleNamespace(user_id=str(UID), nickname="七")),
            "七",
        )
        rows = [
            source,
            dict(source, group_id=999, user_id=71202),
            dict(source, user_id="非数字"),
            dict(source, user_id=71203, card=""),
            None,
        ]
        self.assertEqual(
            member_names(rows, 12345), {str(UID): "名片［CQ:test］", "71203": "昵称"}
        )


class Statistics(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.cfg = dict(enabled_groups=[A, B], emergency_stop=False, dry_run=False)
        self.store = Community(root / "records.db")
        self.manager = Manager(root / "audit.db")
        self.plugin = SimpleNamespace(
            config=self.cfg,
            store=self.store,
            manager=self.manager,
            review=Review(self.store, self.manager, self.cfg),
        )
        self.panel = Panel(self.plugin)
        self.service = self.panel.statistics

    def fill(self):
        self.store.save(A, 0, {"stats": True})
        self.store.save(C, 0, {"stats": True})
        with self.store.db() as db:
            db.executemany(
                "INSERT INTO daily VALUES(?,?,?,?)",
                [
                    (A, "2023-10-01", UID + 3, 9),
                    (A, "2025-12-28", UID, 4),
                    (A, "2025-12-29", UID, 2),
                    (A, "2025-12-31", UID + 1, 5),
                    (A, "2026-01-01", UID, 3),
                    (A, "2026-01-01", UID + 2, 1),
                    (A, "2026-01-02", UID, 200),
                    (B, "2026-01-01", UID, 500),
                    (C, "2026-01-01", UID, 91),
                ],
            )

    def test_dedupe_daily_and_hourly_in_one_transaction(self):
        cfg = validate({"stats": True})
        moment = datetime(2025, 12, 31, 17, 5, tzinfo=timezone.utc)
        obs = self.store.observe
        self.assertEqual(obs(A, UID, "one", "文本", cfg, moment)[1], 1)
        self.assertEqual(obs(A, UID, "one", "文本", cfg, moment), ("duplicate", 0))
        self.assertEqual(obs(B, UID, "one", "", cfg, moment)[1], 1)
        self.assertEqual(obs(A, UID, "two", "", cfg, NOW)[1], 2)
        self.assertEqual(obs(A, UID, "three", "", validate({}), NOW)[1], 0)
        data = dashboard.snapshot(self.store, A, "日", NOW)
        self.assertEqual((data["total"], data["active"]), (2, 1))
        self.assertEqual(data["trend"]["values"], [0, 1, 0, 0, 0, 0, 0, 0, 0, 1])
        self.assertEqual(data["trend"]["labels"][-1], "09:00")
        with self.store.db() as db:
            self.assertEqual(
                [r[1] for r in db.execute("PRAGMA table_info(speech_hours)")],
                ["scope", "day", "hour", "n"],
            )
            db.execute("DROP TABLE speech_hours")
        with self.assertRaises(sqlite3.OperationalError):
            obs(A, UID, "four", "", cfg, NOW)
        reopened = Community(self.store.path)
        self.assertEqual(reopened.observe(A, UID, "four", "", cfg, NOW)[1], 3)
        # 旧日汇总存在，部分小时记录缺失，不能伪造全天趋势。
        old = dashboard.snapshot(reopened, A, "日", NOW)
        self.assertFalse(old["trend"]["complete"])
        self.assertFalse(old["trend"]["values"])

    def test_rank_tie_total_and_daily_dates(self):
        self.fill()
        data = dashboard.snapshot(self.store, A, "周", NOW)
        self.assertEqual(data["total"], 11)
        self.assertEqual(data["active"], 3)
        self.assertEqual(data["top"], [(UID, 5), (UID + 1, 5), (UID + 2, 1)])
        self.assertEqual([r["rank"] for r in data["members"]], [1, 2, 3])
        self.assertEqual(data["members"][1]["last"], "2025-12-31")
        self.assertEqual(data["members"][0]["percent"], "45.5%")
        self.assertEqual(data["trend"]["values"], [2, 0, 5, 4])
        self.assertEqual(
            self.store.report(A, UID, "周", True, NOW), "周榜第1名，发言5次"
        )
        self.assertIn("71202 · 5次", self.store.report(A, UID, "昨日", False, NOW))
        self.assertEqual(dashboard.snapshot(self.store, A, 7, NOW)["total"], 15)
        self.assertEqual(dashboard.snapshot(self.store, A, "年", NOW)["total"], 4)
        entire = dashboard.snapshot(self.store, A, "总", NOW)
        self.assertEqual(entire["start"], "2023-10-01")
        self.assertEqual(entire["trend"]["unit"], "年")
        self.assertEqual(entire["trend"]["values"], [9, 0, 11, 4])
        self.assertEqual(entire["total"], 24)
        last_year = dashboard.snapshot(self.store, A, parse_period("去年", NOW), NOW)
        self.assertEqual(last_year["trend"]["labels"][-1], "2025-12")
        self.assertEqual(last_year["trend"]["values"], [0] * 11 + [11])

    def test_aggregate_scopes_do_not_mix_bots(self):
        self.fill()
        groups = dashboard.group_stats(self.store, [A, B, C], parse_period("周", NOW))
        self.assertEqual(
            groups[A], dict(total=11, active=3, spark=[0, 0, 4, 2, 0, 5, 4])
        )
        self.assertNotIn(B, groups)
        self.assertEqual(groups[C]["total"], 91)
        self.cfg.update(enabled_groups=[A, B, C], auto_groups=[A])
        self.assertIn("冲突", self.service.blocked(A))

    def test_group_setting_toggles_only_local_switch_and_checks_permission(self):
        self.store.save("*", 0, dict(stats=False, period="周"))
        self.store.save(A, 0, dict(group_rules="保留群规", report_image=True))
        switch = self.service.toggle
        for rank in (0, 1):
            switch(A, UID, True, rank=rank)
            self.assertFalse(self.store.config(A)["stats"])
        for row in (
            dict(dry_run=True),
            dict(emergency_stop=True),
            dict(commands_enabled=False),
            dict(actor_deny=[f"{A}:{UID}"]),
            dict(actor_allow=[f"{A}:{UID + 1}"]),
        ):
            with patch.dict(self.cfg, row):
                switch(A, UID, True, rank=2)
                self.assertFalse(self.store.config(A)["stats"])
        self.assertIn("已开启", switch(A, UID, True, rank=2))
        self.assertEqual(
            self.store.current(A),
            (2, dict(group_rules="保留群规", report_image=True, stats=True)),
        )
        self.assertEqual(self.store.config(A)["period"], "周")
        self.assertFalse(self.store.config(B)["stats"])
        switch(A, UID, True, rank=2)
        self.assertEqual(self.store.current(A)[0], 2)
        self.store.observe(A, UID, 123, "", self.store.config(A), NOW)
        self.assertIn("已关闭", switch(A, UID, False, rank=3))
        self.assertFalse(self.store.config(A)["stats"])
        self.assertEqual(dashboard.snapshot(self.store, A, "总", NOW)["total"], 1)
        self.assertEqual(self.store.current("*")[0], 1)

    async def test_settings_conflict_returns_code_and_preserves_statistics(self):
        self.store.save(A, 0, {"group_rules": "保留原规则"})
        self.service.toggle(A, UID, True, rank=2)
        body = dict(
            action="save",
            scope=A,
            rev=1,
            shared_rev=0,
            values={"group_rules": "旧窗口"},
        )
        self.assertEqual((await self.panel.action(body))["code"], "settings_changed")
        self.assertTrue(self.store.config(A)["stats"])
        self.assertEqual(self.store.config(A)["group_rules"], "保留原规则")
        self.store.save("*", 0, {"period": "年"})
        self.assertEqual(
            (await self.panel.action(dict(body, rev=2)))["code"], "settings_changed"
        )
        self.store.observe(A, UID, "first", "", self.store.config(A), local_time())
        groups = self.panel.state()["groups"]
        self.assertEqual(groups[A]["today_speech"], 1)
        self.assertNotIn("today_speech", groups[B])
        self.assertEqual(groups[A]["effective"], self.store.config(A))

    def test_require_list_membership_for_all_permission_scopes(self):
        from astrbot_plugin_qgroup_manager.messaging import Private
        from astrbot_plugin_qgroup_manager.policy import group_allowed
        from astrbot_plugin_qgroup_manager.resources import asset

        for field in (
            "auto_groups",
            "enabled_groups",
            "message_groups",
            "tool_groups",
            "interaction_groups",
            "whole_ban_groups",
            "card_groups",
            "semantic_groups",
        ):
            self.assertTrue(group_allowed({field: [A, B]}, A, field))
            for bad in (A, "1" + A, [A + "1"], {"k": A}, {A: True}, True, None):
                self.assertFalse(group_allowed({field: bad}, A, field))
        self.cfg.update(
            auto_groups=A,
            private_bots="10001",
            asset_names="note.pdf",
            asset_root="/plugins",
        )
        state = self.panel.state()
        self.assertFalse(state["groups"][A]["checks"]["auto"])
        self.assertEqual(state["checks"]["auto_invalid"], [0])
        self.assertFalse(Private(self.manager, self.cfg).enabled(10001))
        with self.assertRaises(ValueError):
            asset(self.cfg, A, "note.pdf")

    def test_board_uses_one_consistent_period(self):
        self.fill()
        groups, data = dashboard.board_snapshot(
            self.store, [A, B, C], A, parse_period("周", NOW), NOW
        )
        self.assertNotIn(B, groups)
        self.assertEqual(groups[A]["total"], data["total"])
        self.assertEqual(groups[A]["active"], data["active"])
        self.assertEqual(data["members"][0]["days"], 2)
        self.assertEqual(data["members"][0]["peak"], 3)
        self.assertEqual(data["members"][0]["first"], "2025-12-29")

    async def test_panel_range_and_image_use_same_counts(self):
        self.fill()
        self.panel.group_names[A] = "发言统计测试群"
        self.store.speakers[A, str(UID)] = (time.monotonic(), "小鱼")
        self.store.speakers[C, str(UID)] = (time.monotonic(), "其他群")
        query = dict(scope=A, period="月", date="2025-12-07")

        async def request(action):
            return await self.panel.action(dict(query, action=action))

        result = await request("stats_view")
        record = result["data"]
        self.assertEqual(set(result["groups"]), {A})
        self.assertEqual(record["total"], 11)
        self.assertEqual(record["members"][0]["name"], "小鱼")
        self.assertEqual(record["group_name"], "发言统计测试群")
        for action in ("dashboard", "stats_preview"):
            response = await request(action)
            self.assertEqual(response["total"], record["total"])
            self.assertEqual(response["period_text"], dashboard.period_text(record))
            self.assertEqual(response["text"], dashboard.summary(record))
            self.assertNotIn("preview", response)
            if action == "stats_preview":
                self.assertIn("自动操作授权", response["blocked"])
            with Image.open(io.BytesIO(base64.b64decode(response["png"]))) as png:
                self.assertEqual(png.width, 1080)
                self.assertEqual(png.format, "PNG")
                png.verify()
        self.assertIsNone(
            (await self.panel.action(dict(action="stats_view", scope=B)))["data"]
        )
        for kwargs in (
            dict(scope="*"),
            dict(scope=B),
            dict(scope=C),
            dict(scope=A, days=28),
            dict(scope=A, days=True),
        ):
            with self.assertRaises(ValueError):
                await self.panel.action(dict(action="dashboard", **kwargs))
        self.plugin.worker = None
        with self.assertRaises(ValueError):
            await request("stats_view")

    async def test_no_permission_and_expired_or_wrong_group(self):
        self.fill()
        self.cfg.update(auto_groups=A)
        self.assertIn("授权", self.service.blocked(A))
        self.cfg.update(auto_groups=[A])
        self.assertIn("未连接", self.service.blocked(A))
        self.cfg.update(dry_run=True)
        self.assertIn("模拟", self.service.blocked(A))
        self.cfg.update(emergency_stop=True)
        self.assertIn("急停", self.service.blocked(A))
        now = time.monotonic()
        for key, when in (("old", now - 125), ("current", now)):
            self.service._previews[key] = Preview(
                A, self.service._revisions(A), when, b"test"
            )
        self.assertIn("失效", (await self.service.send(A, "old"))["error"])
        self.assertIn("群聊不符", (await self.service.send(B, "current"))["error"])
        self.assertIn("急停", (await self.service.send(A, "current"))["error"])
        self.assertIn("失效", (await self.service.send(A, "current"))["error"])
        self.assertFalse(self.service._previews)
        invalid = await self.panel.action(
            dict(action="stats_send", scope=A, preview={}, png="ignored")
        )
        self.assertTrue(invalid["error"])

    async def test_previews_bound_to_settings_and_bounded(self):
        self.fill()
        revision = self.service._revisions(A)
        tickets = [self.service._remember(A, revision, b"one") for _ in range(13)]
        self.assertEqual(len(self.service._previews), 12)
        self.assertIn("失效", (await self.service.send(A, tickets[0]))["error"])
        self.store.save(A, 1, {"stats": True, "debug_mode": True})
        self.assertIn("变化", (await self.service.send(A, tickets[1]))["error"])
        self.assertIn("失效", (await self.service.send(A, tickets[1]))["error"])
        self.service._members[A] = (time.monotonic() - 1, {}, "缓存")
        self.service.expire()
        self.assertNotIn(A, self.service._members)
        self.service.clear(A)
        self.assertFalse(self.service._previews)

    async def test_offline_profiles_expire_and_disable_clears(self):
        self.fill()
        self.store.speakers[A, str(UID)] = (time.monotonic() - 3700, "已过期")
        self.store.speakers[A, str(UID + 1)] = (time.monotonic(), "本群")
        self.store.speakers[C, str(UID)] = (time.monotonic(), "同号异群")
        data = await self.service.read(A, parse_period("周", NOW), now=NOW)
        self.assertEqual([m["name"] for m in data["members"]], ["", "本群", ""])
        self.assertIn("QQ 71201", dashboard.summary(data))
        self.service._previews["current"] = Preview(
            A, (0, 1), time.monotonic(), b"test"
        )
        self.service.toggle(A, UID, False, rank=2)
        self.assertEqual(list(self.store.speakers), [(C, str(UID))])
        self.assertFalse(self.service._previews)
        with self.assertRaises(ValueError):
            await self.service.read(A, parse_period("周", NOW), now=NOW)

    async def test_no_font_text_summary_and_no_send(self):
        self.fill()
        with patch.object(stats_image, "font_family", side_effect=OSError):
            out = await self.panel.action(
                dict(scope=A, action="stats_preview", period="年", date="2025-01-01")
            )
        self.assertFalse(out["png"])
        self.assertIn("发言 11 条", out["text"])
        self.assertNotIn("preview", out)

    def test_bundled_font_long_ranking_and_debug_tag(self):
        self.store.save(A, 0, dict(stats=True, debug_mode=True))
        with self.store.db() as db:
            db.executemany(
                "INSERT INTO daily VALUES(?,?,?,?)",
                [(A, "2026-01-01", UID + j, 3000 - j) for j in range(61)],
            )
        data = dashboard.snapshot(self.store, A, "总", NOW)
        self.assertEqual(data["active"], 61)
        data["group_name"] = "开源社区" * 8
        data["members"][0]["name"] = "🍉"
        data["members"][1]["name"] = "昵称比较长" * 6
        self.assertEqual(len(dashboard.summary(data).splitlines()), 12)
        font = str(stats_image.BUNDLED)
        with patch.object(stats_image, "font_family", return_value=(font, font, 0)):
            png = dashboard.picture(data)
        with Image.open(io.BytesIO(png)) as img:
            self.assertEqual((img.width, img.height), (1080, 1747))
            img.verify()
        content = image_message(png)
        tagged = tagged_params(
            self.store,
            10001,
            12345,
            "send_group_msg",
            dict(group_id=12345, message=content),
        )["message"]
        self.assertIn(PLUGIN_LABEL, tagged[0]["data"]["text"])
        self.assertEqual(tagged[1]["type"], "image")
        self.assertEqual(
            base64.b64decode(tagged[1]["data"]["file"].removeprefix("base64://")), png
        )
        self.assertEqual(len(content), 1)


if __name__ == "__main__":
    unittest.main()
