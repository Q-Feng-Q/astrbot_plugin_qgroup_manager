"""本地模拟群主和后台授权，不请求 QQ 写接口。"""

import sqlite3
import time
from contextlib import closing

from astrbot_plugin_qgroup_manager.activities import Activities
from astrbot_plugin_qgroup_manager.community import Community
from astrbot_plugin_qgroup_manager.mentions import parse
from astrbot_plugin_qgroup_manager.messaging import moderate
from astrbot_plugin_qgroup_manager.onebot import OneBot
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

MOD, SECOND = 10007, 10008


class GroupAdmins(ReviewFixture):
    def setUp(self):
        super().setUp()
        self.next_mid = 101
        self.roles.update({MOD: "member", SECOND: "member"})
        self.activities = Activities(self.store, self.manager, self.config)
        self.configure(join_mode="manual", recall=True, punish=True)
        self.panel.directory.calls[SCOPE] = self.call
        self.panel.directory.platforms[SCOPE] = {"local"}
        self.rows = [
            dict(user_id=MOD, group_id=GROUP, nickname="小风", card="风"),
            dict(user_id=SECOND, group_id=GROUP, nickname="风", card="小雪"),
        ]

    async def call(self, action, **params):
        if action == "get_group_member_list":
            self.calls.append((action, params))
            return {"data": list(self.rows)}
        if action == "get_msg":
            return dict(
                message_type="group",
                message_id=params["message_id"],
                group_id=GROUP,
                sender=dict(user_id=USER),
            )
        return await super().call(action, **params)

    async def cmd(self, *args, actor=OWNER, bot=BOT, gid=GROUP, admin=False, mid=None):
        self.next_mid += 1
        return await self.manager.handle(
            self.call,
            self.config,
            bot,
            gid,
            actor,
            admin,
            list(args),
            self.next_mid if mid is None else mid,
        )

    def snapshot(self, scope=SCOPE):
        return self.store.admins.snapshot(scope)

    def change(self, uid=MOD, enabled=True, scope=SCOPE, joined=0):
        self.store.admins.change(
            self.manager,
            scope,
            uid,
            enabled,
            -1,
            rev=self.snapshot(scope)["rev"],
            joined=joined,
        )

    async def panel_action(self, action="plugin_admin_change", **kwargs):
        return await self.panel.action({"action": action, "scope": SCOPE, **kwargs})

    async def test_owner_only_mentions_names_list_and_revoke(self):
        parts = [("at", str(BOT)), ("text", "添加机器人管理员 "), ("at", str(MOD))]
        self.assertEqual(parse(parts, BOT, self.config), ["添加机器人管理员", str(MOD)])
        self.assertIsNone(parse([("text", "添加机器人管理员 10007")], BOT, self.config))
        for who, admin in ((ADMIN, False), (MOD, False), (USER, True)):
            self.assertIn(
                "只有本群 QQ 群主",
                await self.cmd(*parse(parts, BOT, self.config), actor=who, admin=admin),
            )
        self.assertFalse(self.snapshot()["members"])
        self.assertIn(
            "已添加", await self.cmd(*parse(parts, BOT, self.config), mid=600)
        )
        self.assertIn(str(MOD), await self.cmd("机器人管理员列表"))
        self.assertIn(
            "只有本群 QQ 群主", await self.cmd("添加机器人管理员", str(USER), actor=MOD)
        )
        self.assertIn(
            "只有本群 QQ 群主",
            await self.cmd("移除机器人管理员", str(MOD), actor=ADMIN),
        )
        self.assertIn("已移除", await self.cmd("移除机器人管理员", "小风"))
        self.assertIn("请勿重复", await self.cmd("添加机器人管理员", str(MOD), mid=600))
        self.assertFalse(self.snapshot()["members"])
        self.assertFalse(self.writes())

    async def test_previous_commands_use_the_same_list_and_permissions(self):
        self.assertIn(
            "只有本群 QQ 群主", await self.cmd("添加插件管理员", str(MOD), actor=ADMIN)
        )
        self.assertIn(
            "已添加本群机器人管理员", await self.cmd("添加插件管理员", str(MOD))
        )
        self.assertIn(str(MOD), await self.cmd("机器人管理员列表"))
        self.assertIn("已移除", await self.cmd("移除机器人管理员", str(MOD)))
        self.assertIn("已添加", await self.cmd("添加机器人管理员", str(SECOND)))
        self.assertIn(str(SECOND), await self.cmd("插件管理员列表"))
        self.assertIn("已移除", await self.cmd("取消插件管理员", str(SECOND)))
        self.assertFalse(self.snapshot()["members"] or self.writes())

    async def test_match_requires_scope_bound_confirmation_and_owner_recheck(self):
        self.assertIn("2 位同名", await self.cmd("设置机器人管理员", "风"))
        self.assertFalse(self.snapshot()["members"])
        self.assertIn("没有待选", await self.cmd("选", "2", actor=ADMIN))
        self.assertIn("已添加", await self.cmd("选", "2"))
        self.assertEqual([r["qq"] for r in self.snapshot()["members"]], [str(SECOND)])
        await self.cmd("添加机器人管理员", "风")
        self.roles[OWNER] = "admin"
        self.assertIn("只有本群", await self.cmd("选", "1"))
        self.roles[OWNER] = "owner"
        await self.cmd("添加机器人管理员", "风")
        self.rows.reverse()
        self.rows[0]["card"] = "变更"
        self.assertIn("已变化", await self.cmd("选", "1"))
        self.assertFalse(self.store.admins.grant(SCOPE, MOD))

    async def test_duplicate_names_with_same_text_but_changed_order(self):
        await self.cmd("添加机器人管理员", "风")
        self.rows.reverse()
        result = await self.cmd("选", "1")
        self.assertIn(str(MOD), result)
        self.assertTrue(self.store.admins.grant(SCOPE, MOD))
        self.assertFalse(self.store.admins.grant(SCOPE, SECOND))

    async def test_target_must_be_current_member_and_no_bot_or_real_admin(self):
        for uid in [BOT, ADMIN, OWNER, 99999]:
            self.assertNotIn("已添加", await self.cmd("添加机器人管理员", str(uid)))
        self.config["actor_deny"] = [f"{SCOPE}:{MOD}"]
        self.assertIn("名单", await self.cmd("添加机器人管理员", str(MOD)))
        self.config["actor_deny"] = []
        self.config["dry_run"] = True
        self.assertIn("模拟", await self.cmd("添加机器人管理员", str(MOD)))
        self.config["emergency_stop"] = True
        self.assertIn("关闭", await self.cmd("添加机器人管理员", str(MOD)))
        self.assertEqual(self.snapshot()["rev"], 0)

    async def test_panel_scope_validation_confirmation_conflict_and_reload(self):
        initial = await self.panel_action("plugin_admins")
        self.assertEqual(initial, {"rev": 0, "members": []})
        found = await self.panel_action("plugin_admin_search", term="风")
        self.assertEqual(
            [p["qq"] for p in found["candidates"]], [str(MOD), str(SECOND)]
        )
        good = dict(qq=str(MOD), enabled=True, confirmed=True, rev=0)
        for patch in (
            dict(scope="*"),
            dict(qq=str(BOT)),
            dict(qq=str(ADMIN)),
            dict(qq=MOD),
            dict(enabled=1),
            dict(rev=False),
            dict(confirmed=1),
            dict(confirmed=False),
            dict(qq="99999"),
        ):
            self.assertIn("error", await self.panel_action(**(good | patch)))
        self.assertEqual(self.snapshot()["rev"], 0)
        self.panel.directory.platforms[SCOPE].add("another")
        self.assertIn("error", await self.panel_action(**good))
        self.panel.directory.platforms[SCOPE].remove("another")
        before = self.store.current(SCOPE)
        result = await self.panel_action(**good)
        self.assertEqual(result["members"][0]["origin"], "panel")
        self.assertEqual(self.store.current(SCOPE), before)
        self.assertEqual(
            Community(self.store.path).admins.snapshot(SCOPE), self.snapshot()
        )
        roster = await self.panel_action("plugin_admins")
        self.assertEqual(roster["members"][0]["name"], "风")
        self.rows[0]["join_time"] = int(time.time()) + 100
        updated = await self.panel_action("plugin_admins")
        self.assertIn("重新授权", updated["members"][0]["issue"])
        stale = await self.panel_action(**(good | dict(enabled=False)))
        self.assertIn("已变化", stale["error"])
        self.assertEqual(stale["latest"]["rev"], result["rev"])
        self.panel.directory.calls.clear()
        self.config["emergency_stop"] = True
        removed = await self.panel_action(
            **(good | dict(enabled=False, rev=result["rev"]))
        )
        self.assertFalse(removed["members"])
        self.assertFalse(self.writes())
        with closing(sqlite3.connect(self.manager.path)) as db:
            self.assertEqual(
                db.execute(
                    "SELECT actor,operation,target FROM audit WHERE result='success' ORDER BY id"
                ).fetchall(),
                [(-1, "grant_admin", MOD), (-1, "revoke_admin", MOD)],
            )
        with self.store.db() as db:
            self.assertNotIn("小风", "\n".join(db.iterdump()))

    async def test_grant_isolated_by_group_and_bot_respects_limits_and_deny(self):
        self.change()
        self.config["enabled_groups"] += [f"{BOT}:22222", "30001:33333"]
        for bot, gid in ((BOT, 22222), (30001, 33333)):
            self.assertIn(
                "权限不足",
                await self.cmd("禁言", str(USER), "1分钟", actor=MOD, bot=bot, gid=gid),
            )
        self.assertFalse(self.store.admins.grant(f"30001:{GROUP}", MOD))
        self.assertFalse(self.writes())
        self.config["action_deny"] = [f"{SCOPE}:{MOD}:mute"]
        self.assertIn(
            "没有该操作", await self.cmd("禁言", str(USER), "1分钟", actor=MOD)
        )
        self.config["action_deny"] = []
        self.config["actor_deny"] = [f"{SCOPE}:{MOD}"]
        self.assertIn("不可使用", await self.cmd("解禁", str(USER), actor=MOD))
        self.config["actor_deny"] = []
        self.roles[BOT] = "member"
        await self.cmd("禁言", str(USER), "60秒", actor=MOD)
        self.roles[BOT] = "owner"
        for target in (ADMIN, OWNER, MOD, BOT):
            await self.cmd("禁言", str(target), "60秒", actor=MOD)
        self.assertFalse(self.writes())
        await self.cmd("禁言", str(USER), "60秒", actor=MOD)
        await self.cmd("解禁", str(USER), actor=MOD)
        self.assertEqual(
            [p["duration"] for p in self.actions("set_group_ban")], [60, 0]
        )
        self.assertFalse(self.actions("set_group_admin"))

    async def test_plugin_admin_moderates_but_is_not_granted_real_qq_identity(self):
        self.change()
        who = OneBot(self.call, GROUP, self.store, BOT)
        self.assertEqual(await who.rank(MOD), 1)
        self.assertEqual(await who.management_rank(MOD), 2)
        self.assertEqual(await who.rank(MOD), 1)
        await moderate(
            self.manager, who, self.config, BOT, MOD, False, 101, "delete_msg", 456
        )
        self.assertEqual(self.actions("delete_msg"), [{"message_id": 456}])
        self.assertIn("成员", await self.cmd("查成员", str(USER), actor=MOD))
        self.assertNotIn(
            "需要群管理权限",
            await self.activities.handle(
                self.call, BOT, GROUP, MOD, False, ["管理日报"], 602
            ),
        )

    async def test_revocation_during_operation_and_rejoin(self):
        self.change(joined=1700000000)
        self.assertFalse(self.store.admins.grant(SCOPE, MOD, {"join_time": 1700001000}))
        old = self.call

        async def revoke_on_target(action, **kw):
            if action == "get_group_member_info" and kw["user_id"] == USER:
                self.change(enabled=False)
                self.change()
            return await old(action, **kw)

        self.call = revoke_on_target
        await self.cmd("禁言", str(USER), "60秒", actor=MOD)
        self.assertFalse(self.actions("set_group_ban"))
        self.store.admins.membership_changed(
            self.manager, BOT, GROUP, MOD, int(time.time()) - 100
        )
        self.assertTrue(self.store.admins.grant(SCOPE, MOD))
        self.store.admins.membership_changed(
            self.manager, BOT, GROUP, MOD, int(time.time())
        )
        self.assertFalse(self.store.admins.grant(SCOPE, MOD))
        self.assertFalse(self.actions("set_group_admin"))

    async def test_rejoin_and_robot_departure_never_reinstate_old_grants(self):
        ledger = self.store.admins
        other = f"{BOT}:{GROUP + 1}"
        self.change()
        self.change(SECOND)
        self.change(scope=other)
        created = next(
            row["created"]
            for row in self.snapshot()["members"]
            if row["qq"] == str(MOD)
        )
        for stamp in (None, 0, created - 1, created):
            ledger.membership_changed(
                self.manager, BOT, GROUP, MOD, stamp, arrived=True
            )
            self.assertTrue(ledger.grant(SCOPE, MOD))
        ledger.membership_changed(
            self.manager, BOT, GROUP, MOD, created + 1, arrived=True
        )
        self.assertFalse(ledger.grant(SCOPE, MOD))
        self.assertTrue(ledger.grant(SCOPE, SECOND))
        self.change()
        ledger.membership_changed(self.manager, BOT, GROUP, BOT, None)
        self.assertFalse(self.snapshot()["members"])
        self.assertTrue(ledger.grant(other, MOD))
        rev = self.snapshot()["rev"]
        ledger.membership_changed(self.manager, BOT, GROUP, BOT, None)
        self.assertEqual(self.snapshot()["rev"], rev)

    async def test_private_and_external_group_review_use_source_grant_only(self):
        self.configure(
            review_mode="custom",
            review_group=str(REVIEW_GROUP),
            review_users=[str(MOD), str(SECOND)],
        )
        self.change()
        self.change(SECOND, scope=f"{BOT}:{REVIEW_GROUP}")
        await self.join()
        key = next(iter(self.review.pending))
        self.assertEqual(
            [x["user_id"] for x in self.actions("send_private_msg")], [MOD]
        )
        self.assertIn("普通成员", await self.handle(key, "通过", SECOND, REVIEW_GROUP))
        self.assertIn("已通过", await self.handle(key, "通过", MOD, 0))
        self.assertEqual(len(self.actions("set_group_add_request")), 1)
        key = await self.flag()
        self.assertIn("已撤回", await self.handle(key, "违规", MOD, REVIEW_GROUP))
        self.assertEqual(self.actions("delete_msg"), [dict(message_id=22)])
        with closing(sqlite3.connect(self.manager.path)) as db:
            row = db.execute(
                "SELECT rule_id FROM audit WHERE operation='message' AND actor=? ORDER BY id DESC LIMIT 1",
                (MOD,),
            ).fetchone()
            self.assertIn("机器人管理员复核", row[0])

    async def test_plugin_moderator_cannot_self_review_and_loses_access_immediately(
        self,
    ):
        self.change(USER)
        self.change(MOD)
        key = await self.flag()
        self.assertIn("不能复核自己", await self.handle(key, "违规", USER))
        self.change(MOD, enabled=False)
        self.assertIn("普通成员", await self.handle(key, "违规", MOD))
        self.assertFalse(self.actions("delete_msg"))
        self.assertIn("已撤回", await self.handle(key, "违规", ADMIN))

    async def test_revoke_while_waiting_for_join_lookups(self):
        self.change()
        await self.join()
        key = next(iter(self.review.pending))
        old = self.call

        async def revoke(action, **kw):
            if (
                action == "get_group_member_info"
                and kw["user_id"] == BOT
                and self.store.admins.grant(SCOPE, MOD)
            ):
                self.change(enabled=False)
            return await old(action, **kw)

        self.call = revoke
        self.assertIn("权限已变化", await self.handle(key, "通过", MOD))
        self.assertFalse(self.actions("set_group_add_request"))
        self.assertIn("已通过", await self.handle(key, "通过", ADMIN))

    async def test_revoke_during_precheck_returns_unwritten_task_to_other_reviewer(
        self,
    ):
        self.change()
        key = await self.flag()
        old = self.call

        async def revoke(action, **kw):
            if action == "get_group_member_info" and kw["user_id"] == USER:
                self.change(enabled=False)
            return await old(action, **kw)

        self.call = revoke
        self.assertIn("权限已变化", await self.handle(key, "违规", MOD))
        self.assertFalse(self.actions("delete_msg") or self.actions("set_group_ban"))
        with self.store.db() as db:
            self.assertEqual(
                db.execute("SELECT count(*) FROM violations").fetchone()[0], 0
            )
        self.assertEqual(
            self.router.queue.get(key, BOT, GROUP, "message")[0], "waiting"
        )
        self.call = old
        self.assertIn("已撤回", await self.handle(key, "违规", ADMIN))
        self.assertEqual(len(self.actions("delete_msg")), 1)

    async def test_revocation_after_recall_never_replays_the_request(self):
        self.change()
        key = await self.flag()
        old = self.call

        async def revoke(action, **kw):
            if action == "delete_msg":
                self.change(enabled=False)
            return await old(action, **kw)

        self.call = revoke
        self.assertIn("已停止禁言", await self.handle(key, "违规", MOD))
        self.assertIn("重复", await self.handle(key, "违规", ADMIN))
        self.assertEqual(len(self.actions("delete_msg")), 1)
        self.assertFalse(self.actions("set_group_ban"))

    async def test_risky_command_still_requires_two_people_and_no_official_elevation(
        self,
    ):
        self.change()
        self.roles[BOT] = "owner"
        self.config["risk_permissions"] = [f"{SCOPE}:kick", f"{SCOPE}:promote"]
        await self.cmd("设管理员", str(USER), "群主委托", actor=MOD)
        self.assertFalse(self.sends())
        self.assertFalse(self.actions("set_group_admin"))
        await self.cmd("踢出", str(USER), "持续广告", actor=MOD)
        self.assertFalse(self.actions("set_group_kick"))
        with self.store.db() as db:
            key = db.execute("SELECT ticket FROM routes WHERE kind='risk'").fetchone()[
                0
            ]
        self.assertIn("自己", await self.handle(key, "批准", MOD))
        self.assertFalse(self.actions("set_group_kick"))
        await self.handle(key, "批准", ADMIN)
        self.assertEqual(len(self.actions("set_group_kick")), 1)
