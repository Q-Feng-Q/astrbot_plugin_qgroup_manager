"""保留成员头衔申请、显式内容复核及升级前的待办，过期和已领取任务不可重放。"""

import secrets
import sqlite3
import time
from contextlib import closing

LABELS = {"lock": "全群禁言", "unlock": "解除全群禁言"}
DECISIONS = {"approve": "claimed", "reject": "rejected", "ignore": "ignored"}


class Approvals:
    def __init__(self, path):
        self.path = path

    @staticmethod
    def migrate(db):
        db.execute("""CREATE TABLE IF NOT EXISTS approvals(
                id TEXT PRIMARY KEY, bot INTEGER, gid INTEGER, requester INTEGER,
                operation TEXT, reason TEXT, expires INTEGER, state TEXT,
                source TEXT UNIQUE, reviewer INTEGER, decision TEXT UNIQUE)""")

    def create(self, bot, gid, actor, op, reason, source):
        key = secrets.token_hex(6)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                "UPDATE approvals SET state='expired' WHERE state='waiting' AND expires<=?",
                (int(time.time()),),
            )
            # 崩溃后不重放。给临近过期才领取的写操作额外留出超时窗口。
            db.execute(
                "UPDATE approvals SET state='unconfirmed' WHERE state='claimed' AND expires<?",
                (int(time.time()) - 60,),
            )
            if db.execute(
                """SELECT 1 FROM approvals WHERE bot=? AND gid=?
                          AND state IN ('waiting','claimed')""",
                (bot, gid),
            ).fetchone():
                return None
            row = db.execute(
                """INSERT OR IGNORE INTO approvals
                (id,bot,gid,requester,operation,reason,expires,state,source)
                VALUES(?,?,?,?,?,?,?,'waiting',?)""",
                (key, bot, gid, actor, op, reason, int(time.time()) + 900, source),
            )
            return key if row.rowcount else None

    def lookup(self, key, bot, gid):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute(
                """SELECT requester,operation,reason FROM approvals WHERE
                id=? AND bot=? AND gid=? AND state='waiting' AND expires>?""",
                (key, bot, gid, int(time.time())),
            ).fetchone()

    def has_source(self, request):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute(
                "SELECT 1 FROM approvals WHERE source=? OR decision=?", (request, request)
            ).fetchone() is not None

    def decide(self, key, bot, gid, actor, op, request):
        with closing(sqlite3.connect(self.path)) as db, db:
            return (
                db.execute(
                    """UPDATE OR IGNORE approvals SET state=?,reviewer=?,decision=?
                WHERE id=? AND bot=? AND gid=? AND state='waiting' AND expires>?
                AND requester<>? AND source<>?""",
                    (
                        DECISIONS[op],
                        actor,
                        request,
                        key,
                        bot,
                        gid,
                        int(time.time()),
                        actor,
                        request,
                    ),
                ).rowcount
                == 1
            )

    def complete(self, key, result):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE approvals SET state=? WHERE id=? AND state='claimed'", (result, key))
