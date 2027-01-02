"""隔离验证 AstrBot 归档安装、面板和停启。可传一个包，或按顺序传旧包和新包。"""

import asyncio
import base64
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from zipfile import ZIP_DEFLATED, ZipFile

NAME = "astrbot_plugin_qgroup_manager"
ROOT = Path(__file__).resolve().parents[1]


def build(path, version):
    if len(sys.argv) > 1:
        shutil.copyfile(
            Path(sys.argv[min(version + 1, len(sys.argv) - 1)]).resolve(), path
        )
        return
    with ZipFile(path, "w", ZIP_DEFLATED) as z:
        for item in [
            *ROOT.glob("*.py"),
            *ROOT.glob("*.json"),
            *ROOT.glob("*.md"),
            *ROOT.glob("*.yaml"),
            ROOT / "logo.png",
            *ROOT.glob("views/manager/*"),
            *ROOT.glob("fonts/*"),
        ]:
            if item.is_file():
                z.write(item, f"{NAME}-main/{item.relative_to(ROOT).as_posix()}")


async def check_group_management(ctx, request, legacy):
    """可选协议测试，默认只走本地 AstrBot 插件接口。"""
    a, b = "10001:12345", "10002:12345"
    with_adapter = bool(os.getenv("QGM_TEST_DISCOVERY"))
    if with_adapter:
        from aiocqhttp import CQHttp, Event
        from aiocqhttp.api_impl import ResultStore
        from astrbot.core.platform.sources.aiocqhttp.aiocqhttp_platform_adapter import (
            AiocqhttpAdapter,
        )

        sent, removals, join_actions = [], [], []
        test_removals = False

        class Socket:
            def __init__(self, bot):
                self.bot = bot

            async def send(self, message):
                payload = json.loads(message)
                action, params = payload["action"], payload["params"]
                assert params["self_id"] == self.bot
                if action == "get_login_info":
                    data = {"user_id": self.bot, "nickname": f"机器人{self.bot}"}
                elif action == "get_stranger_info":
                    assert self.bot == 10001 and params["user_id"] == 71114
                    assert params["no_cache"] is True and "group_id" not in params
                    join_actions.append(action)
                    # 外层请求成功，内层 status 由 NapCat 填写 QQ 在线状态。
                    data = dict(
                        user_id=71114, nickname="青石", status=10, sex="male", qqLevel=7
                    )
                elif action == "set_group_add_request":
                    assert self.bot == 10001 and params["flag"] == "test-join-result"
                    assert params["approve"] and params["sub_type"] == "add"
                    join_actions.append(action)
                    data = {}
                elif action == "get_group_list":
                    data = [{"group_id": 12345, "group_name": "联调群"}]
                elif action == "get_group_member_list":
                    assert params["group_id"] == 12345
                    data = [
                        dict(
                            group_id=12345,
                            user_id=71111,
                            role="admin",
                            card="联调管理员",
                        )
                    ]
                    if test_removals:
                        data.append(
                            {
                                "group_id": 12345,
                                "user_id": 71113,
                                "role": "owner",
                                "card": "联调群主",
                            }
                        )
                elif action == "set_group_kick":
                    assert (
                        test_removals
                        and self.bot == 10001
                        and params["group_id"] == 12345
                    )
                    removals.append(params)
                    data = {}
                elif action == "send_group_msg":
                    sent.append(params)
                    data = {"message_id": 123}
                else:
                    assert action == "get_group_member_info"
                    assert params["group_id"] == 12345
                    if test_removals:
                        uid = params["user_id"]
                        data = dict(
                            params,
                            card="联调成员",
                            role={10001: "admin", 71111: "admin", 71113: "owner"}.get(
                                uid, "member"
                            ),
                        )
                    elif params["user_id"] == 71111:
                        data = dict(params, role="admin", card="联调管理员")
                    else:
                        assert params["user_id"] == self.bot
                        data = dict(
                            params, role="owner" if self.bot == 10001 else "member"
                        )
                asyncio.get_running_loop().call_soon(
                    ResultStore.add,
                    dict(status="ok", retcode=0, data=data, echo=payload["echo"]),
                )

        adapter = object.__new__(AiocqhttpAdapter)
        adapter.metadata = SimpleNamespace(name="aiocqhttp", id="local")
        adapter.bot = CQHttp(import_name="aiocqhttp")
        adapter.bot._wsr_api_clients.update(
            {str(bot): Socket(bot) for bot in (10001, 10002)}
        )
        ctx.platform_manager.platform_insts = [adapter]
        # 检查旧授权可能已经在离线时读过群列表。连接上线后模拟点击「重新发现」。
        view = (await request(dict(action="sync", scope="*", force=True)))["data"]
        assert view["directory"]["entries"] == {a: "联调群", b: "联调群"}
        assert list(view["groups"]) == ["*"]
        roles = await request(dict(action="roles", scope="*", scopes=[a, b]))
        assert roles["data"] == {a: "owner", b: "member"}
        result = await request(
            dict(action="manage", scope=a, enabled=True, role="owner")
        )
    else:
        # 只在临时目录内配置一个无连接的群，验证实际的插件接口和持久化。
        plugin = ctx.get_registered_star(NAME).star_cls
        plugin.config["enabled_groups"] = [a]
        plugin.config.save_config()
        result = await request()
    assert result["data"]["stop"] and result["data"]["simulate"]
    assert result["data"]["groups"][a]["effective"]["stats"]
    current = result["data"]["groups"][a]
    if legacy:
        assert current["values"]["welcome"] == "旧版欢迎 {qq}"
        assert current["values"]["farewell"] == "本群退群提示"
    else:
        assert current["values"]["welcome"] == "本群欢迎 {提及}"
        assert current["values"]["notice_cooldown"] == 25
        assert current["values"]["words"] == ["保留已有规则"]
    assert not current["effective"]["warning_notice"]
    assert not current["effective"]["join_result_notice"]
    assert not result["data"]["groups"]["*"]["effective"]["welcome"]
    plugin = ctx.get_registered_star(NAME).star_cls
    assert not plugin.store.config(b)["welcome"]
    # 只经过已安装插件的本地 Web API，急停时仍可看图，不能产生可发送的凭据。
    assert not current["effective"]["report_image"]
    historical = dict(scope=a, period="月", date="2020-02-29")
    stats = (await request(dict(action="stats_view", **historical)))["data"]
    assert stats["data"]["total"] == 13 and stats["data"]["members"][0]["n"] == 13
    assert stats["data"]["end"] == "2020-02-29"
    old_day = (await request(dict(historical, period="日", action="stats_view")))[
        "data"
    ]["data"]
    assert old_day["total"] == 13 and not old_day["trend"]["complete"]
    for entry in ("stats_preview", "dashboard"):
        result_png = (await request(dict(action=entry, **historical)))["data"]
        image_bytes = base64.b64decode(result_png["png"], validate=True)
        assert image_bytes.startswith(b"\x89PNG")
        assert result_png["total"] == 13
        if entry == "stats_preview":
            assert result_png["blocked"] and "preview" not in result_png
            from astrbot.api.message_components import Image
            from astrbot.core.platform.sources.aiocqhttp.aiocqhttp_message_event import (
                AiocqhttpMessageEvent,
            )

            # 在实际 AstrBot 中验证群内回图的转换结果。只构造消息段，不发起请求。
            component = Image.fromBytes(image_bytes)
            encoded = await AiocqhttpMessageEvent._from_segment_to_dict(component)
            service = sys.modules[type(plugin.panel.statistics).__module__]
            assert [encoded] == service.image_message(image_bytes)
    print("统计看板、图片生成、aiocqhttp 消息段和急停保护通过")
    global_save = await request(
        dict(
            action="save",
            scope="*",
            rev=result["data"]["groups"]["*"]["rev"],
            values={"welcome": "不能全局发送"},
        )
    )
    # 面板业务校验通过 data.error 显示原因，接口调用本身正常返回。
    assert global_save["data"]["error"] == "请先选择具体群，再设置群内通知"
    assert plugin.store.current("*")[0] == result["data"]["groups"]["*"]["rev"]
    assert plugin.store.config("*")["welcome"] == ""
    preset = result["data"]["rule_templates"]["general"]
    catalog = result["data"]["rule_templates"]
    assert set(result["data"]["builtin_templates"]) == {"general", "anti_lure"}
    assert (
        len(catalog["anti_lure"]["message"]) == len(catalog["anti_lure"]["join"]) == 15
    )
    assert len(preset["message"]) == 12 and len(preset["join"]) == 11
    quoted = await request(
        dict(
            action="quote_template",
            scope=a,
            rev=current["rev"],
            shared_rev=result["data"]["groups"]["*"]["rev"],
            template="general",
            parts=["public", "message", "behavior", "llm_rules"],
            values=current["values"],
        )
    )
    assert quoted["status"] == "ok"
    updates = quoted["data"]["patch"]
    assert updates["group_rules"] == preset["public"]
    assert updates["fixed_rules"] == preset["message"]
    assert not plugin.store.config(a)["group_rules"]
    trial = await request(
        dict(
            action="test",
            scope=a,
            kind="message",
            actor="71111",
            text="➕我，帶你玩網🎲賭",
            count=1,
            clock="12:00",
            values=current["values"] | updates,
        )
    )
    assert trial["data"]["rule"] == "人工复核"
    assert "赌博邀约与引流" in trial["data"]["hits"][0]
    assert trial["data"]["model"] == "跳过"
    print("已通过防赌博模板、分群草稿和免模型试跑检查")
    assert not plugin.store.config(b)["group_rules"]
    per_group = await request(
        dict(
            action="save",
            scope=a,
            rev=current["rev"],
            shared_rev=result["data"]["groups"]["*"]["rev"],
            sources=[quoted["data"]["receipt"]],
            values=current["values"] | updates | {"welcome": "欢迎 {提及}\n{群规}"},
        )
    )
    assert per_group["status"] == "ok"
    source = per_group["data"]["groups"][a]["sources"][0]
    assert source["template"] == "general" and source["updates"] == 0
    assert len(source["fixed"]) == len(preset["message"])
    assert per_group["data"]["groups"][a]["effective"]["model_limit"] == -1
    assert per_group["data"]["groups"][a]["cache_hits"] == 0
    if not legacy:
        assert plugin.store.config(a)["notice_cooldown"] == 25
        assert plugin.store.config(a)["words"] == ["保留已有规则"]
    if not with_adapter:
        current = per_group["data"]["groups"][a]
        assert "history" not in current
        assert current["effective"]["review_users"] == []
        assert current["effective"]["debug_mode"] is False
        assert plugin.router.targets(10001, 12345) == {-12345}
        update = await request(
            dict(
                action="save",
                scope=a,
                rev=current["rev"],
                values=current["values"]
                | {"debug_mode": True, "review_mode": "current"},
            )
        )
        assert update["status"] == "ok"
        assert not plugin.store.config(b)["debug_mode"]
        print("分群配置、模板引用、默认审核目标和调试开关检查通过")
        return
    notice = Event(
        dict(
            post_type="notice",
            notice_type="group_increase",
            sub_type="approve",
            self_id=10001,
            group_id=12345,
            user_id=10003,
            operator_id=10001,
            time=12345,
        )
    )
    event = adapter.create_event(await adapter.convert_message(notice))
    await plugin.notices(event)
    assert not sent
    with patch.dict(
        plugin.config, dict(emergency_stop=False, dry_run=False, auto_groups=[a])
    ):
        await plugin.notices(event)
        await plugin.notices(event)
    assert (
        len(sent) == 1 and sent[0]["self_id"] == 10001 and sent[0]["group_id"] == 12345
    )
    assert sent[0]["message"] == [
        {"type": "text", "data": {"text": "欢迎 "}},
        {"type": "at", "data": {"qq": "10003"}},
        {"type": "text", "data": {"text": "\n"}},
        {"type": "text", "data": {"text": preset["public"]}},
    ]
    print("已通过规则模板引用、草稿隔离和本群欢迎语展开检查")
    print("已通过分群通知、模拟静默、真实适配器的提及消息与重复事件检查")
    query = Event(
        dict(
            post_type="message",
            message_type="group",
            self_id=10001,
            group_id=12345,
            user_id=71111,
            message_id=401,
            sender=dict(user_id=71111, card="联调管理员"),
            message=[
                dict(type="at", data={"qq": "10001"}),
                dict(type="text", data={"text": " 发送群聊统计 2020-02-29"}),
            ],
        )
    )
    incoming = adapter.create_event(await adapter.convert_message(query))
    with patch.dict(
        plugin.config, dict(emergency_stop=False, dry_run=False, auto_groups=[])
    ):
        replies = [r async for r in plugin.assistant(incoming)]
        assert len(replies) == 1 and incoming.is_stopped()
        await incoming.send(replies[0])
    assert (
        len(sent) == 2 and sent[1]["self_id"] == 10001 and sent[1]["group_id"] == 12345
    )
    picture = sent[1]["message"]
    assert len(picture) == 1 and picture[0]["type"] == "image"
    payload = picture[0]["data"]["file"]
    assert payload.startswith("base64://") and base64.b64decode(
        payload[9:], validate=True
    ).startswith(b"\x89PNG")
    print("已通过统计指令从群消息到 OneBot 原群单张图片的完整检查")

    # 同一条 OneBot 消息的文字可被表情分段。按真实转换结果送审，不能提前撤回。
    async def group_message(uid, mid, parts, *, wake=False):
        raw = Event(
            dict(
                post_type="message",
                message_type="group",
                self_id=10001,
                group_id=12345,
                user_id=uid,
                message_id=mid,
                sender=dict(user_id=uid, card="联调成员"),
                message=parts,
            )
        )
        event = adapter.create_event(await adapter.convert_message(raw))
        if wake:
            from astrbot.core.pipeline.waking_check.stage import WakingCheckStage

            stage = WakingCheckStage()
            pipeline = MagicMock()
            pipeline.astrbot_config = dict(platform_settings={}, admins_id=["71115"])
            pipeline.plugin_manager.context.get_config.return_value = dict(
                wake_prefix=["/", "小七"], plugin_set=[NAME]
            )
            await stage.initialize(pipeline)
            with patch.object(stage._umo_auto_name_recorder, "schedule"):
                await stage.process(event)
            assert event.get_extra("_consumed_wake_prefix") == "小七"
            assert event.is_admin() == (uid == 71115)
        replies = [response async for response in plugin.assistant(event)]
        if wake:
            assert event.is_stopped() and event.call_llm is False
        return replies

    with patch.dict(
        plugin.config, dict(emergency_stop=False, dry_run=False, auto_groups=[a])
    ):
        parts = [
            dict(type="text", data={"text": "加 我，帶你玩網"}),
            dict(type="face", data={"id": "14"}),
            dict(type="text", data={"text": "賭"}),
        ]
        assert not await group_message(71112, -402, parts)
        assert len(sent) == 3 and sent[-1]["group_id"] == 12345
        notification = sent[-1]["message"]
        assert notification[0] == dict(type="reply", data=dict(id="-402"))
        assert [p["data"]["qq"] for p in notification if p["type"] == "at"] == ["71112"]
        assert len(plugin.router.flags) == 1
        key = next(iter(plugin.router.flags))
        assert not await group_message(71112, -402, parts)
        assert len(sent) == 3
        replies = await group_message(
            71111,
            403,
            [
                dict(type="at", data={"qq": "10001"}),
                dict(type="text", data={"text": " 正常 " + key}),
            ],
        )
        assert replies and "保留原消息" in replies[0].chain[0].text
        assert plugin.router.queue.get(key, 10001, 12345, "message")[0] == "done"
        repeated = await group_message(
            71111,
            404,
            [
                dict(type="at", data={"qq": "10001"}),
                dict(type="text", data={"text": " 违规 " + key}),
            ],
        )
        assert "请勿重复审核" in repeated[0].chain[0].text
        assert len(sent) == 3
    print("已通过 QQ 表情分段、原群引用、去重和正常放行检查")
    test_removals = True
    with patch.dict(
        plugin.config,
        {
            "emergency_stop": False,
            "dry_run": False,
            "auto_groups": [],
            "risk_permissions": [a + ":kick", a + ":blacklist"],
        },
    ):

        def parts_for(cmd, uid=None):
            chain = [
                {"type": "at", "data": {"qq": "10001"}},
                {"type": "text", "data": {"text": " " + cmd + " "}},
            ]
            if uid:
                chain.append({"type": "at", "data": {"qq": str(uid)}})
            return chain

        def named_kick(uid):
            return [
                dict(type="text", data={"text": "小七，踢人 "}),
                dict(type="at", data={"qq": str(uid)}),
            ]

        with patch.dict(plugin.config, risk_permissions=[]):
            denied = await group_message(71115, 499, named_kick(72000), wake=True)
            assert "本群未开放「踢人」" in denied[0].chain[0].text and not removals
        denied = await group_message(71116, 498, named_kick(72000), wake=True)
        assert "权限不足" in denied[0].chain[0].text and not removals
        for i in range(5):
            replies = await group_message(
                71115 if i == 0 else 71111,
                500 + i,
                named_kick(72000)
                if i == 0
                else parts_for("踢人" if i < 4 else "拉黑", 72000 + i),
                wake=i == 0,
            )
            assert "已执行" in replies[0].chain[0].text
        assert [p["user_id"] for p in removals] == list(range(72000, 72005))
        assert all(not p["reject_add_request"] for p in removals[:4])
        assert removals[-1]["reject_add_request"]
        assert len(sent) == 3
        assert not await group_message(71111, 505, named_kick(72005), wake=True)
        assert len(removals) == 5 and len(sent) == 4
        assert sent[-1]["group_id"] == 12345 and sent[-1]["self_id"] == 10001
        assert sent[-1]["message"][0] == {"type": "at", "data": {"qq": "71113"}}
        assert "恢复踢人" in sent[-1]["message"][1]["data"]["text"]
        denied = await group_message(71111, 506, parts_for("恢复踢人"))
        assert "只有本群 QQ 群主" in denied[0].chain[0].text
        unlocked = await group_message(71113, 507, parts_for("恢复踢人"))
        assert "已解除" in unlocked[0].chain[0].text
        assert not await group_message(71111, 505, parts_for("踢人", 72005))
        assert len(removals) == 5
        assert await group_message(71111, 508, parts_for("踢人", 72005))
        assert len(removals) == 6 and len(sent) == 4
    test_removals = False
    print("AstrBot 管理员文字唤醒和 QQ 管理员真实提及共用授权、限额和去重检查通过")
    print("已通过真实适配器的免理由移出、共用额度、群主提及、恢复和旧消息去重检查")
    rev, original = plugin.store.current(a)
    plugin.store.save(
        a,
        rev,
        original
        | dict(
            join_mode="rules", join_human=True, join_allow=["联调申请"], join_level=8
        ),
    )
    raw = Event(
        dict(
            post_type="request",
            request_type="group",
            sub_type="add",
            self_id=10001,
            group_id=12345,
            user_id=71114,
            comment="联调申请",
            flag="test-join-profile",
        )
    )
    with patch.dict(
        plugin.config, dict(emergency_stop=False, dry_run=False, auto_groups=[a])
    ):
        event = adapter.create_event(await adapter.convert_message(raw))
        await plugin.notices(event)
        await plugin.notices(event)
    assert len(sent) == 5 and sent[-1]["group_id"] == 12345
    notification = sent[-1]["message"]
    assert all(
        s in notification
        for s in ("青石", "7 级", "性别　男", "联调申请", "未达到自动通过所需的 8 级")
    )
    assert "test-join-profile" not in notification
    assert "命中硬规则「通过回答」第 1 条" in notification
    plugin.review.joined(10001, 12345, 71114, {})
    assert not plugin.review.pending
    join_actions.clear()
    plugin.store.save(
        a,
        plugin.store.current(a)[0],
        original
        | {
            "join_mode": "rules",
            "join_allow": ["联调申请"],
            "join_level": 7,
            "join_result_notice": True,
        },
    )
    auto = Event(
        {
            "post_type": "request",
            "request_type": "group",
            "sub_type": "add",
            "self_id": 10001,
            "group_id": 12345,
            "user_id": 71114,
            "comment": "联调申请",
            "flag": "test-join-result",
        }
    )
    with patch.dict(
        plugin.config, {"emergency_stop": False, "dry_run": False, "auto_groups": [a]}
    ):
        event = adapter.create_event(await adapter.convert_message(auto))
        await plugin.notices(event)
        await plugin.notices(event)
    assert join_actions == ["get_stranger_info", "set_group_add_request"]
    assert len(sent) == 6 and sent[-1]["group_id"] == 12345
    result = sent[-1]["message"]
    assert all(
        part in result
        for part in (
            "【入群审核结果】",
            "青石（QQ 71114）",
            "7 级",
            "性别　男",
            "入群申请　联调申请",
            "命中硬规则「通过回答」第 1 条",
            "已通过入群",
        )
    )
    assert not any(s in result for s in ("test-join-result", "15 分钟", "自动审核"))
    assert not plugin.review.pending
    print("入群结果复用申请人资料、硬规则命中条目和重复事件去重检查通过")
    plugin.store.save(a, plugin.store.current(a)[0], original)
    print(
        "已通过真实 aiocqhttp 入群事件、NapCat 数字在线状态、昵称等级性别和 8 级门槛检查"
    )
    other = await request(dict(action="manage", scope=b, enabled=True, role="member"))
    assert "error" in other["data"]
    adapter.bot._wsr_api_clients.clear()
    print("已通过双账号群发现、机器人身份、开关持久化写入与冲突检查")


