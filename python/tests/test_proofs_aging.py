# SPDX-License-Identifier: Apache-2.0
"""`quarter-proofs aging`: a receivables aging summary against the A/R control account. Every name is made up.

Each trap the reviewer named is its own test, and in each the totals would tie if anything were netted."""

import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from quarter import proofs
from quarter.nickel import aging

AR = "Accounts Receivable"
DAY = "2026-11-30"
ROOT = Path(__file__).resolve().parents[2]


def owed(customer, minor, line, parent=None, currency="USD", as_of=DAY):
    """One aging_line, as Quarter Ingest writes it."""
    return {
        "file": "aging.csv",
        "kind": "books",
        "line": line,
        "record": {
            "type": "aging_line",
            "customer": customer,
            "parent": parent,
            "buckets": [{"label": "Current", "amount_minor": minor}],
            "total_minor": minor,
            "as_of": as_of,
            "currency": currency,
        },
    }


def booked(day, minor, party, line, account=AR, currency="USD"):
    """One ledger_line on the account, naming who it was with (or None)."""
    return {
        "file": "books.csv",
        "kind": "books",
        "line": line,
        "record": {
            "type": "ledger_line",
            "account": account,
            "amount_minor": minor,
            "currency": currency,
            "day": day,
            "entry": f"e{line}",
            "party": party,
            "transaction_type": "Invoice",
        },
    }


def opening(minor, as_of="2025-12-31"):
    return {
        "file": "tb.csv",
        "kind": "books",
        "line": 6,
        "record": {
            "type": "trial_balance_line",
            "account": AR,
            "balance_minor": minor,
            "side": "debit" if minor >= 0 else "credit",
            "as_of": as_of,
            "currency": "USD",
        },
    }


def run(books, aged, **kw):
    return aging.check(books, aged, AR, **kw)


def kinds(result):
    return {(a["kind"], a["customer"], a["currency"]) for a in result["answers"]}


def total(result, currency="USD"):
    (a,) = [a for a in result["answers"] if a["kind"] in aging.TOTAL_KINDS and a["currency"] == currency]
    return a


def customer(result, name):
    (a,) = [a for a in result["answers"] if a["customer"] == name and a["kind"] not in aging.TOTAL_KINDS]
    return a


def no_tie(test, result):
    test.assertFalse([a for a in result["answers"] if a["kind"] in aging.TIED], result["answers"])


class Ties(unittest.TestCase):
    def test_a_ledger_that_matches_every_customer_ties_in_total_and_by_customer(self):
        r = run(
            [
                booked("2026-11-05", 120000, "Brightfen Labs", 7),
                booked("2026-11-12", 25000, "Orchard Lane:East Shop", 8),
            ],
            [owed("Brightfen Labs", 120000, 6), owed("East Shop", 25000, 9, parent="Orchard Lane")],
        )
        self.assertEqual(
            kinds(r),
            {
                ("total_tied", None, "USD"),
                ("tied", "Brightfen Labs", "USD"),
                ("tied", "Orchard Lane:East Shop", "USD"),
            },
        )
        t = total(r)
        self.assertEqual((t["aging_minor"], t["ledger_minor"], t["difference_minor"]), (145000, 145000, 0))
        self.assertEqual(customer(r, "Brightfen Labs")["cites"], ["books.csv line 7"])
        self.assertEqual(customer(r, "Brightfen Labs")["aging_rows"], ["aging.csv:6"])

    def test_the_account_is_found_by_its_name_folded(self):
        r = aging.check(
            [booked("2026-11-05", 5000, "Brightfen Labs", 7)], [owed("Brightfen Labs", 5000, 6)], "accounts receivable"
        )
        self.assertEqual(total(r)["kind"], "total_tied")
        self.assertEqual(r["account"], AR)

    def test_a_customer_name_that_differs_only_by_case_is_another_customer(self):
        # Same customer to a person, not to the check until a name map says so: never tied.
        for party in ("brightfen labs", "Brightfen  Labs", "Brightfen Labs.", " Brightfen Labs"):
            r = run([booked("2026-11-05", 5000, party, 7)], [owed("Brightfen Labs", 5000, 6)])
            self.assertEqual(
                kinds(r),
                {("total_offset", None, "USD"), ("aging_only", "Brightfen Labs", "USD"), ("ledger_only", party, "USD")},
                party,
            )
            no_tie(self, r)
        self.assertIn("name map", aging.__doc__)
        shown = io.StringIO()
        with contextlib.redirect_stdout(shown):
            self.assertEqual(proofs.main(["aging", "--help"]), 0)
        help_text = " ".join(shown.getvalue().split())
        self.assertIn("must match the aging's customer name exactly", help_text)
        self.assertIn("aging_only beside ledger_only, never tied. A name map is planned.", help_text)


