# SPDX-License-Identifier: Apache-2.0
"""`quarter-proofs journal`: balanced journal entries from payouts that tie gross to net. Every id is made up."""

import contextlib
import io
import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from quarter import money, proofs
from quarter.nickel import journal


def answer(pid, payout, status="ties", currency="USD", **buckets):
    a = {"payout_id": pid, "currency": currency, "payout_minor": payout, "status": status}
    for b in ("charges", "refunds", "disputes", "fees", "other"):
        a[f"{b}_minor"] = buckets.get(b, 0)
    return a


def proved(*answers, whys=None):
    return {
        "answers": list(answers),
        "whys": whys or {},
        "lines": {a["payout_id"]: ["recon.csv line 2"] for a in answers},
    }


def sides(result, entry):
    rows = [x for x in result["lines"] if x["entry"] == entry]
    cur = rows[0]["currency"]
    debit = sum(money.to_minor(x["debit"], cur) for x in rows if x["debit"])
    credit = sum(money.to_minor(x["credit"], cur) for x in rows if x["credit"])
    return rows, debit, credit


class Journal(unittest.TestCase):
    def test_a_payout_that_ties_is_one_balanced_entry(self):
        r = journal.build(
            proved(answer("po_1", 36153, charges=39900, refunds=-2500, fees=-1247)), {"po_1": date(2026, 11, 6)}
        )
        rows, debit, credit = sides(r, "payout-po_1")
        self.assertEqual((debit, credit), (39900, 39900))
        self.assertEqual(
            [(x["account"], x["debit"], x["credit"]) for x in rows],
            [
                ("Bank", "361.53", ""),
                ("Sales", "", "399.00"),
                ("Refunds", "25.00", ""),
                ("Payment processor fees", "12.47", ""),
            ],
        )

    def test_a_won_dispute_is_a_credit_and_a_lost_one_a_debit(self):
        r = journal.build(
            proved(answer("po_w", 1500, disputes=1500), answer("po_l", 8000, charges=58000, disputes=-50000)),
            {"po_w": date(2026, 11, 9), "po_l": date(2026, 11, 9)},
        )
        won = next(x for x in r["lines"] if x["entry"] == "payout-po_w" and x["account"] == "Disputes")
        lost = next(x for x in r["lines"] if x["entry"] == "payout-po_l" and x["account"] == "Disputes")
        self.assertEqual((won["credit"], lost["debit"]), ("15.00", "500.00"))

    def test_a_negative_payout_credits_the_bank(self):
        r = journal.build(proved(answer("po_n", -2000, refunds=-2000)), {"po_n": date(2026, 11, 9)})
        bank = next(x for x in r["lines"] if x["account"] == "Bank")
        self.assertEqual((bank["debit"], bank["credit"]), ("", "20.00"))
        self.assertEqual(sides(r, "payout-po_n")[1:], (2000, 2000))

    def test_a_payout_that_does_not_tie_is_listed_never_forced(self):
        r = journal.build(
            proved(answer("po_off", 30012, status="off", charges=32000), whys={"po_off": "off by -10.00 USD"}),
            {"po_off": date(2026, 11, 10)},
        )
        self.assertEqual(r["lines"], [])
        self.assertEqual((r["answers"][0]["status"], r["answers"][0]["why"]), ("not_journaled", "off by -10.00 USD"))

    def test_no_payout_date_means_no_entry(self):
        r = journal.build(proved(answer("po_x", 100, charges=100)), {})
        self.assertEqual(r["counts"], {"journaled": 0, "not_journaled": 1})

    def test_accounts_can_be_renamed_and_zero_buckets_are_left_out(self):
        r = journal.build(
            proved(answer("po_1", 100, charges=100)), {"po_1": date(2026, 11, 6)}, {"bank": "Operating Checking"}
        )
        self.assertEqual([x["account"] for x in r["lines"]], ["Operating Checking", "Sales"])

    def test_a_zero_decimal_currency_is_written_without_decimals(self):
        r = journal.build(
            proved(answer("po_y", 11568, currency="JPY", charges=12000, fees=-432)), {"po_y": date(2026, 11, 12)}
        )
        self.assertEqual([x["debit"] or x["credit"] for x in r["lines"]], ["11568", "12000", "432"])


class NotInTheJournal(unittest.TestCase):
    def test_rows_of_a_payout_the_report_lacks_and_rows_of_no_payout_are_listed(self):
        g = proved(answer("po_A", 1000, charges=1000))
        g["rows_without_payout"] = [
            {"payout_id": "po_B", "currency": "USD", "rows_net_minor": 4758, "rows": 2, "lines": ["recon.csv line 5"]}
        ]
        g["rows_citing_no_payout"] = {"rows": 1, "lines": ["recon.csv line 9"]}
        r = journal.build(g, {"po_A": "2026-11-06"})
        self.assertEqual(r["counts"], {"journaled": 1, "not_journaled": 0})
        text = journal.summary(r)
        self.assertTrue(
            text.startswith(
                "1 payout(s) journaled, 0 not journaled; not in the journal either: 1 payout(s) the payouts report "
                "does not hold, 1 row(s) that name no payout.\n"
            )
        )
        self.assertIn(
            "- po_B: not journaled: 2 row(s) of 47.58 USD name this payout, which the payouts report does not hold "
            "(recon.csv line 5)",
            text,
        )
        self.assertIn("- 1 row(s) name no payout, so no entry holds them (recon.csv line 9)", text)

    def test_nothing_missed_adds_no_line(self):
        r = journal.build(proved(answer("po_A", 1000, charges=1000)), {"po_A": "2026-11-06"})
        self.assertEqual(journal.summary(r), "1 payout(s) journaled, 0 not journaled.")


class Command(unittest.TestCase):
    def test_a_bad_account_key_is_refused_before_anything_is_read(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = proofs.main(["journal", "recon.csv", "--account", "cash=Till"])
        self.assertEqual(code, 2)
        self.assertIn("KEY one of bank, charges", err.getvalue())


if __name__ == "__main__":
    unittest.main()
