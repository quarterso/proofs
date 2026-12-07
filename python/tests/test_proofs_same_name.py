# SPDX-License-Identifier: Apache-2.0
"""Two different files that share a name (oct/transactions.csv, nov/transactions.csv) are two files, never one.

The readers name a record's file by its base name, and the overlap merges (recurring.dedupe, flux.lines, ap) tell
files apart by that name. Before, two downloads that overlapped and shared a name were counted twice, and two payment
files that shared a name lost the second file's payments. Every name is made up."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from stand_in import CONTRACT, StandIn, lines
from test_proofs_1099 import pay
from test_proofs_recurring import item

from quarter import files, proofs


class Cited(unittest.TestCase):
    def test_names_that_differ_are_left_as_the_reader_gave_them(self):
        got = [files.to_record(item("ACME", "2026-06-01", -500, 2, file="a.csv"))]
        self.assertIs(proofs._cited(got, "x/a.csv", ["x/a.csv", "y/b.csv"]), got)

    def test_a_shared_name_is_cited_by_the_path_given_for_records_and_raw_items(self):
        rec = [files.to_record(item("ACME", "2026-06-01", -500, 2, file="t.csv"))]
        raw = [item("ACME", "2026-06-01", -500, 2, file="t.csv")]
        names = ["oct/t.csv", "nov/t.csv"]
        self.assertEqual(proofs._cited(rec, "nov/t.csv", names)[0].file, "nov/t.csv")
        self.assertEqual(proofs._cited(raw, "nov/t.csv", names)[0]["file"], "nov/t.csv")
        self.assertEqual(raw[0]["file"], "t.csv")  # the reader's own item is not changed


class Commands(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        for month in ("oct", "nov"):
            (self.dir / month).mkdir()

    def cli(self, canned, *args):
        for key in canned:
            (self.dir / key).write_text(f"{key} bytes")
        out = io.StringIO()
        with StandIn(outputs=canned), contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = proofs.main([str(a) for a in args])
        return code, out.getvalue()

    def test_two_overlapping_downloads_that_share_a_name_are_merged_once(self):
        shared = item("CITY POWER", "2026-06-12", -12727, 3, file="transactions.csv")
        canned = {
            "oct/transactions.csv": lines(
                CONTRACT, item("RENT", "2026-06-01", -185000, 2, file="transactions.csv"), shared
            ),
            "nov/transactions.csv": lines(CONTRACT, {**shared, "line": 2}),
        }
        code, out = self.cli(
            canned,
            "spend",
            self.dir / "oct/transactions.csv",
            self.dir / "nov/transactions.csv",
            "--month",
            "2026-06",
            "--out",
            self.dir / "s",
        )
        self.assertEqual(code, 1, out)  # no rules file, so every line is unmatched and listed
        self.assertIn("Spending in 2026-06: 1,977.27 USD out", out)
        self.assertIn("1 overlapping line(s) merged", out)

    def test_the_same_ledger_export_saved_in_two_folders_counts_once(self):
        books = pay("2026-03-01", 45000, "e-1", "Alder Design")
        export = lines(CONTRACT, *books).replace('"books.csv"', '"General Ledger.csv"')
        canned = {f"{m}/General Ledger.csv": export for m in ("oct", "nov")}
        code, out = self.cli(
            canned,
            "1099",
            self.dir / "oct/General Ledger.csv",
            self.dir / "nov/General Ledger.csv",
            "--year",
            "2026",
            "--threshold",
            "600",
            "--out",
            self.dir / "v",
        )
        self.assertEqual(code, 0, out)
        rows = [json.loads(x) for x in (self.dir / "v/answers.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual([(r["kind"], r["paid_minor"]) for r in rows], [("under", 45000)])


if __name__ == "__main__":
    unittest.main()