class Trap1Date(unittest.TestCase):
    """The balance is taken on the aging's own day: never today, never the ledger's last day."""

    def test_lines_after_the_agings_day_are_left_out_and_counted(self):
        # Counted to its last day, the ledger would hold 1,700.00 and tie with an aging of 1,700.00 a week later.
        books = [booked("2026-11-05", 120000, "Brightfen Labs", 7), booked("2026-12-03", 50000, "Brightfen Labs", 8)]
        r = run(books, [owed("Brightfen Labs", 120000, 6)])
        t = total(r)
        self.assertEqual(
            (t["kind"], t["ledger_minor"], t["later_lines"], t["later_minor"]), ("total_tied", 120000, 1, 50000)
        )
        self.assertEqual(r["later_lines"], 1)
        self.assertIn("1 ledger line(s) dated after 2026-11-30, +500.00 USD in all, are left out", t["why"])
        # The same ledger against the later aging differs: the later line is not in its balance either way.
        later = run(books, [owed("Brightfen Labs", 170000, 6, as_of="2026-12-31")])
        self.assertEqual((total(later)["kind"], total(later)["ledger_minor"]), ("total_tied", 170000))
        early = run(books, [owed("Brightfen Labs", 170000, 6)])
        self.assertEqual((total(early)["kind"], total(early)["difference_minor"]), ("total_differs", -50000))
        no_tie(self, early)

    def test_the_day_is_the_agings_and_a_line_on_the_day_counts(self):
        r = run([booked(DAY, 100, "A", 7), booked("2026-12-01", 100, "A", 8)], [owed("A", 100, 6)])
        self.assertEqual((r["as_of"], total(r)["ledger_minor"]), (DAY, 100))

    def test_a_ledger_with_no_line_on_or_before_the_day_is_not_a_zero_balance(self):
        # The aging owes nothing in total (a credit and a balance), and an empty ledger would read as zero: not a tie.
        r = run([booked("2026-12-02", 500, "A", 7)], [owed("A", 500, 6), owed("B", -500, 7)])
        t = total(r)
        self.assertEqual(
            (t["kind"], t["ledger_minor"], t["difference_minor"], t["aging_minor"]), ("total_no_ledger", None, None, 0)
        )
        self.assertIn("No line is not a zero balance", t["why"])
        self.assertEqual(t["later_lines"], 1)
        no_tie(self, r)

    def test_an_aging_with_no_day_or_two_days_is_refused(self):
        with self.assertRaisesRegex(ValueError, "does not say the day"):
            run([booked(DAY, 1, "A", 7)], [owed("A", 1, 6, as_of=None)])
        with self.assertRaisesRegex(ValueError, "more than one day"):
            run([booked(DAY, 1, "A", 7)], [owed("A", 1, 6), owed("B", 1, 7, as_of="2026-10-31")])

    def test_an_opening_balance_counts_and_must_be_before_the_day(self):
        r = run(
            [booked("2026-11-05", 100, "A", 7), booked("2025-12-20", 999, "A", 8)],
            [owed("A", 400, 6)],
            opening_items=[opening(300)],
        )
        t = total(r)
        # The line before the opening day is in the opening balance, so it is not counted again.
        self.assertEqual((t["kind"], t["ledger_minor"]), ("total_offset", 400))
        with self.assertRaisesRegex(ValueError, "not before"):
            run([booked(DAY, 1, "A", 7)], [owed("A", 1, 6)], opening_items=[opening(1, as_of=DAY)])

    def test_a_line_on_the_account_with_no_date_is_refused(self):
        with self.assertRaisesRegex(ValueError, "books.csv line 7: a line on Accounts Receivable has no date"):
            run([booked("", 100, "A", 7)], [owed("A", 100, 6)])


