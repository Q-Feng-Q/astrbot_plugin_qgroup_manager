"""QQ 复核任务。只有等待中的原任务能认领，重载不重放平台操作。"""

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
from collections.abc import Mapping

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

# 没有稳定密钥的独立测试环境仍可在同一进程内重建处理器。绝不回退到明文凭据。
_PROCESS_KEY = secrets.token_bytes(32)
CONTEXT = b"astrbot_plugin_qgroup_manager/qq-review/v1"
RECEIPT_TTL = 3600


class Refusal(str):
    """面向 QQ 的解释和可用于审计的简短原因分开，审计不包含原文或编号。"""

    def __new__(cls, reason, message, result="blocked"):
        value = super().__new__(cls, message)
        value.reason = reason
        value.result = result
        return value


def encode(value):
    return json.dumps(
        value, ensure_ascii=False, separators=(",", ":"), sort_keys=True
    ).encode()


def fingerprint(value):
    return hashlib.sha256(encode(value)).hexdigest()


def _installation_key(context):
    # 仅使用框架在内存中提供的实例配置，不自行读取文件或访问控制台。
    key = os.environ.get("QGM_REVIEW_SECRET")
    if (not key or len(key.strip()) < 16) and context is not None:
        try:
            config = context.get_config()
            dashboard = config.get("dashboard") if isinstance(config, Mapping) else None
            if isinstance(dashboard, Mapping):
                key = dashboard.get("jwt_secret")
        except Exception:
            key = None
    stable = isinstance(key, str) and len(key.strip()) >= 16
    root = key.encode() if stable else _PROCESS_KEY
    derived = HKDF(
        algorithm=hashes.SHA256(), length=64, salt=None, info=CONTEXT
    ).derive(root)
    return AESGCM(derived[:32]), derived[32:], stable


