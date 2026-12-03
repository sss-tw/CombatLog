"""VanillaWCL 扩展日志（CustomData/VanillaWCL_<服务器>_<角色>[_<后缀>_<Unix秒>].txt）。

行格式：Unix毫秒|事件类型|字段1|字段2|...；HEADER 行时间戳为 0。
备份文件 = 备份那一刻当前文件的全部内容，备份后当前文件清空，文件之间不重复；
按文件名里的 Unix 秒排序即时间顺序，当前文件排在最后。
单个文件可达上百 MB，只能流式逐行读。
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path
from statistics import median

NO_TARGET = "0x0000000000000000"
# 中文战斗日志的时钟是 UTC+8；B 的 Unix 毫秒按此换算后与 A 对齐。
LOCAL_TIMEZONE = "+08:00"

# 每种事件在时间戳和类型之后的字段名。LOOT 的物品链接自带 "|"，单独处理。
FIELDS: dict[str, tuple[str, ...]] = {
    "SPELL_GO": ("item_id", "spell_id", "caster", "target", "cast_flags", "hit_count", "miss_count"),
    "SPELL_DMG": ("target", "caster", "spell_id", "amount", "mitigation", "hit_info", "school", "effects"),
    "SWING": ("attacker", "target", "amount", "hit_info", "victim_state", "sub_damage_count",
              "blocked", "absorbed", "resisted"),
    "MISS": ("caster", "target", "spell_id", "miss_type"),
    "HEAL": ("target", "healer", "spell_id", "amount", "critical", "periodic"),
    "ENERGIZE": ("target", "caster", "spell_id", "power_type", "amount", "periodic"),
    "AURA_CAST": ("spell_id", "caster", "target", "effect_id", "aura_name_id", "period",
                  "misc_value", "duration_ms", "slot_state"),
    "SPELL_START": ("item_id", "spell_id", "caster", "target", "cast_flags", "cast_ms",
                    "channel_ms", "cast_kind"),
    "BUFF_ADD": ("unit", "lua_slot", "spell_id", "stacks", "aura_level", "raw_slot", "state"),
    "BUFF_REM": ("unit", "lua_slot", "spell_id", "stacks", "aura_level", "raw_slot", "state"),
    "DEBUFF_ADD": ("unit", "lua_slot", "spell_id", "stacks", "aura_level", "raw_slot", "state"),
    "DEBUFF_REM": ("unit", "lua_slot", "spell_id", "stacks", "aura_level", "raw_slot", "state"),
    "SPELL_FAIL": ("caster", "spell_id", "server", "reason"),
    "UNIT_INFO": ("guid", "is_self", "name", "is_friendly", "owner", "auras", "level",
                  "challenge", "max_health", "charmer"),
    "COMBATANT_INFO": ("guid", "name", "class_id", "race", "sex", "guild", "rank_name",
                       "rank_index", "gear", "talents", "pet_name", "pet_guid"),
    "COMBATANT_TALENTS": ("guid", "name", "tree1", "tree2", "tree3"),
    "COMBATANT_TRANSMOG": ("name", "slots"),
    "DEATH": ("guid",),
    "DMG_SHIELD": ("owner", "victim", "amount", "school"),
    "DISPEL": ("dispeller", "unit", "spell_id"),
    "ENV_DMG": ("unit", "env_type", "amount", "absorbed", "resisted"),
    "CHANNEL_START": ("spell_id", "target", "channel_ms"),
    "CHANNEL_UPDATE": ("spell_id", "target", "remaining_ms"),
    "SPELL_DELAY": ("caster", "delay_ms"),
    "LOOT": ("looter", "item_link"),
    "COMBAT_END": (),
    "ZONE_INFO": ("zone", "blank", "in_instance", "instance_type", "is_ghost"),
    "HEADER": ("player_guid", "server", "zone", "addon_version", "superwow_version",
               "nampower_version", "xp3_version", "client_version", "build", "build_date",
               "local_time", "utc_time", "log_range"),
}

INT_FIELDS = {
    "item_id", "spell_id", "cast_flags", "hit_count", "miss_count", "amount", "hit_info",
    "school", "victim_state", "sub_damage_count", "blocked", "absorbed", "resisted",
    "miss_type", "critical", "periodic", "power_type", "effect_id", "aura_name_id", "period",
    "misc_value", "duration_ms", "slot_state", "cast_ms", "channel_ms", "cast_kind",
    "lua_slot", "stacks", "aura_level", "raw_slot", "state", "reason", "is_self",
    "is_friendly", "level", "max_health", "sex", "rank_index", "env_type", "remaining_ms",
    "delay_ms", "in_instance", "is_ghost",
}

SCHOOLS = {0: "物理", 1: "神圣", 2: "火焰", 3: "自然", 4: "冰霜", 5: "暗影", 6: "奥术"}
POWER_TYPES = {0: "法力", 1: "怒气", 2: "集中值", 3: "能量", 4: "快乐度", -2: "生命"}
MISS_TYPES = {
    1: "未命中", 2: "抵抗", 3: "躲闪", 4: "招架", 5: "格挡", 6: "闪避",
    7: "免疫", 8: "免疫", 9: "偏转", 10: "吸收", 11: "反射",
}
ENV_TYPES = {0: "疲劳", 1: "溺水", 2: "摔落", 3: "岩浆", 4: "软泥", 5: "火焰", 6: "掉出地图"}
VICTIM_STATES = {1: "命中", 2: "躲闪", 3: "招架", 5: "格挡", 6: "闪避", 7: "免疫"}
# 实测普通命中也带 0x2 位（值 2），暴击 130、偏斜 16386；0x20、0x40 含义未知，保留原值。
# victimState 实测还有 0；SPELL_DMG hitInfo 实测还有 8；MISS 实测还有 0、48、241。
SWING_FLAGS = {0x4: "副手", 0x10: "未命中", 0x80: "暴击", 0x4000: "偏斜", 0x8000: "碾压"}
# SPELL_DMG 光环类型：3 为周期伤害；89 时伤害字段是生命百分比。
AURA_PERIODIC_DAMAGE = 3
AURA_PERCENT_DAMAGE = 89

@dataclass(frozen=True)
class WclFile:
    path: Path
    server: str
    character: str
    label: str | None
    backup_sec: int | None

    @property
    def is_backup(self) -> bool:
        return self.backup_sec is not None


def describe_file(path: Path, character: str | None = None) -> WclFile | None:
    """拆文件名。服务器名可能含下划线；给出角色名时按角色名定位，
    否则假定角色名不含下划线、备份后缀为单段（如 backup、11）。"""
    stem = path.stem
    if not stem.startswith("VanillaWCL_"):
        return None
    rest = stem[len("VanillaWCL_"):]
    if character is not None:
        marker = "_" + character
        index = rest.rfind(marker + "_")
        if rest.endswith(marker):
            server, tail = rest[: -len(marker)], ""
        elif index >= 0:
            server, tail = rest[:index], rest[index + len(marker) + 1:]
        else:
            return None
        if not server:
            return None
        if not tail:
            return WclFile(path, server, character, None, None)
        label, _, stamp = tail.rpartition("_")
        if not stamp.isdigit() or not label:
            return None
        return WclFile(path, server, character, label, int(stamp))
    tokens = rest.split("_")
    if len(tokens) >= 4 and tokens[-1].isdigit() and len(tokens[-1]) >= 9:
        return WclFile(path, "_".join(tokens[:-3]), tokens[-3], tokens[-2], int(tokens[-1]))
    if len(tokens) >= 2:
        return WclFile(path, "_".join(tokens[:-1]), tokens[-1], None, None)
    return None


def discover_files(directory: Path, server: str | None = None, character: str | None = None) -> list[WclFile]:
    """列出目录下的 VanillaWCL 文件，按时间顺序：备份按 Unix 秒升序，当前文件最后。

    server 用文件名里的写法（空格换成下划线）。
    """
    files = []
    for path in directory.glob("VanillaWCL_*.txt"):
        item = describe_file(path, character)
        if item is None:
            continue
        if server is not None and item.server != server.replace(" ", "_"):
            continue
        files.append(item)
    return sorted(files, key=lambda item: (item.backup_sec is None, item.backup_sec or 0, item.path.name))


def files_covering(files: list[WclFile], start_ms: int, end_ms: int) -> list[WclFile]:
    """按备份时间粗筛可能含有 [start_ms, end_ms] 事件的文件（保持时间顺序）。

    第 i 个备份覆盖上一个备份之后到它自己的备份时刻；当前文件覆盖最后一个备份之后。
    """
    chosen = []
    previous_sec = None
    for item in files:
        left_ms = previous_sec * 1000 if previous_sec is not None else None
        right_ms = item.backup_sec * 1000 if item.backup_sec is not None else None
        if (right_ms is None or right_ms >= start_ms) and (left_ms is None or left_ms <= end_ms):
            chosen.append(item)
        if item.backup_sec is not None:
            previous_sec = item.backup_sec
    return chosen


def split_line(line: str) -> tuple[int, str, list[str]] | None:
    """拆出 (时间戳, 事件类型, 字段)；格式不符返回 None。LOOT 的物品链接整体保留。"""
    text = line.rstrip("\r\n")
    first = text.find("|")
    if first <= 0:
        return None
    head = text[:first]
    if not head.isdigit():
        return None
    second = text.find("|", first + 1)
    event_type = text[first + 1:] if second < 0 else text[first + 1:second]
    if not event_type:
        return None
    if second < 0:
        return int(head), event_type, []
    rest = text[second + 1:]
    if event_type == "LOOT":
        looter, _, link = rest.partition("|")
        return int(head), event_type, [looter, link]
    return int(head), event_type, rest.split("|")


def decode(event_type: str, fields: list[str]) -> dict:
    """按事件类型给字段命名并转换整数；多出的字段放进 extra，未知类型原样放进 fields。"""
    names = FIELDS.get(event_type)
    if names is None:
        return {"fields": list(fields)}
    record: dict = {}
    for index, name in enumerate(names):
        value = fields[index] if index < len(fields) else ""
        if name in INT_FIELDS:
            record[name] = _to_int(value)
        else:
            record[name] = value
    if len(fields) > len(names):
        record["extra"] = fields[len(names):]
    if event_type == "SPELL_DMG":
        _decode_spell_damage(record)
    elif event_type == "SWING":
        flags = record.get("hit_info") or 0
        record["flags"] = [label for bit, label in SWING_FLAGS.items() if flags & bit]
        record["critical"] = bool(flags & 0x80)
        record["missed"] = bool(flags & 0x10)
    elif event_type == "SPELL_FAIL":
        record["server"] = record.get("server") == "true"
    elif event_type == "AURA_CAST":
        record["slot_full"] = bool(record.get("slot_state"))
    elif event_type in ("BUFF_ADD", "BUFF_REM", "DEBUFF_ADD", "DEBUFF_REM"):
        slot = record.get("raw_slot")
        record["is_debuff"] = slot is not None and slot >= 32
    elif event_type == "UNIT_INFO":
        record["aura_stacks"] = parse_aura_list(record.get("auras") or "")
    elif event_type == "COMBATANT_INFO":
        record["gear_items"] = parse_gear(record.get("gear") or "")
    return record


def _decode_spell_damage(record: dict) -> None:
    parts = (record.get("mitigation") or "").split(",")
    for index, key in enumerate(("absorbed", "blocked", "resisted")):
        record[key] = _to_int(parts[index]) if index < len(parts) else None
    effects = (record.get("effects") or "").split(",")
    record["aura_type"] = _to_int(effects[3]) if len(effects) > 3 else None
    record["periodic"] = record["aura_type"] == AURA_PERIODIC_DAMAGE
    record["percent_damage"] = record["aura_type"] == AURA_PERCENT_DAMAGE
    record["critical"] = bool((record.get("hit_info") or 0) & 2)


def parse_aura_list(text: str) -> dict[int, int]:
    """UNIT_INFO 光环列表 "法术ID=层数,法术ID=层数"。"""
    result: dict[int, int] = {}
    for item in text.split(","):
        spell, _, stacks = item.partition("=")
        spell_id = _to_int(spell)
        if spell_id is not None:
            result[spell_id] = _to_int(stacks) or 1
    return result


def parse_gear(text: str) -> list[dict | None]:
    """COMBATANT_INFO 装备：19 个装备位用 & 连接，每件 "物品名;物品ID:永久附魔:后缀:唯一ID:临时附魔"。"""
    slots: list[dict | None] = []
    for item in text.split("&"):
        if not item:
            slots.append(None)
            continue
        name, _, ids = item.rpartition(";")
        numbers = [_to_int(value) for value in ids.split(":")]
        numbers += [None] * (5 - len(numbers))
        slots.append({
            "name": name,
            "item_id": numbers[0],
            "enchant_id": numbers[1],
            "suffix_id": numbers[2],
            "unique_id": numbers[3],
            "temp_enchant_id": numbers[4],
        })
    return slots


def guid_kind(guid: str) -> str:
    """GUID 类别：player / creature / pet（含召唤物）/ none / unknown。"""
    text = (guid or "").lower()
    if not text or text == NO_TARGET:
        return "none"
    if text.startswith("0x00000000"):
        return "player"
    if text.startswith("0xf130"):
        return "creature"
    if text.startswith("0xf140"):
        return "pet"
    return "unknown"


@dataclass(frozen=True)
class WclEvent:
    path: Path
    line: int
    ts: int
    type: str
    data: dict


def iter_events(
    paths: Iterable[Path],
    *,
    start_ms: int | None = None,
    end_ms: int | None = None,
    types: Iterable[str] | None = None,
    include_header: bool = False,
) -> Iterator[WclEvent]:
    """流式读取多个文件的事件。格式不符的行直接跳过；HEADER 默认不返回（不是事件时间）。"""
    wanted = set(types) if types is not None else None
    for path in paths:
        with open(path, "r", encoding="utf-8", errors="replace", newline="") as handle:
            for number, line in enumerate(handle, 1):
                split = split_line(line)
                if split is None:
                    continue
                ts, event_type, fields = split
                if event_type == "HEADER":
                    if include_header and (wanted is None or "HEADER" in wanted):
                        yield WclEvent(Path(path), number, ts, event_type, decode(event_type, fields))
                    continue
                if wanted is not None and event_type not in wanted:
                    continue
                if start_ms is not None and ts < start_ms:
                    continue
                if end_ms is not None and ts > end_ms:
                    continue
                yield WclEvent(Path(path), number, ts, event_type, decode(event_type, fields))


class UnitNames:
    """GUID → 名字/主人。UNIT_INFO 同一单位超过 300 秒再出现会重写，以最新为准。"""

    def __init__(self) -> None:
        self.names: dict[str, str] = {}
        self.owners: dict[str, str] = {}

    def update(self, event: WclEvent) -> None:
        if event.type == "UNIT_INFO":
            guid = event.data.get("guid")
            if guid and event.data.get("name"):
                self.names[guid] = event.data["name"]
            owner = event.data.get("owner")
            if guid and owner:
                self.owners[guid] = owner
        elif event.type == "COMBATANT_INFO":
            guid = event.data.get("guid")
            if guid and event.data.get("name"):
                self.names[guid] = event.data["name"]

    def name(self, guid: str) -> str | None:
        return self.names.get(guid)

    def owner_name(self, guid: str) -> str | None:
        """宠物/召唤物归到主人名下；不是宠物返回自己的名字。"""
        owner = self.owners.get(guid)
        return self.names.get(owner) if owner else self.names.get(guid)


def estimate_clock_offset_ms(wcl_deaths: list[tuple[int, str]], log_deaths: list[tuple[int, str]],
                             window_ms: int = 3000) -> dict | None:
    """用同名单位的死亡配对估算 B 相对 A 的时钟差（B 毫秒 − A 换算毫秒，取中位数）。

    wcl_deaths 为 (B 的 Unix 毫秒, 名字)，log_deaths 为 (A 按时区换算的 Unix 毫秒, 名字)。
    """
    by_name: dict[str, list[int]] = {}
    for moment, name in log_deaths:
        by_name.setdefault(name, []).append(moment)
    offsets = []
    for moment, name in wcl_deaths:
        candidates = by_name.get(name) or []
        best = min(candidates, key=lambda value: abs(value - moment), default=None)
        if best is not None and abs(best - moment) <= window_ms:
            offsets.append(moment - best)
    if not offsets:
        return None
    return {"offset_ms": int(median(offsets)), "pairs": len(offsets),
            "spread_ms": max(offsets) - min(offsets)}


def _to_int(value: str | None) -> int | None:
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    try:
        return int(text, 16) if text.lower().startswith("0x") else int(text)
    except ValueError:
        return None
