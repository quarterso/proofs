# SPDX-License-Identifier: Apache-2.0
"""Quarter Proofs `recurring` against the authoritative simulated personal statements (fixtures/personal/avery),
read through the REAL quarter-ingest binary. The answer key (answers.json) was produced by the generator
fixtures/personal/simulate_personal.py; every person and number in it is made up.

Skipped unless QUARTER_INGEST_BIN names the built binary (CI's contract job and the laptop set it), like
test_real_reader. The acceptance bar (R1): all 8 recurring payees found with the right cadence (including the
31st-of-month payee that bills on the last day of short months, the biweekly payroll as income, and the variable
utility), the one price rise with its old and new amounts, the pharmacy duplicate, the four fees, the subscription
refund kept out of price_rise/new_recurring, none of the seven not-recurring payees called recurring, and the two
overlapping card downloads merged to exactly answers.overlap.shared_lines.
"""

import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from quarter import files
from quarter.nickel import recurring

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "personal" / "avery"
RECUR_KINDS = {"recurring", "price_rise", "variable", "new_recurring"}


def _read(*names):
    records = []
    for n in names:
        records += files.read(FIXTURE / n)
    return records


@unittest.skipUnless(os.environ.get("QUARTER_INGEST_BIN"), "set QUARTER_INGEST_BIN to the built quarter-ingest to run")
class Acceptance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = json.loads((FIXTURE / "answers.json").read_text(encoding="utf-8"))
        cls.result = recurring.check(_read("card-signed.csv", "checking-signed.csv"))
        cls.by_payee = {}
        for a in cls.result["answers"]:
            cls.by_payee.setdefault(a["payee"], []).append(a)

    def look(self, payee):
        return self.by_payee.get(recurring.normalise(payee), [])

    def test_all_eight_recurring_found_with_the_right_cadence(self):
        for r in self.key["recurring"]:
            got = [a for a in self.look(r["payee"]) if a["kind"] in RECUR_KINDS]
            self.assertTrue(got, f"{r['payee']} not found as recurring")
            self.assertIn(r["cadence"], [a["cadence"] for a in got], r["payee"])

    def test_the_variable_utility_is_labelled_variable_not_a_rise(self):
        for r in self.key["recurring"]:
            if r.get("variable"):
                kinds = [a["kind"] for a in self.look(r["payee"])]
                self.assertIn("variable", kinds, r["payee"])
                self.assertNotIn("price_rise", kinds, r["payee"])

    def test_the_one_price_rise_with_old_and_new(self):
        for pr in self.key["price_rise"]:
            got = [a for a in self.look(pr["payee"]) if a["kind"] == "price_rise"]
            self.assertEqual(len(got), 1, pr["payee"])
            self.assertEqual(
                (got[0]["old_amount_minor"], got[0]["new_amount_minor"]), (pr["old_cents"], pr["new_cents"])
            )

    def test_the_pharmacy_duplicate(self):
        for d in self.key["duplicate"]:
            self.assertTrue(any(a["kind"] == "duplicate" for a in self.look(d["payee"])), d["payee"])

    def test_the_four_fees(self):
        for f in self.key["fee"]:
            self.assertTrue(any(a["kind"] == "fee" for a in self.look(f["payee"])), f["payee"])

    def test_the_refund_is_not_a_price_change_or_a_new_payee(self):
        for rf in self.key["refund"]:
            kinds = [a["kind"] for a in self.look(rf["payee"])]
            self.assertNotIn("price_rise", kinds, rf["payee"])
            self.assertNotIn("new_recurring", kinds, rf["payee"])
            self.assertTrue(any(k in RECUR_KINDS for k in kinds), f"{rf['payee']} recurring charge lost")

    def test_none_of_the_not_recurring_is_called_recurring(self):
        for nr in self.key["not_recurring"]:
            got = [a["kind"] for a in self.look(nr["payee"]) if a["kind"] in RECUR_KINDS]
            self.assertEqual(got, [], f"{nr['payee']} wrongly called {got}")

    def test_no_answer_the_key_does_not_expect(self):
        """Exact sets, not just "found": an extra recurring payee, duplicate, fee or price rise fails here."""
        norm = recurring.normalise
        want = {
            "recurring": {norm(r["payee"]) for r in self.key["recurring"]},
            "duplicate": {norm(d["payee"]) for d in self.key["duplicate"]},
            "fee": {norm(f["payee"]) for f in self.key["fee"]},
            "price_rise": {norm(p["payee"]) for p in self.key["price_rise"]},
        }
        got = {
            "recurring": {p for p, a in self.by_payee.items() if RECUR_KINDS & {x["kind"] for x in a}},
            "duplicate": {p for p, a in self.by_payee.items() if any(x["kind"] == "duplicate" for x in a)},
            "fee": {p for p, a in self.by_payee.items() if any(x["kind"] == "fee" for x in a)},
            "price_rise": {p for p, a in self.by_payee.items() if any(x["kind"] == "price_rise" for x in a)},
        }
        self.assertEqual(got, want)

    def test_the_overlapping_downloads_merge_to_the_shared_line_count(self):
        q = recurring.check(_read("card-positive-q1.csv", "card-positive-q1b.csv"))
        self.assertEqual(q["merged"], self.key["overlap"]["shared_lines"])


if __name__ == "__main__":
    unittest.main()
