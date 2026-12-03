import tempfile
import unittest
from pathlib import Path

from karazhan_tool.parser import wcl

PLAYER = "0x00000000005061FB"
BOSS = "0xF130002C5600C245"
PET = "0xF140000123456789"

LINES = [
    "0|HEADER||Basin of Stars|卡拉赞|0.36||||1.18.1|7272|Mar 20 2026|26.11.26 09:05:49|26.11.26 01:05:49|200",
    "1000|UNIT_INFO|%s|1|甲|1||9885=1,23028=2|60|na|5343|" % PLAYER,
    "1001|UNIT_INFO|%s|0|狼|1|%s||60|na|1200|" % (PET, PLAYER),
    "1002|SPELL_DMG|%s|%s|9835|531|0,0,12|2|6|6,2,0,0" % (BOSS, PLAYER),
    "1003|SPELL_DMG|%s|%s|25311|200|0,0,0|0|5|0,0,0,3" % (BOSS, PLAYER),
    "1004|SWING|%s|%s|133|130|1|1|0|0|0" % (PET, BOSS),
    "1005|SPELL_FAIL|%s|45924|true" % PLAYER,
    "1006|LOOT|甲||cffffffff|Hitem:9421:0:0:0|h[特效治疗石]|h|r",
    "坏行",
    "1007|DEATH|%s" % BOSS,
    "1008|COMBAT_END",
]


class WclParserTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def _write(self, name, lines):
        path = self.dir / name
        path.write_bytes(("\r\n".join(lines) + "\r\n").encode("utf-8"))
        return path

    def test_discover_order_and_names(self):
        for name in (
            "VanillaWCL_Basin_of_Stars_甲.txt",
            "VanillaWCL_Basin_of_Stars_甲_backup_1795761093.txt",
            "VanillaWCL_Basin_of_Stars_甲_11_1793063703.txt",
            "VanillaWCL_Basin_of_Stars_乙.txt",
        ):
            self._write(name, [])
        files = wcl.discover_files(self.dir, character="甲")
        self.assertEqual([item.backup_sec for item in files], [1793063703, 1795761093, None])
        self.assertEqual({item.server for item in files}, {"Basin_of_Stars"})
        self.assertEqual(files[0].label, "11")
        guessed = wcl.describe_file(Path("VanillaWCL_Basin_of_Stars_甲_backup_1795761093.txt"))
        self.assertEqual((guessed.server, guessed.character, guessed.label), ("Basin_of_Stars", "甲", "backup"))

    def test_files_covering(self):
        files = [
            wcl.WclFile(Path("a"), "s", "c", "backup", 100),
            wcl.WclFile(Path("b"), "s", "c", "backup", 200),
            wcl.WclFile(Path("c"), "s", "c", None, None),
        ]
        names = lambda chosen: [item.path.name for item in chosen]
        self.assertEqual(names(wcl.files_covering(files, 150_000, 160_000)), ["b"])
        self.assertEqual(names(wcl.files_covering(files, 250_000, 260_000)), ["c"])
        self.assertEqual(names(wcl.files_covering(files, 50_000, 210_000)), ["a", "b", "c"])

    def test_loot_keeps_link(self):
        ts, kind, fields = wcl.split_line(LINES[7])
        self.assertEqual((ts, kind), (1006, "LOOT"))
        self.assertEqual(fields, ["甲", "|cffffffff|Hitem:9421:0:0:0|h[特效治疗石]|h|r"])

    def test_decode_and_iterate(self):
        path = self._write("VanillaWCL_S_甲.txt", LINES)
        events = list(wcl.iter_events([path]))
        self.assertNotIn("HEADER", [event.type for event in events])
        self.assertEqual(len(events), 9)
        damage = [event.data for event in events if event.type == "SPELL_DMG"]
        self.assertEqual(damage[0]["amount"], 531)
        self.assertEqual(damage[0]["resisted"], 12)
        self.assertTrue(damage[0]["critical"])
        self.assertEqual(wcl.SCHOOLS[damage[0]["school"]], "奥术")
        self.assertTrue(damage[1]["periodic"])
        swing = [event.data for event in events if event.type == "SWING"][0]
        self.assertTrue(swing["critical"])
        self.assertEqual(swing["victim_state"], 1)
        fail = [event.data for event in events if event.type == "SPELL_FAIL"][0]
        self.assertTrue(fail["server"])
        self.assertIsNone(fail["reason"])
        window = list(wcl.iter_events([path], start_ms=1002, end_ms=1004, types={"SPELL_DMG"}))
        self.assertEqual([event.ts for event in window], [1002, 1003])
        header = list(wcl.iter_events([path], include_header=True, types={"HEADER"}))
        self.assertEqual(header[0].data["server"], "Basin of Stars")

    def test_unit_names_and_kinds(self):
        path = self._write("VanillaWCL_S_甲.txt", LINES)
        names = wcl.UnitNames()
        for event in wcl.iter_events([path], types={"UNIT_INFO"}):
            names.update(event)
        self.assertEqual(names.name(PLAYER), "甲")
        self.assertEqual(names.owner_name(PET), "甲")
        info = next(wcl.iter_events([path], types={"UNIT_INFO"}))
        self.assertEqual(info.data["aura_stacks"], {9885: 1, 23028: 2})
        self.assertEqual(wcl.guid_kind(PLAYER), "player")
        self.assertEqual(wcl.guid_kind(BOSS), "creature")
        self.assertEqual(wcl.guid_kind(PET), "pet")
        self.assertEqual(wcl.guid_kind(wcl.NO_TARGET), "none")

    def test_gear(self):
        gear = wcl.parse_gear("头;19375:2543:0:0:0&&戒指;19403:0:0:1:0")
        self.assertEqual(gear[0]["item_id"], 19375)
        self.assertEqual(gear[0]["enchant_id"], 2543)
        self.assertIsNone(gear[1])
        self.assertEqual(gear[2]["name"], "戒指")

    def test_clock_offset(self):
        result = wcl.estimate_clock_offset_ms(
            [(10_000, "甲"), (20_050, "乙"), (99_000, "丙")],
            [(9_960, "甲"), (20_000, "乙")],
        )
        self.assertEqual(result["pairs"], 2)
        self.assertEqual(result["offset_ms"], 45)


if __name__ == "__main__":
    unittest.main()
