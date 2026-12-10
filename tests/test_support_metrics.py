import unittest

from karazhan_tool.rules import engine


class SupportMetricTests(unittest.TestCase):
    def setUp(self):
        self.old_start = engine.RAID_START
        self.old_end = engine.RAID_END
        self.old_logger = engine.LOGGER_NAME
        self.old_classes = dict(engine.PLAYER_CLASSES)
        engine.RAID_START = "12:00:00.000"
        engine.RAID_END = "13:00:00.000"
        engine.LOGGER_NAME = "德甲"
        engine.PLAYER_CLASSES.clear()
        engine.PLAYER_CLASSES.update({
            "法甲": "法师",
            "战甲": "战士",
            "牧甲": "牧师",
            "德甲": "德鲁伊",
            "猎甲": "猎人",
        })

    def tearDown(self):
        engine.RAID_START = self.old_start
        engine.RAID_END = self.old_end
        engine.LOGGER_NAME = self.old_logger
        engine.PLAYER_CLASSES.clear()
        engine.PLAYER_CLASSES.update(self.old_classes)

    def test_counts_successful_casts_and_marks_inapplicable_classes(self):
        rows = [
            {"ts": "12:01:00.000", "sec": engine.seconds("12:01:00.000"), "body": "法甲对战甲施放了解除次级诅咒。"},
            {"ts": "12:01:00.000", "sec": engine.seconds("12:01:00.000"), "body": "法甲对战甲施放了解除次级诅咒。"},
            {"ts": "12:02:00.000", "sec": engine.seconds("12:02:00.000"), "body": "战甲对怪物施放了破甲攻击"},
            {"ts": "12:03:00.000", "sec": engine.seconds("12:03:00.000"), "body": "牧甲对猎甲施放了复活术。"},
            {"ts": "12:04:00.000", "sec": engine.seconds("12:04:00.000"), "body": "你对猎甲施放了复生。"},
        ]
        result = engine.analyze_support_metrics(
            rows, {"法甲", "战甲", "牧甲", "德甲", "猎甲"}
        )["players"]

        self.assertEqual(result["法甲"]["dispel_count"], 1)
        self.assertEqual(result["法甲"]["armor_reduction_count"], None)
        self.assertEqual(result["战甲"]["armor_reduction_count"], 1)
        self.assertEqual(result["牧甲"]["resurrection_count"], 1)
        self.assertEqual(result["牧甲"]["dispel_count"], 0)
        self.assertEqual(result["德甲"]["resurrection_count"], None)
        self.assertEqual(result["猎甲"], {
            "dispel_count": None,
            "armor_reduction_count": None,
            "resurrection_count": None,
        })

    def test_noggenfogger_is_not_a_required_regular_consumable(self):
        self.assertFalse(engine.is_tracked_regular_consumable("诺格弗格药剂"))
        self.assertFalse(engine.is_tracked_regular_consumable("屠魔药剂"))
        self.assertTrue(engine.is_tracked_regular_consumable("奥法巨人药剂"))

    def test_shaman_requires_sustained_melee_actions(self):
        self.assertFalse(engine.is_melee_shaman_profile(14, 2447))
        self.assertFalse(engine.is_melee_shaman_profile(19, 100))
        self.assertTrue(engine.is_melee_shaman_profile(20, 200))


if __name__ == "__main__":
    unittest.main()
