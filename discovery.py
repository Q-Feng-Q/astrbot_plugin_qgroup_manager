"""QQ 群目录。已发现的群不参与规则、统计或指令路由。"""

import asyncio
import json
import logging
import re
import sqlite3
import time
from collections.abc import Mapping
from functools import partial
from pathlib import Path

from .onebot import RANK, OneBot
from .policy import SCOPE, group_scopes, resolve
from .rules import actor_rule

NUMBER = re.compile(r"[1-9][0-9]{0,11}")
log = logging.getLogger(__name__)


def label(value):
    return value.strip()[:100] if isinstance(value, str) else ""


async def query(call, action, **params):
    try:
        result = await asyncio.wait_for(
            OneBot(call, 0).call_private(action, **params), timeout=4
        )
    except Exception as exc:
        # 协议端有各自的断线和接口失败异常，原始响应不回传给浏览器。
        raise ConnectionError(type(exc).__name__) from exc
    if isinstance(result, dict) and "data" in result:
        return result["data"]
    return result


def connections(context):
    """一个反向 WS 适配器可以同时承载多个 QQ，平台 ID 不是 QQ 号。"""
    manager = getattr(context, "platform_manager", None)
    for adapter in getattr(manager, "platform_insts", None) or ():
        try:
            meta = getattr(adapter, "metadata", None) or adapter.meta()
            if meta.name != "aiocqhttp":
                continue
            getter = getattr(adapter, "get_client", None)
            client = getter() if callable(getter) else adapter.bot
            api = getattr(client, "api", None)
            call = getattr(api, "call_action", None) or client.call_action
            # aiocqhttp 没有公开的多账号枚举接口。只读取连接表的键。
            clients = getattr(client, "_wsr_api_clients", None)
            if isinstance(clients, Mapping):
                for key in list(clients):
                    if NUMBER.fullmatch(str(key)):
                        yield int(key), partial(call, self_id=int(key))
            else:
                yield None, call
        except (AttributeError, TypeError, RuntimeError, OSError) as exc:
            log.debug("QQ 连接暂不可用 %s", type(exc).__name__)


