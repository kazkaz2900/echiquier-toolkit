"""Saved-game analysis and the command-line interface."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from echiquier.cli import main
from echiquier.savefile import SaveFormatError, SaveGame, diff, unit_table

EX = Path(__file__).resolve().parent.parent / "examples"


def run(*args: str) -> tuple[int, str]:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
        code = main(list(args))
    return code, buf.getvalue()


class TestSaveFile(unittest.TestCase):
    sg = SaveGame.load(EX / "sample.echiquier")

    def test_basics(self):
        self.assertEqual(self.sg.player, "blue")
        self.assertEqual(self.sg.elapsed, 3 * 3600)
        self.assertIn("Altheia", self.sg.theater)

    def test_report(self):
        a = self.sg.aar()
        blue = next(s for s in a["sides"] if s["id"] == "blue")
        self.assertEqual(len(blue["losses"]), 1)
        self.assertEqual(len(blue["kills"]), 2)
        self.assertEqual(blue["score"], blue["kill_points"] - blue["lost_points"])
        md = self.sg.aar_markdown()
        self.assertIn("## Scoreboard", md)
        self.assertIn("MBDA Meteor", md)

    def test_diff_and_units(self):
        d = diff(SaveGame.load(EX / "sample_early.echiquier"), self.sg)
        self.assertEqual([x["key"] for x in d["sides"]["blue"]["new_losses"]], ["RAFALE-M"])
        rows = unit_table(self.sg, "red")
        self.assertTrue(rows and all(r["side"] == "red" for r in rows))

    def test_rejects_other_files(self):
        with self.assertRaises(SaveFormatError):
            SaveGame.from_text("{}")
        with self.assertRaises(SaveFormatError):
            SaveGame.from_text("not json")


class TestCLI(unittest.TestCase):
    def test_info_and_db(self):
        self.assertEqual(run("info")[0], 0)
        code, out = run("db", "show", "METEOR")
        self.assertEqual(code, 0)
        self.assertIn("Rafale M", out)
        code, out = run("db", "list", "weapons", "--cls", "SAM", "-f", "json")
        self.assertTrue(all(r["cls"] == "SAM" for r in json.loads(out)))
        self.assertEqual(run("db", "validate")[0], 0)
        self.assertEqual(run("db", "show", "NOPE")[0], 2)

    def test_export(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(run("db", "export", d, "-f", "csv")[0], 0)
            self.assertTrue((Path(d) / "platforms.csv").read_text(encoding="utf-8").startswith("key,"))

    def test_calculators(self):
        for args in (("radar", "--target", "HARPOON"), ("sonar",), ("envelope", "METEOR"), ("pk", "SM-6", "--target", "P800"),
                     ("ssk",), ("aircraft",), ("tma",)):
            code, out = run(*args)
            self.assertEqual(code, 0, args)
            self.assertTrue(out.strip(), args)

    def test_simulations_json(self):
        code, out = run("salvo", "--ships", "FREMM", "--raid", "HARPOON:4", "--runs", "3", "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["runs"], 3)
        code, out = run("bvr", "--blue", "RAFALE-M:2", "--red", "SU-35S:2", "--runs", "2", "--json")
        self.assertEqual(code, 0)
        self.assertIn("p_blue_win", json.loads(out))

    def test_aar(self):
        code, out = run("aar", str(EX / "sample.echiquier"))
        self.assertEqual(code, 0)
        self.assertIn("After-action report", out)
        code, out = run("aar", str(EX / "sample.echiquier"), "--compare", str(EX / "sample_early.echiquier"))
        self.assertEqual(json.loads(out)["elapsed"], "2h00")


if __name__ == "__main__":
    unittest.main()