async def check_review_reload(ctx, pm, account):
    """由真正的 AstrBot 重载插件，QQ 仅提供本地测试回包。"""
    import secrets

    plugin = ctx.get_registered_star(NAME).star_cls
    assert plugin.router.queue.stable
    bot, gid = map(int, account.split(":"))
    rev, saved = plugin.store.current(account)
    plugin.store.save(
        account,
        rev,
        saved
        | dict(
            join_mode="manual",
            join_human=True,
            join_result_notice=False,
            review_mode="current",
            review_group="",
            review_users=[],
            fixed_rules=[
                dict(
                    scene="message",
                    mode="template",
                    value="link",
                    action="human",
                    enabled=True,
                )
            ],
            recall=True,
            punish=False,
            message_human=True,
            exempt=[],
            words=[],
            builtin=False,
            points_enabled=False,
        ),
    )
    calls = []
    flag = secrets.token_hex(18)
    sent = []

    async def adapter(action, **kw):
        calls.append(action)
        if action == "get_group_member_info":
            return dict(kw, role="member" if kw["user_id"] == 10007 else "admin")
        if action == "get_stranger_info":
            return dict(user_id=10006, nickname="测试成员", qqLevel=36)
        if action == "send_group_msg":
            sent.append(kw["message"])
            return dict(message_id=-900 - calls.count("send_group_msg"))
        if action == "delete_msg":
            assert kw["message_id"] == 236
            return {}
        if action == "set_group_add_request":
            assert kw["flag"] == flag and kw["approve"]
            return {}
        raise AssertionError(action)

    await plugin.review.receive(adapter, bot, gid, 10006, flag, "普通申请")
    await plugin.store.process(
        adapter, plugin.config, bot, gid, 10007, 236, "https://example.org/offer"
    )
    assert calls.count("send_group_msg") == 2
    queued = (next(iter(plugin.review.pending)), next(iter(plugin.router.flags)))
    assert len(sent) == 2 and isinstance(sent[0], str)
    assert sent[1][0] == dict(type="reply", data=dict(id="236"))
    assert [p["data"]["qq"] for p in sent[1] if p["type"] == "at"] == ["10007"]
    assert len([p for p in sent[1] if p["type"] == "image"]) == 1
    assert any(p["type"] == "text" and queued[1] in p["data"]["text"] for p in sent[1])
    before = list(calls)
    assert (await pm.reload(NAME))[0]
    fresh = ctx.get_registered_star(NAME).star_cls
    assert plugin is not fresh and before == calls
    assert queued[0] in fresh.review.pending and queued[1] in fresh.router.flags
    for i, word in enumerate(("通过", "违规")):
        # 入群由群管理员处理。消息由仅有 AstrBot 管理员身份的原发言人自审。
        reviewer = 10002 if i == 0 else 10007
        args = fresh.router.quoted(
            bot, gid, reviewer, [("reply", str(-901 - i)), ("text", word)]
        )
        assert args == [word, queued[i]]
        if i:
            denied = await fresh.router.handle(adapter, bot, gid, reviewer, args, 490)
            assert "普通成员" in denied and "delete_msg" not in calls
        await fresh.router.handle(
            adapter, bot, gid, reviewer, args, 500 + i, astrbot_admin=bool(i)
        )
        again = await fresh.router.handle(adapter, bot, gid, 10002, args, 600 + i)
        assert "重复" in again
    assert calls.count("delete_msg") == 1 and calls.count("set_group_add_request") == 1
    assert calls.count("send_group_msg") == 2
    fresh.store.save(account, fresh.store.current(account)[0], saved)
    print("审核重载、引用、原群管理员入群审核、AstrBot 管理员自审及单次撤回通过")