class Directory:
    def __init__(self, plugin):
        self.plugin = plugin
        self.entries = {}
        self.calls = {}
        self.bot_calls = {}
        self._scan = asyncio.Lock()
        self._limit = asyncio.Semaphore(4)
        self._last = None
        self._result = None

    async def _account(self, bot, call):
        async with self._limit:
            try:
                info = await query(call, "get_login_info")
            except ConnectionError:
                if not bot:
                    raise
                info = {}
            if not isinstance(info, dict):
                info = {}
            uid = str(info.get("user_id", bot))
            if not NUMBER.fullmatch(uid) or (bot and int(uid) != bot):
                raise ValueError("无法核对机器人账号")
            if not bot:
                bot = int(uid)
                call = partial(call, self_id=bot)
            groups = await query(call, "get_group_list")
            if not isinstance(groups, list):
                raise TypeError("无法获取群列表")
            return bot, call, label(info.get("nickname")), groups

    async def discover(self, force=False):
        started = time.monotonic()
        async with self._scan:
            if self._last is not None and (
                self._last >= started or (not force and started - self._last < 30)
            ):
                return self._result
            context = getattr(self.plugin, "context", None)
            accounts = await asyncio.gather(
                *(self._account(b, call) for b, call in connections(context)),
                return_exceptions=True,
            )
            entries, calls, bots, bot_calls = {}, {}, {}, {}
            failed = 0
            for account in accounts:
                if isinstance(account, BaseException):
                    failed += 1
                    continue
                bot, call, nickname, groups = account
                bots[str(bot)] = nickname
                bot_calls[bot] = call
                for row in groups:
                    if not isinstance(row, dict):
                        continue
                    gid = str(row.get("group_id", ""))
                    if not NUMBER.fullmatch(gid):
                        continue
                    scope = f"{bot}:{gid}"
                    if scope not in entries:
                        entries[scope] = label(row.get("group_name"))
                        calls[scope] = call
            self.calls, self.entries = calls, entries
            self.bot_calls = bot_calls
            self._last = time.monotonic()
            self._result = {"entries": entries, "bots": bots, "failed": failed}
            return self._result

    async def role(self, scope):
        return await self.member_role(scope, int(scope.split(":")[0]))

    async def member_role(self, scope, uid):
        call = self.calls.get(scope)
        if not call:
            return "unknown"
        gid = int(scope.split(":")[1])
        async with self._limit:
            try:
                info = await query(
                    call,
                    "get_group_member_info",
                    group_id=gid,
                    user_id=uid,
                    no_cache=True,
                )
                if (
                    self.calls.get(scope) is call
                    and str(info["user_id"]) == str(uid)
                    and str(info["group_id"]) == str(gid)
                    and info["role"] in RANK
                ):
                    return info["role"]
            except (ConnectionError, LookupError, TypeError, ValueError) as exc:
                log.debug("机器人群身份查询失败 %s", type(exc).__name__)
        return "unknown"

    async def review_roles(self, scope, dests):
        """明确点击后只查询群列表和成员身份。实际投递仍独立复核。"""
        bot, gid = map(int, scope.split(":"))
        await self.discover(force=True)

        async def check(dest):
            if bot not in self.bot_calls:
                return "offline"
            if scope not in self.calls:
                return "missing_source"
            if dest < 0:
                return "joined" if f"{bot}:{-dest}" in self.calls else "missing"
            if actor_rule(self.plugin.config, bot, gid, dest):
                return "blocked"
            return await self.member_role(scope, dest)

        return dict(zip(dests, await asyncio.gather(*(check(dest) for dest in dests))))

    async def roles(self, scopes):
        if (
            not isinstance(scopes, list)
            or len(scopes) > 8
            or any(not isinstance(k, str) or not SCOPE.fullmatch(k) for k in scopes)
        ):
            raise ValueError("群组列表无效")
        keys = list(dict.fromkeys(scopes))
        return dict(zip(keys, await asyncio.gather(*(self.role(k) for k in keys))))

    async def manage(self, scope, enabled, expected_role):
        """仅接受明确开关。开启前实时确认身份，离线时仍允许关闭。"""
        if (
            type(enabled) is not bool
            or not isinstance(scope, str)
            or not SCOPE.fullmatch(scope)
        ):
            raise ValueError("群管理请求无效")
        bot, gid = scope.split(":")
        if enabled:
            if scope not in self.entries:
                return "请先重新发现群聊"
            role = await self.role(scope)
            if role == "unknown" or role != expected_role:
                return "机器人群身份已变化或无法核实，请刷新群聊再试"
        # 网络查询完成后重新取配置。检查、备份和提交之间不让出事件循环。
        if getattr(self.plugin, "worker", True) is None:
            return "插件已停用"
        config = self.plugin.config
        groups, invalid = group_scopes(config)
        if (scope in groups) == enabled:
            return "管理状态已变化，请刷新后重试"
        original = config.get("enabled_groups", [])
        if enabled:
            if invalid:
                return "请先修复管理范围中的无效配置"
            if any(k.split(":")[1] == gid for k in groups):
                return "本群已有管理机器人，请先关闭原账号的管理"
            updated = [*original, scope]
            check = dict(config, enabled_groups=updated, emergency_stop=False)
            if not resolve(check, bot, gid, "mute").enabled:
                return "管理配置无效，请检查禁言上限与分群覆盖配置"
        else:
            updated = [k for k in original if k != scope]
        try:
            self._save(config, original, updated)
        except (OSError, sqlite3.Error, RuntimeError, TypeError, ValueError) as exc:
            log.warning("管理范围保存失败 %s", type(exc).__name__)
            return "保存失败，请检查配置文件权限或重新加载最新配置"
        return None

    def model_access(self, scope, enabled, expected):
        """只变更当前管理账号与本群的模型授权，不改场景、供应商或自动操作范围。"""
        if (
            not isinstance(scope, str)
            or not SCOPE.fullmatch(scope)
            or type(enabled) is not bool
            or type(expected) is not bool
            or expected == enabled
        ):
            return "请选择具体群并确认授权变更"
        if getattr(self.plugin, "worker", True) is None:
            return "插件已停用"
        config = self.plugin.config
        if scope not in group_scopes(config)[0]:
            return "本群已关闭管理，请刷新"
        allowed, invalid = group_scopes(config, "semantic_groups")
        if (scope in allowed) != expected:
            return "模型授权已变化，请刷新后重试"
        if enabled:
            if invalid:
                return "请先到插件配置修正 semantic_groups，格式为 机器人QQ:群号"
            check = dict(config, emergency_stop=False)
            if not resolve(check, *scope.split(":"), "mute").enabled:
                return "管理范围存在冲突或配置异常，请先核对本群的机器人"
        original = config.get("semantic_groups", [])
        updated = [*original, scope] if enabled else [s for s in original if s != scope]
        try:
            self._save(config, original, updated, field="semantic_groups")
        except Exception as exc:
            log.warning("本群模型授权保存失败 %s", type(exc).__name__)
            return "模型授权未保存，请刷新并检查插件配置及文件权限"
        if semantic := getattr(self.plugin, "semantic", None):
            semantic.invalidate(scope)
        return None

    def _save(self, config, original, updated, *, field="enabled_groups"):
        table = {
            "enabled_groups": "scope_history",
            "semantic_groups": "model_scope_history",
        }[field]
        save = getattr(config, "save_config", None)
        if not callable(save):
            raise TypeError("缺少 AstrBot 配置保存接口")
        path = getattr(config, "config_path", None)
        if path and json.loads(Path(path).read_text("utf-8-sig")) != dict(config):
            raise ValueError("磁盘配置已变化")
        # 每个范围独立保留最近 20 次快照，仅记录有效的 QQ 和群号组合。
        with self.plugin.store.db() as db:
            db.execute(f"CREATE TABLE IF NOT EXISTS {table}(t INTEGER, scopes TEXT)")
            db.execute(
                f"INSERT INTO {table} VALUES(?,?)",
                (int(time.time()), json.dumps(group_scopes(config, field)[0])),
            )
            db.execute(
                f"""DELETE FROM {table} WHERE rowid NOT IN
                (SELECT rowid FROM {table} ORDER BY rowid DESC LIMIT 20)"""
            )
        existed = field in config
        config[field] = updated
        try:
            if save() is False:
                raise OSError
            if (
                path
                and json.loads(Path(path).read_text("utf-8-sig")).get(field) != updated
            ):
                raise OSError("写入后的授权范围与预期不一致")
        except Exception:
            if existed:
                config[field] = original
            else:
                config.pop(field, None)
            raise