class Trap2Credits(unittest.TestCase):
    """A customer's credit in the aging and unapplied cash in the ledger are two facts, never offset."""

    def test_a_credit_is_never_set_against_another_customers_balance(self):
        # Aging: A owes 500.00, B holds a 200.00 credit: 300.00 in all. Ledger: A's invoice of 500.00 and B's
        # unapplied 200.00 booked against A: 300.00 in all. Equal totals, two customers wrong.
        books = [booked("2026-11-05", 50000, "A", 7), booked("2026-11-20", -20000, "A", 8)]
        r = run(books, [owed("A", 50000, 6), owed("B", -20000, 7)])
        self.assertEqual((total(r)["kind"], total(r)["difference_minor"]), ("total_offset", 0))
        # B's credit is not in the ledger (over by 200.00) and A's balance is short (under by 200.00): both shown.
        self.assertEqual((total(r)["over_minor"], total(r)["under_minor"]), (20000, 20000))
        self.assertIn("over the aging by 200.00 USD and under it by 200.00 USD", total(r)["why"])
        line = [x for x in aging.summary(r).splitlines() if "total" in x and "USD" in x and "Does" in x]
        self.assertEqual(len(line), 1)
        self.assertTrue(line[0].startswith("Does not tie: USD total"), line[0])
        a, b = customer(r, "A"), customer(r, "B")
        self.assertEqual(
            (a["kind"], a["aging_minor"], a["ledger_minor"], a["difference_minor"]), ("differs", 50000, 30000, -20000)
        )
        self.assertEqual(
            (b["kind"], b["aging_minor"], b["ledger_minor"], b["difference_minor"]), ("aging_only", -20000, None, 20000)
        )
        no_tie(self, r)

    def test_a_credit_against_one_customers_debit_is_not_a_tie(self):
        # A's aging says 100.00 owed, its ledger a 100.00 credit: the same size, opposite sides.
        r = run(
            [booked("2026-11-05", -10000, "A", 7), booked("2026-11-06", 20000, "B", 8)],
            [owed("A", 10000, 6), owed("B", -10000, 7)],
        )
        self.assertEqual(customer(r, "A")["difference_minor"], -20000)
        self.assertEqual(customer(r, "B")["difference_minor"], 30000)
        self.assertEqual(total(r)["kind"], "total_differs")
        no_tie(self, r)

    def test_a_credit_in_both_ties_as_a_credit(self):
        r = run([booked("2026-10-01", 40000, "A", 7), booked("2026-10-20", -55000, "A", 8)], [owed("A", -15000, 6)])
        a = customer(r, "A")
        self.assertEqual((a["kind"], a["ledger_side"], a["ledger_minor"]), ("tied", "credit", -15000))


