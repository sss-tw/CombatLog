import unittest

from karazhan_tool.parser import local_lines


class LocalLineTests(unittest.TestCase):
    def test_native_and_noise(self):
        self.assertTrue(local_lines.is_native("甲的火球术击中乙造成100点火焰伤害。"))
        self.assertFalse(local_lines.is_native("#LOCAL# AutoCat流程：开始"))
        self.assertFalse(local_lines.is_native("#LOCAL# ChatLog：你进入了战斗。"))
        self.assertFalse(local_lines.is_native("Error: 未知目标"))

    def test_other_local_sources_ignored(self):
        self.assertIsNone(local_lines.parse_chatlog("#LOCAL# AutoCat：切换形态"))
        self.assertIsNone(local_lines.parse_chatlog("甲施放了治疗术。"))

    def test_chatlog_kinds(self):
        self.assertEqual(local_lines.parse_chatlog("#LOCAL# ChatLog：你进入了战斗。"), {"kind": "combat_enter"})
        self.assertEqual(local_lines.parse_chatlog("#LOCAL# ChatLog：你离开了战斗。"), {"kind": "combat_leave"})
        self.assertEqual(
            local_lines.parse_chatlog("#LOCAL# ChatLog：快照(开打) 甲 buff：王者祝福、力量祷言、"),
            {"kind": "snapshot", "reason": "开打", "name": "甲", "buffs": ["王者祝福", "力量祷言"]},
        )
        self.assertEqual(
            local_lines.parse_chatlog("#LOCAL# ChatLog：快照(回到视野) 乙 buff："),
            {"kind": "snapshot", "reason": "回到视野", "name": "乙", "buffs": []},
        )
        self.assertEqual(local_lines.parse_chatlog("#LOCAL# ChatLog：不在视野 乙"), {"kind": "out_of_sight", "name": "乙"})
        self.assertEqual(
            local_lines.parse_chatlog("#LOCAL# ChatLog：分组 甲 DRUID 3"),
            {"kind": "group", "name": "甲", "class_id": "DRUID", "group": 3},
        )
        self.assertEqual(local_lines.parse_chatlog("#LOCAL# ChatLog：离开团队 甲"), {"kind": "leave_raid", "name": "甲"})
        self.assertEqual(
            local_lines.parse_chatlog(
                "#LOCAL# ChatLog：怪物进战斗 影爪狼人(0xF13000F1F1276B23)[标记8] 首个目标：乙"
            ),
            {
                "kind": "monster_combat",
                "monster": "影爪狼人",
                "guid": "0xf13000f1f1276b23",
                "marker": 8,
                "target": "乙",
                "uncertain": False,
            },
        )
        self.assertEqual(
            local_lines.parse_chatlog(
                "#LOCAL# ChatLog：怪物进战斗 幽灵工人(0xF13000F1EE276B21) "
                "首个目标：众神之怒 (发现时已在战斗，可能不是第一个)"
            ),
            {
                "kind": "monster_combat",
                "monster": "幽灵工人",
                "guid": "0xf13000f1ee276b21",
                "marker": None,
                "target": "众神之怒",
                "uncertain": True,
            },
        )

    def test_groups_at(self):
        records = [
            {"sec": 1, "kind": "group", "name": "甲", "group": 1},
            {"sec": 1, "kind": "group", "name": "乙", "group": 2},
            {"sec": 5, "kind": "group", "name": "甲", "group": 2},
            {"sec": 6, "kind": "leave_raid", "name": "乙"},
        ]
        self.assertEqual(local_lines.groups_at(records, 2), {1: ["甲"], 2: ["乙"]})
        self.assertEqual(local_lines.groups_at(records, 5), {2: ["乙", "甲"]})
        self.assertEqual(local_lines.groups_at(records, 9), {2: ["甲"]})

    def test_snapshots_before(self):
        records = [
            {"sec": 1, "kind": "snapshot", "reason": "开打", "name": "甲", "buffs": ["A"]},
            {"sec": 4, "kind": "snapshot", "reason": "回到视野", "name": "甲", "buffs": ["B"]},
        ]
        self.assertEqual(local_lines.snapshots_before(records, 5)["甲"]["buffs"], ["B"])
        self.assertEqual(local_lines.snapshots_before(records, 5, "开打")["甲"]["buffs"], ["A"])


if __name__ == "__main__":
    unittest.main()
