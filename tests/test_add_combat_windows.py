import unittest

from karazhan_tool.rules import engine


class AddCombatWindowTests(unittest.TestCase):
    def setUp(self):
        self.old_start = engine.RAID_START
        self.old_end = engine.RAID_END
        self.old_logger = engine.LOGGER_NAME
        self.old_chatlog = list(engine.CHATLOG)
        engine.RAID_START = "12:00:00.000"
        engine.RAID_END = "13:00:00.000"
        engine.LOGGER_NAME = "记录者"
        engine.CHATLOG.clear()

    def tearDown(self):
        engine.RAID_START = self.old_start
        engine.RAID_END = self.old_end
        engine.LOGGER_NAME = self.old_logger
        engine.CHATLOG.clear()
        engine.CHATLOG.extend(self.old_chatlog)

    @staticmethod
    def damage(moment):
        return {
            "sec": engine.seconds(moment),
            "source": "队员",
            "target": "小怪",
        }

    def test_normal_leave_splits_even_when_damage_gap_is_under_ten_seconds(self):
        engine.CHATLOG.append({
            "kind": "combat_leave",
            "sec": engine.seconds("12:00:05.500"),
        })
        windows = engine.add_combat_windows(
            [],
            {"队员", "记录者"},
            [
                self.damage("12:00:01.000"),
                self.damage("12:00:05.000"),
                self.damage("12:00:10.000"),
            ],
        )
        self.assertEqual(len(windows), 2)

    def test_death_leave_does_not_split_the_ongoing_raid_fight(self):
        engine.CHATLOG.append({
            "kind": "combat_leave",
            "sec": engine.seconds("12:00:05.500"),
        })
        rows = [{
            "sec": engine.seconds("12:00:05.400"),
            "body": "你死亡了。",
        }]
        windows = engine.add_combat_windows(
            rows,
            {"队员", "记录者"},
            [
                self.damage("12:00:01.000"),
                self.damage("12:00:05.000"),
                self.damage("12:00:10.000"),
            ],
        )
        self.assertEqual(len(windows), 1)


if __name__ == "__main__":
    unittest.main()