class Trap3OnlyOneSide(unittest.TestCase):
    def test_a_customer_on_one_side_only_is_its_own_answer(self):
        # B only in the aging and C only in the ledger, each 50.00: the totals are equal and still no tie.
        r = run(
            [booked("2026-11-05", 10000, "A", 7), booked("2026-11-06", 5000, "C", 8)],
            [owed("A", 10000, 6), owed("B", 5000, 7)],
        )
        self.assertEqual(
            kinds(r),
            {
                ("total_offset", None, "USD"),
                ("tied", "A", "USD"),
                ("aging_only", "B", "USD"),
                ("ledger_only", "C", "USD"),
            },
        )
        self.assertEqual(customer(r, "B")["difference_minor"], -5000)
        self.assertEqual(customer(r, "C")["difference_minor"], 5000)
        self.assertEqual(customer(r, "C")["cites"], ["books.csv line 8"])
        self.assertNotEqual(total(r)["kind"], "total_tied")

    def test_a_customer_the_ledger_shows_paid_in_full_is_counted_not_an_answer(self):
        r = run(
            [
                booked("2026-11-05", 10000, "A", 7),
                booked("2026-11-06", 5000, "C", 8),
                booked("2026-11-07", -5000, "C", 9),
            ],
            [owed("A", 10000, 6)],
        )
        self.assertEqual(kinds(r), {("total_tied", None, "USD"), ("tied", "A", "USD")})
        self.assertEqual((r["cleared_customers"], r["cleared_names"]), (1, ["C"]))

    def test_cleared_customers_are_named_sorted(self):
        books = [booked("2026-11-05", 10000, "A", 7)]
        for n, who in enumerate(("Zeta Works", "Alder Co", "Mill Road")):
            books += [booked("2026-11-06", 700, who, 10 + 2 * n), booked("2026-11-07", -700, who, 11 + 2 * n)]
        r = run(books, [owed("A", 10000, 6)])
        self.assertEqual((r["cleared_customers"], r["cleared_names"]), (3, ["Alder Co", "Mill Road", "Zeta Works"]))
        self.assertIn("Alder Co, Mill Road, Zeta Works", aging.summary(r))

    def test_only_lines_on_or_before_the_day_clear_a_customer(self):
        # +500.00 before the day and -500.00 after it: on the day the ledger holds 500.00, so C is not cleared.
        books = [
            booked("2026-11-05", 10000, "A", 7),
            booked("2026-11-20", 50000, "C", 8),
            booked("2026-12-02", -50000, "C", 9),
        ]
        r = run(books, [owed("A", 10000, 6)])
        c = customer(r, "C")
        self.assertEqual((c["kind"], c["ledger_minor"], c["cites"]), ("ledger_only", 50000, ["books.csv line 8"]))
        self.assertEqual((r["cleared_customers"], r["cleared_names"]), (0, []))
        self.assertEqual((total(r)["later_lines"], total(r)["later_minor"]), (1, -50000))


class Trap4Unassigned(unittest.TestCase):
    def test_lines_naming_no_customer_are_shown_and_stop_any_customer_tying(self):
        # Two lines with no customer net to zero, so the totals are equal; A's amounts are equal too. Neither ties.
        books = [
            booked("2026-11-05", 10000, "A", 7),
            booked("2026-11-08", 7000, None, 8),
            booked("2026-11-09", -7000, " ", 9),
        ]
        r = run(books, [owed("A", 10000, 6)])
        u = customer(r, None)
        self.assertEqual((u["kind"], u["ledger_lines"], u["ledger_minor"]), ("unassigned", 2, 0))
        self.assertEqual(u["cites"], ["books.csv line 8", "books.csv line 9"])
        self.assertEqual(customer(r, "A")["kind"], "unproved")
        self.assertEqual(total(r)["kind"], "total_offset")
        no_tie(self, r)

    def test_an_opening_balance_names_no_customer(self):
        r = run(
            [booked("2026-11-05", 10000, "A", 7)],
            [owed("A", 10000, 6), owed("B", 300, 7)],
            opening_items=[opening(300)],
        )
        u = customer(r, None)
        self.assertEqual((u["kind"], u["ledger_minor"], u["ledger_lines"]), ("unassigned", 300, 0))
        self.assertIn("opening balance of +3.00 USD names no customer", u["why"])
        self.assertEqual((customer(r, "A")["kind"], customer(r, "B")["kind"]), ("unproved", "aging_only"))
        self.assertEqual(total(r)["kind"], "total_offset")
        no_tie(self, r)


