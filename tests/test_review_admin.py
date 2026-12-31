"""审核身份以 AstrBot 事件和来源群配置为准，所有 OneBot 请求都在本地处理。"""

import sqlite3
from contextlib import closing
from types import SimpleNamespace

from astrbot_plugin_qgroup_manager.activities import Activities
from astrbot_plugin_qgroup_manager.delivery import source_admin
from test_review_flows import (
    ADMIN,
    BOT,
    GROUP,
    OWNER,
    REVIEW_GROUP,
    SCOPE,
    USER,
    ReviewFixture,
)

ASTRO = 10007


class AdminReview(ReviewFixture):
    def setUp(self):
        super().setUp()
        self.roles[ASTRO] = "member"
        self.configure(join_mode="manual", punish=True, recall=True)
        self.profiles = {f"local:GroupMessage:{GROUP}": {"admins_id": [str(ASTRO)]}}
        self.context = SimpleNamespace(
            get_config=lambda umo: self.profiles.get(umo, {})
        )
        self.panel.directory.platforms[SCOPE] = {"local"}

    async def reply(
        self, key, word="违规", actor=ASTRO, chat=GROUP, *, admin=True, mid=701
    ):
        return await self.router.handle(
            self.call, BOT, chat, actor, [word, key], mid, astrbot_admin=admin
        )

    async def test_self_review_only_for_verified_astrbot_admin(self):
        key = await self.flag(mid=-77)
        self.assertIn(
            "AstrBot 管理员", await self.reply(key, actor=USER, admin="admin")
        )
        self.roles[USER] = "admin"
        self.assertIn("不能复核自己", await self.reply(key, actor=USER, admin=False))
        self.roles[USER] = "member"
        self.assertIn("已撤回", await self.reply(key, actor=USER))
        self.assertEqual(self.actions("delete_msg"), [dict(message_id=-77)])
        self.assertEqual(len(self.actions("set_group_ban")), 1)
        with closing(sqlite3.connect(self.manager.path)) as db:
            log = db.execute(
                "SELECT actor,target,rule_id FROM audit WHERE operation='message' AND result='success'"
            ).fetchone()
        self.assertEqual(log[:2], (USER, USER))
        self.assertIn("AstrBot 管理员自审", log[2])
        self.assertIn("已撤回原消息", log[2])

    async def test_self_normal_and_ignore_never_recall_or_mute(self):
        for word in ["正常", "忽略"]:
            self.router.flags.clear()
            key = await self.flag()
            self.assertIn("保留原消息", await self.reply(key, word, USER))
        self.assertFalse(self.actions("delete_msg"))
        self.assertFalse(self.actions("set_group_ban"))

    async def test_astrbot_permission_does_not_bypass_local_controls(self):
        key = await self.flag()
        for field, value, part in [
            ("emergency_stop", True, "全局急停"),
            ("dry_run", True, "模拟运行"),
            ("actor_deny", [f"{SCOPE}:{ASTRO}"], "黑名单"),
            ("actor_allow", [f"{SCOPE}:{USER}"], "白名单"),
            ("auto_groups", [], "自动操作"),
        ]:
            previous = self.config.get(field, [])
            self.config[field] = value
            self.assertIn(part, await self.reply(key))
            self.config[field] = previous
        self.assertIsNone(await self.reply(key, chat=REVIEW_GROUP))
        self.assertIsNone(await self.reply(key, chat=0))
        self.assertFalse(self.actions("delete_msg"))
        self.assertFalse(self.actions("set_group_ban"))
        self.assertIn("已撤回", await self.reply(key))
        self.assertNotIn(
            ASTRO, [p["user_id"] for p in self.actions("get_group_member_info")]
        )

    async def test_admin_cannot_bypass_bot_or_protected_member_checks(self):
        key = await self.flag()
        self.roles[BOT] = "member"
        self.assertIn("机器人在来源群是普通成员", await self.reply(key))
        self.router.flags.clear()
        self.roles[BOT] = "admin"
        self.roles[USER] = "owner"
        key = await self.flag(mid=52)
        self.assertIn("保护", await self.reply(key, actor=USER))
        self.assertFalse(self.actions("delete_msg"))
        self.assertFalse(self.actions("set_group_ban"))

    async def test_custom_group_does_not_import_its_own_admin_rights(self):
        self.configure(review_mode="custom", review_group=str(REVIEW_GROUP))
        key = await self.flag()
        self.profiles[f"local:GroupMessage:{REVIEW_GROUP}"] = {"admins_id": [str(USER)]}
        self.assertIn("普通成员", await self.reply(key, actor=USER, chat=REVIEW_GROUP))
        self.assertFalse(self.actions("delete_msg"))
        self.assertIn("已撤回", await self.reply(key, chat=REVIEW_GROUP, admin=False))
        self.assertEqual(self.actions("delete_msg"), [dict(message_id=22)])

    async def test_private_delivery_requires_both_recipient_and_source_permission(self):
        self.configure(review_mode="none", review_users=[str(ASTRO), str(USER)])
        await self.join()
        key = next(iter(self.review.pending))
        self.assertEqual(
            [r["user_id"] for r in self.actions("send_private_msg")], [ASTRO]
        )
        self.assertIsNone(await self.reply(key, "通过", OWNER, 0))
        self.profiles.clear()
        self.assertIn("普通成员", await self.reply(key, "通过", ASTRO, 0))
        self.assertFalse(self.actions("set_group_add_request"))
        self.profiles[f"local:GroupMessage:{GROUP}"] = {"admins_id": [str(ASTRO)]}
        self.assertIn("已通过", await self.reply(key, "通过", ASTRO, 0, admin=False))
        self.assertEqual(len(self.actions("set_group_add_request")), 1)

    async def test_source_profile_revoked_during_join_does_not_approve(self):
        self.configure(review_mode="custom", review_group=str(REVIEW_GROUP))
        await self.join()
        key = next(iter(self.review.pending))
        original = self.call

        async def revoke(action, **params):
            if action == "get_group_member_info" and params["user_id"] == BOT:
                self.profiles.clear()
            return await original(action, **params)

        self.call = revoke
        self.assertIn(
            "AstrBot 管理员身份已变化", await self.reply(key, "通过", chat=REVIEW_GROUP)
        )
        with closing(sqlite3.connect(self.manager.path)) as db:
            reason = db.execute(
                "SELECT rule_id FROM audit WHERE operation='review_join' ORDER BY id DESC LIMIT 1"
            ).fetchone()
        self.assertEqual(reason, ("AstrBot 管理员身份变化",))
        self.assertFalse(self.actions("set_group_add_request"))
        self.assertIn(
            "已通过",
            await self.reply(key, "通过", actor=OWNER, chat=REVIEW_GROUP, admin=False),
        )

    def test_isolated_or_ambiguous_source_is_not_a_global_grant(self):
        source = f"local:GroupMessage:{GROUP}"
        self.profiles[source]["platform_settings"] = {"unique_session": True}
        self.assertFalse(source_admin(self.context, "local", GROUP, ASTRO))
        self.profiles[f"local:GroupMessage:{ASTRO}_{GROUP}"] = {
            "admins_id": [str(ASTRO)]
        }
        self.assertTrue(source_admin(self.context, "local", GROUP, ASTRO))
        self.assertFalse(source_admin(self.context, "other", GROUP, ASTRO))
        self.panel.directory.platforms[SCOPE] = {"local", "other"}
        self.assertFalse(self.router._source_admin(self.call, BOT, GROUP, ASTRO))
        for invalid in [
            None,
            "10007",
            {},
            {"admins_id": "10007"},
            {"admins_id": ["100070"]},
        ]:
            self.profiles[source] = invalid
            self.assertFalse(source_admin(self.context, "local", GROUP, ASTRO))

    async def test_cannot_approve_own_join_or_appeal(self):
        await self.join()
        key = next(iter(self.review.pending))
        self.assertIn("自己的入群申请", await self.reply(key, "通过", USER))
        self.assertFalse(self.actions("set_group_add_request"))
        self.assertIn("已通过", await self.reply(key, "通过"))
        self.activities = Activities(self.store, self.manager, self.config)
        await self.activities.handle(
            self.call, BOT, GROUP, USER, False, ["申诉", "核对"], 83
        )
        with self.store.db() as db:
            key = db.execute("SELECT id FROM appeals").fetchone()[0]
        self.assertIn("自己的申诉", await self.reply(key, "处理申诉", USER))
        self.assertIn("已复核", await self.reply(key, "处理申诉"))

    async def test_risk_review_still_requires_a_distinct_initiator_and_reviewer(self):
        self.config["whole_ban_groups"] = [SCOPE]
        await self.manager.handle(
            self.call, self.config, BOT, GROUP, ADMIN, False, ["全群禁言", "维护"], 76
        )
        with self.store.db() as db:
            key = db.execute("SELECT ticket FROM routes WHERE kind='risk'").fetchone()[
                0
            ]
        self.assertIn("自己的申请", await self.reply(key, "批准", ADMIN))
        self.assertFalse(self.actions("set_group_whole_ban"))
        await self.reply(key, "批准", ASTRO, mid=702)
        self.assertEqual(
            self.actions("set_group_whole_ban"), [dict(group_id=GROUP, enable=True)]
        )

    async def test_risk_target_cannot_review_and_initiator_must_remain_group_admin(
        self,
    ):
        self.config["risk_permissions"] = [SCOPE + ":kick"]
        await self.manager.handle(
            self.call,
            self.config,
            BOT,
            GROUP,
            ADMIN,
            False,
            ["踢人", str(USER), "广告"],
            80,
        )
        with self.store.db() as db:
            key = db.execute("SELECT ticket FROM routes WHERE kind='risk'").fetchone()[
                0
            ]
        await self.reply(key, "批准", USER)
        self.roles[ADMIN] = "member"
        await self.reply(key, "批准", ASTRO, mid=702)
        self.assertFalse(self.actions("set_group_kick"))
        self.roles[ADMIN] = "admin"
        await self.reply(key, "批准", ASTRO, mid=703)
        self.assertEqual([p["user_id"] for p in self.actions("set_group_kick")], [USER])

    async def test_discipline_read_and_no_self_correction(self):
        key = await self.flag()
        await self.reply(key, actor=USER)
        with self.store.db() as db:
            ticket = db.execute(
                "SELECT ticket FROM violations WHERE ticket IS NOT NULL"
            ).fetchone()[0]

        async def run(action, arg, actor):
            return await self.router.handle(
                self.call,
                BOT,
                GROUP,
                actor,
                [action, str(GROUP), arg],
                810,
                astrbot_admin=True,
            )

        self.assertIn(ticket, await run("违规记录", str(USER), ASTRO))
        self.assertIn("不能自行纠正", await run("纠正误判", ticket, USER))
        self.assertIn("已纠正", await run("纠正误判", ticket, ASTRO))
