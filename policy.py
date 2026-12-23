import json
import re
from dataclasses import dataclass

from .operations import OTHER, READ, RISK


@dataclass(frozen=True)
class Policy:
    enabled: bool
    simulate: bool
    limit: int
    reason: str


def resolve(config, bot, gid, op):
    if config.get("emergency_stop", True) is not False:
        return Policy(False, True, 0, "emergency")
    entries = config.get("enabled_groups", [])
    overrides = config.get("overrides", [])
    if not isinstance(entries, list) or not isinstance(overrides, list):
        raise ValueError
    owners = set()
    for entry in entries:
        if not isinstance(entry, str) or not re.fullmatch(r"[1-9][0-9]*:[1-9][0-9]*", entry):
            raise ValueError
        account, group = entry.split(":")
        if group == str(gid):
            owners.add(account)
    if owners != {str(bot)}:
        return Policy(False, True, 0, "conflict" if len(owners) > 1 else "disabled")

    ceiling = config.get("max_seconds", 3600)
    if type(ceiling) is not int or not 1 <= ceiling <= 3600:
        raise ValueError
    scopes = {}
    for raw in overrides:
        row = json.loads(raw)
        if not isinstance(row, dict) or set(row) - {
            "bot",
            "group",
            "operation",
            "max_seconds",
            "dry_run",
        }:
            raise ValueError
        key = row.get("bot"), row.get("group"), row.get("operation")
        account, group, action = key
        if not isinstance(account, str) or not account.isdecimal():
            raise ValueError
        if group is not None and (not isinstance(group, str) or not group.isdecimal()):
            raise ValueError
        if action is not None and (
            not group
            or action
            not in {"mute", "release", "card", "member", "lock", "unlock", *RISK, *READ, *OTHER}
        ):
            raise ValueError
        if key in scopes or type(row.get("dry_run", True)) is not bool:
            raise ValueError
        limit = row.get("max_seconds", ceiling)
        if type(limit) is not int or not 1 <= limit <= ceiling:
            raise ValueError
        scopes[key] = row

    effective = {"max_seconds": ceiling, "dry_run": False}
    for group, action in ((None, None), (str(gid), None), (str(gid), op)):
        effective.update(scopes.get((str(bot), group, action), {}))
    simulate = config.get("dry_run", True) is not False or effective["dry_run"]
    return Policy(True, simulate, effective["max_seconds"], "enabled")
