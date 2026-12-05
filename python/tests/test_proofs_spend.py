# SPDX-License-Identifier: Apache-2.0
"""`quarter-proofs spend`: money out by category from a rules file the person owns, never guessed.

Every payee and amount here is made up. Money out is negative, money in positive, as Quarter Ingest reads them.
"""

import contextlib
import csv
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from stand_in import CONTRACT, StandIn, lines
from test_proofs_recurring import item, rec

from quarter import files, proofs
from quarter.nickel import spend

RULES = """
[[rule]]
name = "Food"
contains = ["corner cafe", "bistro"]

[[rule]]
name = "Home"
contains = ["maple court rent"]

[[rule]]
name = "Cafe first"
contains = ["cafe"]
"""


class Spend(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.rules = Path(tmp.name) / "rules.toml"
        self.rules.write_text(RULES, encoding="utf-8")

    def check(self, records, **kw):
        return spend.check(records, rules=str(self.rules), **kw)

    def of(self, result, kind, category=None):
        return [a for a in result["answers"] if a["kind"] == kind and (category is None or a["category"] == category)]

    def test_totals_each_category_and_cites_every_line(self):
        r = self.check(
            [
                rec("CORNER CAFE", "2026-11-02", -500, 2),
                rec("BLUE DOOR BISTRO", "2026-11-03", -2400, 3),
                rec("MAPLE COURT RENT", "2026-11-01", -185000, 4),
            ]
        )
        food = self.of(r, "category", "Food")[0]
        self.assertEqual((food["amount_minor"], food["count"]), (2900, 2))
        self.assertEqual(food["lines"], ["bank.csv line 2", "bank.csv line 3"])
        self.assertEqual(self.of(r, "category", "Home")[0]["amount_minor"], 185000)
        self.assertEqual(r["out_total"], {"USD": 187900})

    def test_the_first_matching_rule_wins(self):
        r = self.check([rec("CORNER CAFE", "2026-11-02", -500, 2)])
        self.assertEqual([a["category"] for a in self.of(r, "category")], ["Food"])

    def test_a_line_no_rule_matches_is_unmatched_never_guessed(self):
        r = self.check([rec("HARBOR HARDWARE", "2026-11-05", -4200, 2), rec("CORNER CAFE", "2026-11-02", -500, 3)])
        un = self.of(r, "unmatched")[0]
        self.assertEqual((un["category"], un["amount_minor"], un["lines"]), ("unmatched", 4200, ["bank.csv line 2"]))
        self.assertEqual(r["unmatched_lines"], 1)

    def test_with_no_rules_nothing_is_grouped(self):
        r = spend.check([rec("CORNER CAFE", "2026-11-02", -500, 2)])
        self.assertEqual(self.of(r, "category"), [])
        self.assertEqual(self.of(r, "unmatched")[0]["amount_minor"], 500)
        self.assertIn("pass --rules", spend.summary(r))

    def test_money_in_is_kept_apart_from_spending(self):
        r = self.check([rec("ACME WORKS PAYROLL", "2026-11-04", 312500, 2), rec("CORNER CAFE", "2026-11-02", -500, 3)])
        self.assertEqual(self.of(r, "money_in")[0]["amount_minor"], 312500)
        self.assertEqual(r["out_total"], {"USD": 500})
        self.assertIsNone(self.of(r, "money_in")[0]["share"])

    def test_the_month_before_is_compared_and_other_months_ignored(self):
        r = self.check(
            [
                rec("CORNER CAFE", "2026-09-02", -9900, 2),
                rec("CORNER CAFE", "2026-10-02", -400, 3),
                rec("CORNER CAFE", "2026-11-02", -500, 4),
            ]
        )
        food = self.of(r, "category", "Food")[0]
        self.assertEqual((r["month"], r["prior_month"]), ("2026-11", "2026-10"))
        self.assertEqual((food["amount_minor"], food["prior_amount_minor"], food["change_minor"]), (500, 400, 100))

    def test_a_chosen_month_and_the_january_wrap(self):
        r = self.check(
            [rec("CORNER CAFE", "2025-12-02", -400, 2), rec("CORNER CAFE", "2026-01-02", -500, 3)], month="2026-01"
        )
        self.assertEqual(r["prior_month"], "2025-12")
        self.assertEqual(self.of(r, "category", "Food")[0]["prior_amount_minor"], 400)

    def test_shares_add_to_one_per_currency(self):
        r = self.check(
            [
                rec("CORNER CAFE", "2026-11-02", -500, 2),
                rec("MAPLE COURT RENT", "2026-11-01", -1500, 3),
                rec("HARBOR HARDWARE", "2026-11-05", -2000, 4),
            ]
        )
        self.assertAlmostEqual(sum(a["share"] for a in r["answers"] if a["kind"] != "money_in"), 1.0, places=3)

    def test_overlapping_statements_count_once_but_same_day_repeats_stay(self):
        q1 = [
            rec("CORNER CAFE", "2026-11-02", -500, 2, file="q1.csv"),
            rec("CORNER CAFE", "2026-11-02", -500, 3, file="q1.csv"),
        ]
        q1b = [
            rec("CORNER CAFE", "2026-11-02", -500, 7, file="q1b.csv"),
            rec("CORNER CAFE", "2026-11-02", -500, 8, file="q1b.csv"),
        ]
        r = self.check(q1 + q1b)
        self.assertEqual((self.of(r, "category", "Food")[0]["amount_minor"], r["merged"]), (1000, 2))

    def test_each_currency_is_totalled_apart(self):
        raw = item("CORNER CAFE", "2026-11-03", -700, 3)
        raw["record"]["currency"] = "EUR"
        eur = files.to_record(raw)
        r = self.check([rec("CORNER CAFE", "2026-11-02", -500, 2), eur])
        self.assertEqual(r["out_total"], {"USD": 500, "EUR": 700})


class Command(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        (self.dir / "nov.csv").write_text("nov bytes")
        self.rules = self.dir / "rules.toml"
        self.rules.write_text(RULES, encoding="utf-8")

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        canned = {
            "nov.csv": lines(
                CONTRACT,
                item("CORNER CAFE", "2026-11-02", -500, 2, file="nov.csv"),
                item("HARBOR HARDWARE", "2026-11-05", -4200, 3, file="nov.csv"),
            )
        }
        with StandIn(outputs=canned), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = proofs.main(["spend", *[str(a) for a in args]])
        return code, out.getvalue(), err.getvalue()

    def test_writes_answers_and_exits_1_when_a_line_is_unmatched(self):
        code, out, _ = self.run_cli(self.dir / "nov.csv", "--rules", self.rules, "--out", self.dir / "ans")
        self.assertEqual(code, 1, out)
        with (self.dir / "ans/answers.csv").open(encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual({r["kind"] for r in rows}, {"category", "unmatched"})
        jsonl = (self.dir / "ans/answers.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(jsonl), len(rows))
        self.assertIn("1 line(s) match no rule", out)

    def test_a_bad_month_or_a_missing_rules_file_is_refused(self):
        self.assertEqual(self.run_cli(self.dir / "nov.csv", "--month", "2026-13")[0], 2)
        self.assertEqual(self.run_cli(self.dir / "nov.csv", "--rules", self.dir / "none.toml")[0], 2)

    def test_json_flag_prints_the_result(self):
        _code, out, _ = self.run_cli(self.dir / "nov.csv", "--rules", self.rules, "--out", self.dir / "ans", "--json")
        self.assertEqual(json.loads(out)["format"], spend.FORMAT)


if __name__ == "__main__":
    unittest.main()
