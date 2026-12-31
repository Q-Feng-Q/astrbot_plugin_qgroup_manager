"""每个阶段由单独的 Python 解释器运行，只有临时 SQLite 数据和测试进程配置共享。"""

import asyncio
import secrets
import sys
from pathlib import Path

from test_review_flows import (
    ADMIN,
    BOT,
    GROUP,
    SCOPE,
    USER,
    Community,
    Manager,
    Review,
    ReviewFixture,
    Router,
)


async def run(stage, folder):
    t = ReviewFixture()
    t.config = dict(
        enabled_groups=[SCOPE],
        auto_groups=[SCOPE],
        message_groups=[SCOPE],
        emergency_stop=False,
        dry_run=False,
    )
    t.store = Community(folder / "community.db")
    t.manager = Manager(folder / "audit.db")
    t.review = Review(t.store, t.manager, t.config)
    t.roles = {BOT: "admin", USER: "member", ADMIN: "admin"}
    t.profile = dict(user_id=USER, nickname="测试申请人")
    t.calls = []
    t.fail_actions = set()
    t.router = t.store.router = t.review.router = t.manager.router = Router(t)
    assert t.router.queue.stable and not t.calls
    if stage == "create":
        await t.join(id=secrets.token_hex(20))
        await t.flag(mid=-712)
        assert len(t.sends()) == 2
    elif stage == "reply":
        assert len(t.review.pending) == len(t.router.flags) == 1
        for mid, word in [("-889", "通过"), ("-890", "违规")]:
            args = t.router.quoted(BOT, GROUP, ADMIN, [("reply", mid), ("text", word)])
            assert args and args[0] == word
            await t.router.handle(t.call, BOT, GROUP, ADMIN, args, 12)
        assert len(t.actions("set_group_add_request")) == 1
        assert t.actions("delete_msg") == [dict(message_id=-712)]
        assert len(t.actions("set_group_ban")) == 1
        assert not t.sends()
    elif stage == "verify":
        assert not t.review.pending and not t.router.flags
        with t.store.db() as db:
            assert db.execute(
                "SELECT count(*) FROM review_tasks WHERE state='done' AND payload IS NULL"
            ).fetchone() == (2,)
        assert not t.calls
    else:
        raise ValueError("未知测试阶段")


if __name__ == "__main__":
    asyncio.run(run(sys.argv[1], Path(sys.argv[2])))
