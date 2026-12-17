import unittest
from unittest.mock import patch

from karazhan_tool.parser import local_lines
from karazhan_tool.rules import engine


class RaidWindowTests(unittest.TestCase):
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
