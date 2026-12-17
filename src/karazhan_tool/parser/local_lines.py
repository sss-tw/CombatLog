"""战斗日志里插件写入的非原生行。

SuperWoW 的 CombatLogAdd() 写的行以 "#LOCAL# 来源：" 开头，不是游戏事件，
不能计入伤害、治疗、施法或光环统计。只解析来源为 ChatLog 的行，其他来源一律忽略。
DPSMateX、NampowerSettings 还会写不带前缀的提示行，例如 "Error: 未知目标…"。
"""

from __future__ import annotations

import re

LOCAL_PREFIX = "#LOCAL# "
CHATLOG_SOURCE = "ChatLog"
# 不带 #LOCAL# 前缀、但也不是原生事件的插件提示行。
ADDON_NOISE_PREFIXES = ("Error:", "Error：", "[DPSMate", "DPSMate", "[Nampower", "Nampower")

_SNAPSHOT_RE = re.compile(r"^快照\((?P<reason>[^)]+)\) (?P<name>\S+) buff：(?P<buffs>.*)$")
_OUT_OF_SIGHT_RE = re.compile(r"^不在视野 (?P<name>\S+)$")
_GROUP_RE = re.compile(r"^分组 (?P<name>\S+) (?P<class_id>[A-Z]+|[\u4e00-\u9fff]+) (?P<group>[1-8])$")
_LEAVE_RE = re.compile(r"^离开团队 (?P<name>\S+)$")
_MONSTER_COMBAT_RE = re.compile(
    r"^怪物进战斗 (?P<monster>.+?)"
    r"\((?P<guid>0x[0-9A-Fa-f]+)\)"
    r"(?:\[标记(?P<marker>\d+)\])?"
    r" 首个目标：(?P<target>.+?)"
    r"(?P<uncertain> \(发现时已在战斗，可能不是第一个\))?$"
)


def is_local(body: str) -> bool:
    return body.startswith(LOCAL_PREFIX)


def is_addon_noise(body: str) -> bool:
    return body.startswith(ADDON_NOISE_PREFIXES)


def is_native(body: str) -> bool:
    """正文是不是游戏原生战斗事件。"""
    return not is_local(body) and not is_addon_noise(body)


def local_source(body: str) -> tuple[str, str] | None:
    """拆出 #LOCAL# 行的来源和内容；不是 #LOCAL# 行或没有全角冒号时返回 None。"""
    if not is_local(body):
        return None
    rest = body[len(LOCAL_PREFIX):]
    source, colon, content = rest.partition("：")
    if not colon or not source:
        return None
    return source, content


def parse_chatlog(body: str) -> dict | None:
    """解析 ChatLog 写的一行，返回带 kind 的字典；其他来源或格式不符返回 None。"""
    split = local_source(body)
    if split is None or split[0] != CHATLOG_SOURCE:
        return None
    content = split[1].strip()
    if content == "你进入了战斗。":
        return {"kind": "combat_enter"}
    if content == "你离开了战斗。":
        return {"kind": "combat_leave"}
    match = _SNAPSHOT_RE.match(content)
    if match:
        buffs = [item for item in match.group("buffs").split("、") if item]
        return {
            "kind": "snapshot",
            "reason": match.group("reason"),
            "name": match.group("name"),
            "buffs": buffs,
        }
    match = _OUT_OF_SIGHT_RE.match(content)
    if match:
        return {"kind": "out_of_sight", "name": match.group("name")}
    match = _GROUP_RE.match(content)
    if match:
        return {
            "kind": "group",
            "name": match.group("name"),
            "class_id": match.group("class_id"),
            "group": int(match.group("group")),
        }
    match = _LEAVE_RE.match(content)
    if match:
        return {"kind": "leave_raid", "name": match.group("name")}
    match = _MONSTER_COMBAT_RE.match(content)
    if match:
        return {
            "kind": "monster_combat",
            "monster": match.group("monster"),
            "guid": match.group("guid").lower(),
            "marker": int(match.group("marker")) if match.group("marker") else None,
            "target": match.group("target"),
            "uncertain": bool(match.group("uncertain")),
        }
    return None


def groups_at(records: list[dict], moment: float) -> dict[int, list[str]]:
    """按 ChatLog 分组/离开团队记录，还原 moment 时刻的小队分组 {小队号: [成员]}。

    records 需带 sec（当地零点起的秒数）并按时间排序。
    """
    current: dict[str, int] = {}
    for record in records:
        if record["sec"] > moment:
            break
        if record["kind"] == "group":
            current[record["name"]] = record["group"]
        elif record["kind"] == "leave_raid":
            current.pop(record["name"], None)
    groups: dict[int, list[str]] = {}
    for name, group in sorted(current.items(), key=lambda item: (item[1], item[0])):
        groups.setdefault(group, []).append(name)
    return groups


def snapshots_before(records: list[dict], moment: float, reason: str | None = None) -> dict[str, dict]:
    """每名成员在 moment 之前最近的一次 buff 快照 {名字: 快照记录}。"""
    latest: dict[str, dict] = {}
    for record in records:
        if record["sec"] > moment:
            break
        if record["kind"] == "snapshot" and (reason is None or record["reason"] == reason):
            latest[record["name"]] = record
    return latest