def migrate(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS review_tasks(
            ticket TEXT PRIMARY KEY, bot INTEGER NOT NULL, gid INTEGER NOT NULL,
            kind TEXT NOT NULL, subject INTEGER NOT NULL, expires INTEGER NOT NULL,
            state TEXT NOT NULL, payload BLOB);
        CREATE INDEX IF NOT EXISTS pending_review_due ON review_tasks(state,expires);
        CREATE TABLE IF NOT EXISTS review_seen(
            signature BLOB PRIMARY KEY, expires INTEGER NOT NULL);
        CREATE INDEX IF NOT EXISTS seen_review_due ON review_seen(expires);
    """)


class ReviewQueue:
    def __init__(self, store, context=None):
        self.store = store
        self._box, self._dedup, self.stable = _installation_key(context)

    def first_request(self, kind, bot, flag, ttl):
        """短期去重只保存不可用于审批的标记。平台重连时可能重发旧事件。"""
        signature = hmac.digest(self._dedup, encode([kind, bot, str(flag)]), "sha256")
        now = int(time.time())
        with self.store.db() as db:
            db.execute("DELETE FROM review_seen WHERE expires<=?", (now,))
            return (
                db.execute(
                    "INSERT OR IGNORE INTO review_seen VALUES(?,?)",
                    (signature, now + ttl),
                ).rowcount
                == 1
            )

    def add(self, ticket, bot, gid, kind, subject, expires, data):
        identity = (ticket, bot, gid, kind, subject, int(expires))
        payload = encode(data)
        # 群消息只持久化原消息 ID、规则摘要和必要的数值，不保存聊天内容。
        # 其他任务包含申请凭据或操作参数，始终使用认证加密绑定原群和任务。
        if kind != "message" or self.stable:
            nonce = secrets.token_bytes(12)
            payload = (
                b"\x01" + nonce + self._box.encrypt(nonce, payload, encode(identity))
            )
        with self.store.db() as db:
            db.execute(
                "INSERT INTO review_tasks VALUES(?,?,?,?,?,?,'waiting',?)",
                (*identity, payload),
            )

    def restore(self, *, friends=False):
        """仅解封等待中的记录。已认领、已过期或损坏的任务不重新取得执行权。"""
        with self.store.db() as db:
            rows = db.execute(
                """SELECT ticket,bot,gid,kind,subject,expires,payload
                FROM review_tasks WHERE state='waiting' AND expires>? AND (kind='friend')=?
                ORDER BY rowid""",
                (time.time(), friends),
            ).fetchall()
        for *identity, payload in rows:
            try:
                if not isinstance(payload, bytes) or not payload:
                    raise ValueError
                if payload[0] == 1:
                    raw = self._box.decrypt(
                        payload[1:13], payload[13:], encode(identity)
                    )
                elif (
                    not self.stable and identity[3] == "message" and payload[:1] == b"{"
                ):
                    raw = payload
                else:
                    raise ValueError
                data = json.loads(raw)
                if not isinstance(data, dict):
                    raise ValueError
            except (ValueError, TypeError, InvalidTag, RecursionError):
                self.discard(identity[0], "unreadable")
                continue
            yield (*identity, data)

    def get(self, ticket, bot, gid, kind):
        with self.store.db() as db:
            return db.execute(
                """SELECT state,subject,expires FROM review_tasks
                WHERE ticket=? AND bot=? AND gid=? AND kind=?""",
                (ticket, bot, gid, kind),
            ).fetchone()

    def claim(self, ticket, bot, gid, kind):
        """平台调用前先提交认领。崩溃或写请求结果未知时，禁止第二次执行。"""
        with self.store.db() as db:
            return (
                db.execute(
                    """UPDATE review_tasks SET state='running',
                    payload=CASE WHEN kind='message' THEN payload ELSE NULL END
                WHERE ticket=? AND bot=? AND gid=? AND kind=? AND state='waiting' AND expires>?""",
                    (ticket, bot, gid, kind, time.time()),
                ).rowcount
                == 1
            )

    def release_lookup(self, ticket):
        """仅身份预检阶段且尚未发出写请求时，可归还原任务，保留原时限。"""
        with self.store.db() as db:
            return (
                db.execute(
                    """UPDATE review_tasks SET state='waiting'
                WHERE ticket=? AND state='running' AND kind='message' AND expires>?""",
                    (ticket, time.time()),
                ).rowcount
                == 1
            )

    def complete(self, ticket, state="done"):
        with self.store.db() as db:
            db.execute(
                """UPDATE review_tasks SET state=?,payload=NULL
                WHERE ticket=? AND state='running'""",
                (state, ticket),
            )

    def discard(self, ticket, state):
        with self.store.db() as db:
            return (
                db.execute(
                    """UPDATE review_tasks SET state=?,payload=NULL
                WHERE ticket=? AND state='waiting'""",
                    (state, ticket),
                ).rowcount
                == 1
            )

    def expire(self):
        """撤销超时任务，清除密文。短期保留状态，仅用于解释旧通知。"""
        now = int(time.time())
        with self.store.db() as db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute(
                """SELECT bot,gid,kind,subject FROM review_tasks
                WHERE state='waiting' AND expires<=?""",
                (now,),
            ).fetchall()
            db.execute(
                """UPDATE review_tasks SET state='expired',payload=NULL
                WHERE state IN ('waiting','running') AND expires<=?""",
                (now,),
            )
            db.execute(
                "DELETE FROM review_tasks WHERE expires<=?", (now - RECEIPT_TTL,)
            )
            db.execute("DELETE FROM review_seen WHERE expires<=?", (now,))
        return rows

    @staticmethod
    def deactivate(db: sqlite3.Connection, bot, gid):
        db.execute("DELETE FROM review_tasks WHERE bot=? AND gid=?", (bot, gid))


def unavailable(state):
    if state == "joined":
        return Refusal(
            "申请人已入群", "QQ 已通知该成员入群，待办已关闭，无需再次审核。", "joined"
        )
    if state == "running":
        return Refusal(
            "已认领，结果待核实",
            "这条审核已被认领，可能仍在执行。请先查看 QQ 和操作审计，避免重复处理。",
            "unconfirmed",
        )
    if state == "unknown":
        return Refusal(
            "上次操作结果待核实",
            "上次处理结果未确认，请先在 QQ 核实，不会重复执行。",
            "unconfirmed",
        )
    if state == "done":
        return Refusal(
            "重复审核", "已有管理员处理了这条任务，请勿重复审核。", "skipped"
        )
    if state == "superseded":
        return Refusal(
            "申请已被替换", "申请人已重新提交，请处理最新的入群通知。", "superseded"
        )
    if state == "expired":
        return Refusal(
            "已超过有效期", "这条审核已过期，未执行。请核对原申请或消息。", "expired"
        )
    if state == "unreadable":
        return Refusal(
            "任务无法安全恢复",
            "无法安全恢复这条审核，可能是实例密钥变化或记录损坏。请在 QQ 中核实原请求。",
            "failed",
        )
    if state == "stale":
        return Refusal(
            "审核规则已修改",
            "送审后相关规则或接收位置已修改。请核对原请求后重新处理。",
            "stale",
        )
    return Refusal(
        "待办记录不可用",
        "找不到这条审核的待办记录。旧版本的通知无法恢复，请在 QQ 核对原申请或消息。",
        "skipped",
    )