async def check_runtime(ctx, pm, request, account):
    """经 AstrBot 的真实扩展路由写配置，在隔离目录重载验证。不请求 QQ 或模型。"""
    from astrbot.core.provider.entities import ProviderMeta

    plugin = ctx.get_registered_star(NAME).star_cls
    original = dict(plugin.config)
    path = Path(plugin.config.config_path)
    meta = ProviderMeta(id="test/local", model="text-small", type="local")
    other = ProviderMeta(id="test/group", model="group-review", type="local")
    ctx.provider_manager.provider_insts = [
        SimpleNamespace(meta=lambda: meta),
        SimpleNamespace(meta=lambda: other),
    ]

    async def options():
        return (await request(dict(action="runtime_options", scope=account)))["data"]

    async def save(current, **patch):
        body = dict(
            action="runtime_save",
            scope=account,
            revision=current["revision"],
            confirmed=True,
            patch=patch,
        )
        result = (await request(body))["data"]
        assert "error" not in result, result.get("error")
        assert "error" in (await request(body))["data"]
        return result["state"]

    data = await options()
    assert data["writable"] and data["values"]["mode"] == "stop"
    assert len(data["models"]) == 2 and "text-small" in data["models"][0]["label"]
    provider = data["models"][0]["value"]
    custom = data["models"][1]["value"]
    assert not data["values"]["group_provider"]
    assert not data["values"]["risk_kick"] and not data["values"]["whole_ban"]
    if not os.getenv("QGM_TEST_DISCOVERY"):
        diagnosis = (await request(dict(action="group_health", scope=account)))["data"]
        assert diagnosis["connection"] == "offline" and diagnosis["plugin"] == "unknown"
        assert diagnosis["model_calls"]["total"] == 0
    state = await save(
        data,
        mode="simulate",
        provider=provider,
        group_provider=custom,
        limit=15,
        triggers=["兼职"],
        auto=True,
        messages=True,
        semantic=True,
        whole_ban=True,
        risk_kick=True,
    )
    assert (
        not state["stop"] and state["simulate"] and state["checks"]["provider_loaded"]
    )
    assert plugin.config is plugin.semantic.config is plugin.review.config
    assert plugin.config["fallback_provider"] == meta.id
    assert plugin.config["group_providers"] == [account + "=" + other.id]
    assert plugin.semantic._provider(account, "join") == other.id
    assert plugin.semantic._provider(account, "verb") == meta.id
    assert dict(plugin.config) == json.loads(
        await asyncio.to_thread(path.read_text, "utf-8-sig")
    )
    worker = plugin.worker
    assert (await pm.reload(NAME))[0] and worker.done()
    fresh = await options()
    assert fresh["values"]["provider"] == provider
    assert fresh["values"]["group_provider"] == custom
    assert (
        ctx.get_registered_star(NAME).star_cls.semantic._provider(account, "message")
        == other.id
    )
    assert fresh["values"]["mode"] == "simulate" and fresh["values"]["limit"] == 15
    assert all(fresh["values"][key] for key in ("auto", "messages", "semantic"))
    assert fresh["values"]["risk_kick"] and fresh["values"]["whole_ban"]
    assert not fresh["values"]["risk_blacklist"]
    assert ctx.get_registered_star(NAME).star_cls.config["risk_permissions"] == [
        account + ":kick"
    ]
    live = await save(fresh, mode="live")
    assert not live["stop"] and not live["simulate"]
    assert not live["groups"][account]["checks"]["join_simulated"]
    await check_review_reload(ctx, pm, account)
    await save(await options(), mode="simulate")
    recovered = await save(
        await options(),
        mode="stop",
        provider="",
        group_provider="",
        limit=original["model_daily"],
        triggers=[],
        auto=False,
        messages=False,
        semantic=False,
        whole_ban=False,
        risk_kick=False,
    )
    assert recovered["stop"] and recovered["simulate"]
    assert dict(ctx.get_registered_star(NAME).star_cls.config) == original
    assert json.loads(await asyncio.to_thread(path.read_text, "utf-8-sig")) == original
    ctx.provider_manager.provider_insts = []
    print(
        "运行设置、默认与独立模型、按群授权、配置检查、磁盘写入和 AstrBot 重载检查通过"
    )