class Trap5Side(unittest.TestCase):
    def test_a_credit_balance_never_ties_with_an_aging_that_is_owed(self):
        r = run([booked("2026-11-05", -10000, "A", 7)], [owed("A", 10000, 6)])
        t = total(r)
        self.assertEqual(
            (t["kind"], t["ledger_side"], t["ledger_minor"], t["aging_minor"]),
            ("total_wrong_side", "credit", -10000, 10000),
        )
        self.assertIn("A/R is a debit account", t["why"])
        no_tie(self, r)

    def test_the_rule_is_stated(self):
        self.assertIn("A/R is a debit account", aging.__doc__)
        self.assertIn("positive numbers for money owed", aging.__doc__)


class Trap6Currency(unittest.TestCase):
    def test_each_currency_is_its_own_answer_never_mixed(self):
        # 100.00 owed in USD; the ledger holds 100.00 in EUR. Mixed, they would tie.
        r = run([booked("2026-11-05", 10000, "A", 7, currency="EUR")], [owed("A", 10000, 6)])
        self.assertEqual(
            kinds(r),
            {
                ("total_no_ledger", None, "USD"),
                ("aging_only", "A", "USD"),
                ("total_differs", None, "EUR"),
                ("ledger_only", "A", "EUR"),
            },
        )
        self.assertIsNone(total(r, "EUR")["aging_minor"])
        no_tie(self, r)

    def test_a_blank_or_a_float_total_is_refused_never_zero(self):
        for bad in (None, 100.0, "100", True):
            aged = owed("A", 1, 6)
            aged["record"]["total_minor"] = bad
            with self.assertRaisesRegex(ValueError, "aging.csv line 6: the row has no total"):
                run([booked(DAY, 1, "A", 7)], [aged])


class Refusals(unittest.TestCase):
    def test_what_is_not_an_aging_or_not_in_the_books_is_refused(self):
        with self.assertRaisesRegex(ValueError, "not a receivables aging summary"):
            run([booked(DAY, 1, "A", 7)], [booked(DAY, 1, "A", 7)])
        with self.assertRaisesRegex(ValueError, "lists no customer"):
            run([booked(DAY, 1, "A", 7)], [])
        with self.assertRaisesRegex(ValueError, "no account named Accounts Receivable"):
            run([booked(DAY, 1, "A", 7, account="Sales")], [owed("A", 1, 6)])
        with self.assertRaisesRegex(ValueError, "no ledger lines"):
            run([], [owed("A", 1, 6)])

    def test_the_command_needs_an_aging_and_an_account(self):
        for args in (["b.csv", "--aging", "a.csv"], ["b.csv", "--account", AR], ["--aging", "a.csv", "--account", AR]):
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(proofs.main(["aging", *args]), 2, args)


@unittest.skipUnless(os.environ.get("QUARTER_INGEST_BIN"), "needs QUARTER_INGEST_BIN (quarter-ingest 0.3.7 or newer)")
class RealReader(unittest.TestCase):
    def test_the_example_reads_through_quarter_ingest_and_offsets(self):
        ex = ROOT / "examples/aging/exports"
        with tempfile.TemporaryDirectory() as tmp:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = proofs.main(
                    [
                        "aging",
                        str(ex / "books.csv"),
                        "--aging",
                        str(ex / "aging.csv"),
                        "--account",
                        "Accounts Receivable (A/R)",
                        "--out",
                        str(Path(tmp) / "ans"),
                    ]
                )
            self.assertEqual(code, 1)
            self.assertTrue(
                out.getvalue().startswith(
                    "Aging against Accounts Receivable (A/R) at 2026-11-30: USD total "
                    "equal only by offsetting differences."
                )
            )
            self.assertIn("\nDoes not tie: USD total equal only by offsetting differences: ", out.getvalue())
            self.assertTrue((Path(tmp) / "ans/answers.jsonl").is_file())


if __name__ == "__main__":
    unittest.main()
