import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from karazhan_tool.parser import local_lines
from karazhan_tool.rules import engine


class RaidWindowTests(unittest.TestCase):
    def test_arcane_protection_at_kill_pull(self):
        start, end = "00:00:10.000", "00:00:20.000"
        snapshots = [
            dict(kind="snapshot", name=name, sec=sec, line=line, buffs=["奥术防护"])
            for line, (name, sec) in enumerate([("甲", 5), ("乙", 6), ("丙", 7), ("丁", 11)], 1)
        ]
        rows = [
            {"sec": sec, "line": line, "body": body}
            for line, (sec, body) in enumerate([
                (1, "奥术防护效果从甲身上消失。"),
                (8, "奥术防护效果从乙身上消失。"),
                (9, "丙死亡了。"),
                (9, "小型奥术元素 (甲)死亡了。"),
                (9, "戊获得了奥术防护的效果（1）。"),
                (12, "奥术防护效果从甲身上消失。"),
            ], 10)
        ]
        attempts = [
            dict(attempt=1, result="灭团", start="00:00:00.000", end="00:00:04.000"),
            dict(attempt=2, result="击杀", start=start, end=end),
        ]
        with patch.multiple(
            engine, CHATLOG=snapshots, CUSTOM_DATA_FILES=[], CUSTOM_DATA_PATH=None,
            CUSTOM_DATA_ANCHOR_MS=10000, CUSTOM_DATA_ANCHOR_TS=start,
            ENCOUNTERS=[("阿诺玛鲁斯", start, end)], ATTEMPTS={"阿诺玛鲁斯": attempts},
        ):
            result = engine.analyze_anomalus(rows, set("甲乙丙丁戊己"), [], [{"name": "己", "role": "坦克"}])
        self.assertEqual(result["preparation_attempt"], 2)
        self.assertEqual(set(result["arcane_protection_missing"]), set("乙丙丁"))

    def test_arcane_protection_from_extended_log(self):
        start = "00:00:10.000"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "events.txt"
            path.write_text(
                "5000|UNIT_INFO|0x0000000000000001|0|甲|1||17549=1\n"
                "5000|UNIT_INFO|0x0000000000000002|0|乙|1||123=1\n"
                "5000|BUFF_ADD|0x0000000000000002|2|17549|1\n"
                "5000|UNIT_INFO|0x0000000000000003|0|丙|1||17549=1\n"
                "6000|BUFF_REM|0x0000000000000003|2|17549|0\n"
                "10001|BUFF_ADD|0x0000000000000003|2|17549|1\n",
                encoding="utf-8",
            )
            with patch.multiple(engine, CHATLOG=[], CUSTOM_DATA_FILES=[path],
                                CUSTOM_DATA_ANCHOR_MS=10000, CUSTOM_DATA_ANCHOR_TS=start):
                holders = engine.aura_holders_at(
                    [], set("甲乙丙"), "奥术防护", 10,
                    observations=engine._arcane_protection_observations(start),
                )
        self.assertEqual(holders, set("甲乙"))

    def test_confirmed_melee_role_is_local_to_this_raid(self):
        damage = [
            {"sec": 10, "source": "甲", "target": "首领", "spell": spell, "damage": 100}
            for spell in ["槌击"] * 10 + ["撕碎"] * 30
        ]
        with patch.multiple(engine, RAID_START="00:00:00.000", RAID_END="00:01:00.000",
                            PLAYER_CLASSES={"甲": "德鲁伊"}):
            role = engine.analyze_roles([], {"甲"}, damage, [], {"甲": "物理近战"})[0]
            self.assertEqual(role["role"], "物理近战")
            self.assertEqual(role["evidence"][0], ("撕碎", 30))
            self.assertEqual(role["tank_actions"], 10)
            self.assertEqual(engine.analyze_roles([], {"甲"}, damage, [])[0]["role"], "坦克")
            with self.assertRaises(ValueError):
                engine.analyze_roles([], {"甲"}, damage, [], {"乙": "坦克"})

    def test_windfury_only_counts_shared_combat(self):
        change = local_lines.parse_chatlog("#LOCAL# ChatLog：分组 甲 萨满祭司 2")
        change.update(sec=30)
        roles = [
            {"name": "甲", "role": "治疗"},
            {"name": "乙", "role": "治疗"},
            {"name": "丙", "role": "物理近战"},
            {"name": "丁", "role": "坦克"},
        ]
        classes = {"甲": "萨满", "乙": "萨满", "丙": "战士", "丁": "德鲁伊"}
        rows = [{"sec": 10, "body": "甲施放了风怒图腾。"}]
        with patch.multiple(
            engine, RAID_START="00:00:10.000", RAID_END="00:01:00.000",
            ENCOUNTERS=[("首领", "00:00:10.000", "00:01:00.000")],
            RAID_GROUPS={1: ["甲", "乙", "丙"], 2: ["丁"]}, PLAYER_CLASSES=classes,
            CHATLOG=[change, {"sec": 40, "name": "甲", "kind": "leave_raid"}],
        ), patch.object(engine, "combat_windows", return_value=[(10, 50)]):
            result = engine.analyze_windfury_coverage(rows, [], set(classes), roles)
        by_group = {(item["group"], item["shaman"]): item for item in result["groups"]}
        self.assertEqual(by_group[1, "甲"]["combat_duration"], 20)
        self.assertEqual(by_group[1, "乙"]["coverage_pct"], 50)
        self.assertEqual(by_group[2, "甲"]["covered_duration"], 10)

    def test_overload_duplicate_and_delayed_chain(self):
        rows = [
            {"line": index, "sec": sec, "body": body}
            for index, (sec, body) in enumerate([
                (8, "甲受到了奥术超载效果的影响（1）。"),
                (8.012, "甲受到了奥术超载效果的影响（1）。"),
                (9, "乙受到了奥术超载效果的影响（1）。"),
                (11, "丙受到了奥术超载效果的影响（1）。"),
                (23.01, "乙死亡了。"),
                (23.02, "丙死亡了。"),
                (23.03, "奥术超载效果从甲身上消失。"),
            ], 1)
        ]
        damage = [
            {"line": 20, "sec": 23, "target": who, "source": "阿诺玛鲁斯",
             "spell": "奥术爆炸", "damage": 5000}
            for who in ("乙", "丙")
        ]
        result = engine._anomalus_overloads(rows, {"甲", "乙", "丙"}, damage, 0, 10)
        root, chained = result["overloads"]
        self.assertEqual(root["applied_offset"], 8)
        self.assertEqual(root["killed_players"], "丙（5000）")
        self.assertTrue(root["counted_error"])
        self.assertEqual(chained["chained_to"], "甲")
        self.assertFalse(chained["counted_error"])