async def verify(root):
    from astrbot.core import astrbot_config, db_helper, sp
    from astrbot.core.star.context import Context
    from astrbot.core.star.star_manager import PluginManager
    from astrbot.dashboard.api.plugins import _call_plugin_extension
    from astrbot.dashboard.services.plugin_page_service import PluginPageService
    from starlette.requests import Request

    for folder in ("plugins", "config"):
        (root / "data" / folder).mkdir(parents=True, exist_ok=True)
    await db_helper.initialize()
    await sp.initialize()
    ctx = Context(
        asyncio.Queue(), astrbot_config, db_helper, *[MagicMock() for _ in range(8)]
    )
    pm = PluginManager(ctx, astrbot_config)
    assert (
        await asyncio.to_thread(Path(pm.plugin_store_path).resolve)
        == root / "data" / "plugins"
    )
    plugin_pages = PluginPageService(pm, config=astrbot_config)
    app = SimpleNamespace(
        state=SimpleNamespace(core_lifecycle=SimpleNamespace(star_context=ctx))
    )

    async def request(data=None):
        method = "POST" if data is not None else "GET"
        path = NAME + ("/action" if data is not None else "/state")

        async def receive():
            return {
                "type": "http.request",
                "body": json.dumps(data).encode(),
                "more_body": False,
            }

        req = Request(
            {
                "type": "http",
                "app": app,
                "method": method,
                "headers": [],
                "query_string": b"",
                "path": "/api/plug/" + path,
            },
            receive,
        )
        resp = await _call_plugin_extension(path, req, "local")
        if isinstance(resp, dict):
            return resp
        return json.loads(resp.body)

    with patch("astrbot.core.star.star_manager.Metric.upload", new_callable=AsyncMock):
        try:
            legacy = False
            old_template = None
            preserved = None
            previous_message = None
            compact_join = None
            prior_admin = None
            previous_rules = None
            rules_scope = "10002:45678"

            async def inspect_member(action, **params):
                assert params["group_id"] == 12345
                info = dict(group_id=12345, user_id=71111, role="member", card="小林")
                if action == "get_group_member_list":
                    return [info]
                assert action == "get_group_member_info" and params["user_id"] == 71111
                return info

            for version in (0, 1):
                archive = root / "package.zip"
                build(archive, version)
                info = await pm.install_plugin_from_file(str(archive))
                assert info and info["name"] == NAME
                meta = ctx.get_registered_star(NAME)
                assert meta.initialized and meta.activated and not pm.failed_plugin_dict
                assert (
                    meta.author == "Q-Feng-Q" and meta.plugin_id == "q-feng-q/" + NAME
                )
                print("安装完成", meta.plugin_id, meta.version)
                assert [
                    p.name for p in await plugin_pages.discover_plugin_pages(meta)
                ] == ["manager"]
                html = (
                    Path(pm.plugin_store_path) / NAME / "views/manager/index.html"
                ).read_text("utf8")
                processed = plugin_pages.process_plugin_page_html(html, theme="dark")
                assert "bridge-sdk.js" in processed and 'data-theme="dark"' in processed
                assert meta.version in html
                if version:
                    plugin_root = Path(pm.plugin_store_path) / NAME
                    assert (plugin_root / "fonts" / "QGroupStatsSC.ttf").is_file()
                    assert (plugin_root / "fonts" / "OFL.txt").is_file()
                    for asset in (
                        "stats.js",
                        "stats.css",
                        "drafts.js",
                        "runtime.js",
                        "health.js",
                        "runtime.css",
                        "admins.js",
                        "review-texts.js",
                        "review-texts.css",
                    ):
                        assert (plugin_root / "views" / "manager" / asset).is_file()
                result = await request()
                assert result["status"] == "ok"
                data = result["data"]
                if version and previous_rules:
                    plugin = meta.star_cls
                    assert plugin.store.current(rules_scope) == (1, previous_rules)
                    params = dict(
                        action="template_diff",
                        family="general",
                        values=previous_rules,
                        rev=1,
                        shared_rev=1,
                    )
                    delta = plugin.panel.library.preview(rules_scope, params)
                    additions = [r for r in delta["rows"] if r["status"] == "新增"]
                    assert len(additions) == 12 and delta["local"] == 1
                    picked = next(
                        r["ref"]
                        for r in additions
                        if r["part"] == "群消息" and "赌博邀约" in r["latest"]
                    )
                    preview = plugin.panel.library.preview(
                        rules_scope, dict(params, template="general", items=[picked])
                    )
                    merged = preview["patch"]["fixed_rules"]
                    assert merged[:-1] == previous_rules["fixed_rules"]
                    assert merged[-1]["value"] == "gambling_lure"
                    assert merged[-1]["action"] == "human"
                    assert plugin.store.current(rules_scope) == (1, previous_rules)
                    print("已通过旧群规则不变、模板差异和逐条引入新增项检查")
                if version and preserved:
                    # 升级时沿用旧版的实际配置，读到旧值之后才还原本测试的空群基线。
                    cfg = meta.star_cls.config
                    for key, expected in preserved.items():
                        assert cfg[key] == expected
                    account = "10001:12345"
                    if prior_admin:
                        roster = (
                            await request(dict(action="plugin_admins", scope=account))
                        )["data"]
                        assert roster["rev"] == prior_admin["rev"]
                        assert [row["qq"] for row in roster["members"]] == ["71111"]
                        removed = await request(
                            dict(
                                action="plugin_admin_change",
                                scope=account,
                                enabled=False,
                                confirmed=True,
                                qq="71111",
                                rev=roster["rev"],
                            )
                        )
                        assert not removed["data"]["members"]
                        print("机器人管理员更名后保留旧授权，后台撤销检查通过")
                    assert data["groups"][account]["checks"]["semantic"]
                    assert not data["groups"][account]["checks"]["auto"]
                    runtime = (
                        await request(dict(action="runtime_options", scope=account))
                    )["data"]
                    assert runtime["values"]["mode"] == "stop"
                    assert runtime["values"]["limit"] == 18
                    assert runtime["values"]["provider"] == "missing"
                    cleared = await request(
                        dict(
                            action="runtime_save",
                            scope=account,
                            confirmed=True,
                            revision=runtime["revision"],
                            patch=dict(semantic=False, provider="", limit=30),
                        )
                    )
                    assert "error" not in cleared["data"]
                    disabled = await request(
                        dict(action="manage", scope=account, enabled=False)
                    )
                    assert "error" not in disabled["data"]
                    data = (await request())["data"]
                    print("旧版群管理范围、急停、模型授权及额度升级保留检查通过")
                assert (
                    data["stop"] and data["simulate"] and list(data["groups"]) == ["*"]
                )
                assert data["groups"]["*"]["rev"] == version + int(legacy)
                assert len(ctx.registered_web_apis) == 2
                if not version:
                    # 用旧版插件自己的面板接口保存文案，不假设旧版支持卡片。
                    if (
                        Path(pm.plugin_store_path) / NAME / "review_texts.py"
                    ).is_file():
                        previous_message = "升级前的文案 {提及} {消息摘要}"
                        changes = dict(message=dict(rev=0, text=previous_message))
                        templates = (
                            await request(dict(action="review_templates", scope="*"))
                        )["data"]["items"]
                        old_join = next(
                            x["default"] for x in templates if x["kind"] == "join"
                        )
                        if "{性别}" not in old_join:
                            compact_join = old_join.replace("\n\n", "\n")
                            changes["join"] = dict(rev=0, text=compact_join)
                        previous = await request(
                            dict(
                                action="review_templates_save",
                                scope="*",
                                changes=changes,
                            )
                        )
                        assert "error" not in previous["data"]
                    with meta.star_cls.store.db() as db:
                        db.execute(
                            "INSERT INTO daily VALUES(?,?,?,?)",
                            ("10001:12345", "2020-02-29", 71111, 13),
                        )
                    legacy = "notice_fields" not in data
                    initial = {"stats": True}
                    if legacy:
                        initial.update(welcome="旧版欢迎 {qq}", farewell="旧版退群提示")
                        meta.star_cls.store.save(
                            "10001:12345", 0, {"farewell": "本群退群提示"}
                        )
                    else:
                        meta.star_cls.store.save(
                            "10001:12345",
                            0,
                            dict(
                                welcome="本群欢迎 {提及}",
                                notice_cooldown=25,
                                words=["保留已有规则"],
                            ),
                        )
                    saved = await request(
                        dict(action="save", scope="*", rev=0, values=initial)
                    )
                    assert saved["status"] == "ok"
                    assert saved["data"]["groups"]["*"]["rev"] == 1
                    if meta.version == "v0.23.0":
                        # 用上一版自己的规则和来源记录，验证升级时只提示新增项。
                        plugin = meta.star_cls
                        prior = plugin.panel.library.preview(
                            rules_scope,
                            dict(
                                action="quote_template",
                                template="general",
                                parts=["message", "join"],
                                rev=0,
                                shared_rev=1,
                                values={},
                            ),
                        )
                        previous_rules = prior["patch"]
                        previous_rules["fixed_rules"][0]["enabled"] = False
                        plugin.store.save(
                            rules_scope,
                            0,
                            previous_rules,
                            sources=[prior["receipt"]],
                            shared_rev=1,
                        )
                    if not legacy and hasattr(meta.star_cls.panel, "library"):
                        # 仅在临时实例的内存中选中来源群，升级时仍从未管理群的状态开始。
                        cfg = meta.star_cls.config
                        old_groups = cfg["enabled_groups"]
                        cfg["enabled_groups"] = ["10001:12345"]
                        try:
                            snapshot = await request(
                                dict(
                                    action="create_template",
                                    scope="10001:12345",
                                    name="跨版本群规",
                                    rev=1,
                                    shared_rev=1,
                                )
                            )
                            old_template = snapshot["data"]["template"]
                        finally:
                            cfg["enabled_groups"] = old_groups
                        preserved = dict(
                            enabled_groups=["10001:12345"],
                            semantic_groups=["10001:12345"],
                            emergency_stop=True,
                            dry_run=True,
                            fallback_provider="test/retired",
                            model_daily=18,
                        )
                        cfg.update(preserved)
                        cfg.save_config()
                        if hasattr(meta.star_cls.store, "admins"):
                            scope = "10001:12345"
                            directory = meta.star_cls.panel.directory
                            directory.calls[scope] = inspect_member
                            directory.platforms[scope] = {"test"}
                            prior_admin = (
                                await request(
                                    dict(
                                        action="plugin_admin_change",
                                        scope=scope,
                                        enabled=True,
                                        confirmed=True,
                                        qq="71111",
                                        rev=0,
                                    )
                                )
                            )["data"]
                            assert prior_admin["members"][0]["qq"] == "71111"
                    worker = meta.star_cls.worker
                else:
                    assert worker.done()
                    assert data["groups"]["*"]["effective"]["stats"]
                    assert data["checks"]["invalid"] == []
                    assert not data["checks"]["provider"]
                    # 即使直接调用插件的 Web API 也没有批准或拒绝入口。
                    assert (await request(dict(action="pass", scope="*")))[
                        "status"
                    ] == "error"
                    assert (await request(dict(action="reject", scope="*")))[
                        "status"
                    ] == "error"
            # 在没有任何管理群的情况下，通过已安装插件的接口独立维护模板。
            if old_template:
                assert data["rule_templates"][old_template]["words"] == ["保留已有规则"]
                edited = await request(
                    dict(
                        action="save_template",
                        scope="*",
                        template=old_template,
                        name="跨版本群规",
                        values={"words": ["新版规则"]},
                    )
                )
                new_template = edited["data"]["template"]
                assert old_template not in edited["data"]["rule_templates"]
                assert edited["data"]["rule_templates"][new_template]["words"] == [
                    "新版规则"
                ]
                print("旧版自定义模板升级、编辑与原群隔离检查通过")
            template_result = await request(
                dict(
                    action="save_template",
                    scope="*",
                    name="公共约定",
                    values={"group_rules": "共同交流"},
                )
            )
            template_key = template_result["data"]["template"]
            assert (await request())["data"]["groups"] == data["groups"]
            wrong_scope = await request(
                dict(
                    action="quote_template",
                    scope="*",
                    template=template_key,
                    parts=["public"],
                )
            )
            assert "error" in wrong_scope["data"]
            await check_group_management(ctx, request, legacy)
            account = "10001:12345"
            cfg = meta.star_cls.config
            original = dict(cfg)
            access = dict(
                action="model_access", scope=account, enabled=True, expected=False
            )
            grant = (await request(access))["data"]
            assert grant["semantic"] is True and grant["audit"][0][4] == "grant_model"
            assert dict(cfg) == original | {"semantic_groups": [account]}
            assert "error" in (await request(access))["data"]
            review_options = dict(action="review_templates", scope="*")
            entries = (await request(review_options))["data"]["items"]
            message = next(x for x in entries if x["kind"] == "message")
            join = next(x for x in entries if x["kind"] == "join")
            assert "{性别}" in join["default"]
            receipt = next(x for x in entries if x["kind"] == "join_result")
            assert "{审核结论}" in receipt["text"] and "{申请内容}" in receipt["text"]
            example = (
                await request(
                    {
                        "action": "review_template_preview",
                        "scope": "*",
                        "kind": "join_result",
                        "target": "current",
                        "text": receipt["text"],
                        "example": "assistant",
                    }
                )
            )["data"]["parts"][0]["text"]
            assert "山茶" in example and example.endswith("群助手判断通过。")
            assert "LLM" not in example and "命中硬规则" not in example
            if compact_join:
                assert join["rev"] == 2 and join["text"] == join["default"].replace(
                    "\n\n", "\n"
                )
                with meta.star_cls.store.db() as db:
                    assert (
                        db.execute(
                            "SELECT body FROM review_templates WHERE kind='join' AND rev=1"
                        ).fetchone()[0]
                        == compact_join
                    )
                print("旧版紧凑入群文案保留排版、补齐性别并保留原文通过")
            if previous_message:
                assert (
                    message["layout"] == "text" and message["text"] == previous_message
                )
                change = dict(
                    text=message["default"], rev=message["rev"], layout="card"
                )
                saved = await request(
                    dict(
                        action="review_templates_save",
                        scope="*",
                        changes=dict(
                            message=change,
                            join=dict(rev=join["rev"], text=join["default"]),
                        ),
                    )
                )
                entries = saved["data"]["items"]
                message = next(x for x in entries if x["kind"] == "message")
            assert message["layout"] == "card"
            sample = (
                await request(
                    dict(
                        action="review_template_preview",
                        scope="*",
                        kind="message",
                        target="current",
                        text=message["text"],
                        layout=message["layout"],
                    )
                )
            )["data"]
            assert (
                not sample["fallback"]
                and sum(p["mention"] for p in sample["parts"]) == 1
            )
            picture = next(item["image"] for item in sample["parts"] if "image" in item)
            assert base64.b64decode(picture, validate=True).startswith(
                b"\x89PNG\r\n\x1a\n"
            )
            print("群消息审核样式升级、恢复卡片、面板实图和真实提及检查通过")
            assert len(entries) == 13 and all(
                item["text"] == item["default"] for item in entries
            )
            review_text = (
                "入群待审核 {昵称}（QQ {QQ}）\n{等级} · {性别} · {申请内容}\n{原因}"
            )
            join_rev = next(x["rev"] for x in entries if x["kind"] == "join")
            update = dict(
                action="review_templates_save",
                scope="*",
                changes=dict(join=dict(rev=join_rev, text=review_text)),
            )
            assert "error" not in (await request(update))["data"]
            assert (await request(update))["data"]["code"] == "conflict"
            sample = (
                await request(
                    dict(
                        action="review_template_preview",
                        scope="*",
                        kind="join",
                        text=review_text,
                    )
                )
            )["data"]
            assert (
                "山茶" in sample["parts"][0]["text"]
                and "32 级 · 女" in sample["parts"][0]["text"]
                and "无法自主判断" in sample["parts"][0]["text"]
            )

            directory = meta.star_cls.panel.directory
            directory.calls[account] = inspect_member
            directory.platforms[account] = {"test"}
            roster = dict(action="plugin_admins", scope=account)
            empty = (await request(roster))["data"]
            assert not empty["members"]
            admin_change = dict(
                action="plugin_admin_change",
                scope=account,
                enabled=True,
                confirmed=True,
                qq="71111",
                rev=empty["rev"],
            )
            saved_admins = (await request(admin_change))["data"]
            assert saved_admins["members"][0]["qq"] == "71111"
            assert (await request(roster))["data"]["members"][0]["name"] == "小林"
            assert "error" in (await request(admin_change))["data"]
            assert "error" in (await request(dict(admin_change, scope="*")))["data"]
            worker = meta.star_cls.worker
            assert (await pm.reload(NAME))[0] and worker.done()
            reloaded_admins = (await request(roster))["data"]
            assert reloaded_admins["members"][0]["qq"] == "71111"
            assert reloaded_admins["rev"] == saved_admins["rev"]
            revoke = dict(admin_change, enabled=False, rev=reloaded_admins["rev"])
            assert not (await request(revoke))["data"]["members"]
            print("机器人管理员授权、重载、并发保护、撤销和群范围检查通过")
            restored = (await request(review_options))["data"]["items"]
            assert (
                next(x["layout"] for x in restored if x["kind"] == "message") == "card"
            )
            assert (
                next(x["text"] for x in restored if x["kind"] == "join") == review_text
            )
            print("全局审核文案、预览、并发保护和重载保留检查通过")
            assert len(ctx.registered_web_apis) == 2
            state = (await request())["data"]
            assert state["rule_templates"][template_key]["public"] == "共同交流"
            if old_template:
                assert state["rule_templates"][new_template]["words"] == ["新版规则"]
            reloaded = state["groups"]["10001:12345"]["effective"]
            total = await request(
                dict(action="stats_view", scope="10001:12345", period="总")
            )
            # 协议联调另含一条复核后放行的发言，重复事件和管理回执都不重复计数。
            assert total["data"]["data"]["total"] == 13 + bool(
                os.getenv("QGM_TEST_DISCOVERY")
            )
            assert total["data"]["data"]["start"] == "2020-02-29"
            assert "友善交流" in reloaded["group_rules"]
            assert (
                reloaded["fixed_rules"] == state["rule_templates"]["general"]["message"]
            )
            assert not reloaded["punish"] and not reloaded["recall"]
            assert state["groups"][account]["checks"]["semantic"]
            revoked = await request(dict(access, enabled=False, expected=True))
            assert revoked["data"]["semantic"] is False
            assert revoked["data"]["audit"][0][4] == "revoke_model"
            assert dict(ctx.get_registered_star(NAME).star_cls.config) == original
            assert not (await request())["data"]["groups"][account]["checks"][
                "semantic"
            ]
            print("分群模型授权、重复提交保护、重载与撤销检查通过")
            await check_runtime(ctx, pm, request, account)
            if not os.getenv("QGM_TEST_DISCOVERY"):
                assert reloaded["debug_mode"] and reloaded["review_mode"] == "current"
                assert reloaded["review_users"] == []
            disabled = await request(
                dict(action="manage", scope="10001:12345", enabled=False)
            )
            assert list(disabled["data"]["groups"]) == ["*"]
            worker = ctx.get_registered_star(NAME).star_cls.worker
            await pm.turn_off_plugin(NAME)
            print(
                "停用后任务已停止",
                worker.done(),
                "剩余注册接口",
                len(ctx.registered_web_apis),
            )
            assert worker.done()
            assert not ctx.registered_web_apis
            assert (await request())["status"] == "error"
            assert (await request(dict(action="save", scope="*", rev=1, values={})))[
                "status"
            ] == "error"
            await pm.turn_on_plugin(NAME)
            assert list((await request())["data"]["groups"]) == ["*"]
            assert (await request())["data"]["groups"]["*"]["rev"] == 1 + int(legacy)
            restarted = (await request(review_options))["data"]["items"]
            assert (
                next(x["text"] for x in restarted if x["kind"] == "join") == review_text
            )
            await pm.uninstall_plugin(NAME, delete_config=False, delete_data=False)
            assert (await request())["status"] == "error"
            assert (root / "data" / "plugin_data" / NAME / "community.db").is_file()
            assert (root / "data" / "config" / f"{NAME}_config.json").is_file()
            print("管理面板读写、覆盖升级、重载、停启和保留数据卸载均通过")
        finally:
            await db_helper.engine.dispose()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="qgm-astrbot-") as folder:
        root = Path(folder).resolve()
        import secrets

        os.environ["QGM_REVIEW_SECRET"] = secrets.token_urlsafe(32)
        os.environ["ASTRBOT_ROOT"] = str(root)
        sys.path.insert(0, str(root))
        asyncio.run(verify(root))
