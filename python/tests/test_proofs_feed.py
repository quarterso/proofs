# SPDX-License-Identifier: Apache-2.0
"""proofs feed: a stretch the books missed, an entry posted twice, and every other unmatched line kept in view."""

import contextlib
import io
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_proofs_books_bank import ACCOUNT, ledger
from test_proofs_recurring import rec

from quarter import proofs
from quarter.nickel import books_bank, feed


def of(result, kind):
    return [a for a in result["answers"] if a["kind"] == kind]


# Booked on the 2nd and the 12th; the bank also shows three lines in between and one after.
BOOKS = [ledger("2026-11-02", 174860, "dep-1"), ledger("2026-11-12", 92015, "dep-2")]
BANK = [
    rec("TRANSFER", "2026-11-02", 174860, 2),
    rec("TRANSFER", "2026-11-06", 31040, 3),
    rec("RENT", "2026-11-09", -45000, 4),
    rec("FEE", "2026-11-10", -1200, 5),
    rec("TRANSFER", "2026-11-12", 92015, 6),
]


class Gap(unittest.TestCase):
    def test_a_stretch_with_no_books_line_and_unbooked_bank_lines_is_one_gap(self):
        r = feed.check(BOOKS, BANK, ACCOUNT)
        (g,) = of(r, "gap")
        self.assertEqual((g["day"], g["to"], g["lines"]), ("2026-11-03", "2026-11-11", 3))
        self.assertEqual((g["in_minor"], g["out_minor"], g["amount_minor"]), (31040, 46200, -15160))
        self.assertEqual(g["bank"], ["bank.csv line 3", "bank.csv line 4", "bank.csv line 5"])
        self.assertEqual(r["counts"], {"gap": 1, "duplicate": 0, "books_only": 0, "bank_only": 0})

    def test_a_shorter_stretch_leaves_the_bank_line_on_its_own(self):
        books = [ledger("2026-11-02", 100, "a"), ledger("2026-11-05", 200, "b")]
        bank = [rec("A", "2026-11-02", 100, 2), rec("FEE", "2026-11-04", -1200, 3), rec("B", "2026-11-05", 200, 4)]
        r = feed.check(books, bank, ACCOUNT)
        self.assertEqual(r["counts"], {"gap": 0, "duplicate": 0, "books_only": 0, "bank_only": 1})
        self.assertEqual(feed.check(books, bank, ACCOUNT, gap=2)["counts"]["gap"], 1)

    def test_a_quiet_stretch_with_nothing_at_the_bank_is_no_gap(self):
        bank = [BANK[0], BANK[-1]]
        self.assertEqual(feed.check(BOOKS, bank, ACCOUNT)["answers"], [])

    def test_weekend_days_do_not_make_a_gap(self):
        books = [ledger("2026-11-06", 100, "fri"), ledger("2026-11-10", 200, "tue")]
        bank = [rec("A", "2026-11-06", 100, 2), rec("FEE", "2026-11-09", -1200, 3), rec("B", "2026-11-10", 200, 4)]
        self.assertEqual(feed.check(books, bank, ACCOUNT)["counts"]["gap"], 0)


class Duplicate(unittest.TestCase):
    def test_an_entry_in_the_books_twice_and_at_the_bank_once_is_one_pair(self):
        books = [ledger("2026-11-13", -120000, "chk"), ledger("2026-11-13", -120000, "chk-2")]
        r = feed.check(books, [rec("CHECK", "2026-11-13", -120000, 2)], ACCOUNT)
        (d,) = of(r, "duplicate")
        self.assertEqual(d["books"], ["books.csv entry chk", "books.csv entry chk-2"])
        self.assertEqual((d["bank"], d["amount_minor"], r["matched"]), (["bank.csv line 2"], -120000, 0))
        self.assertIn("the bank shows it once", d["why"])

    def test_twice_at_the_bank_too_is_two_matches(self):
        books = [ledger("2026-11-13", -5000, "a"), ledger("2026-11-13", -5000, "b")]
        bank = [rec("X", "2026-11-13", -5000, 2), rec("X", "2026-11-13", -5000, 3)]
        self.assertEqual(feed.check(books, bank, ACCOUNT)["answers"], [])

    def test_a_pair_the_bank_never_shows_says_so(self):
        books = [ledger("2026-11-13", -5000, "a"), ledger("2026-11-14", -5000, "b")]
        r = feed.check(books, [rec("OTHER", "2026-11-13", 1, 2)], ACCOUNT)
        (d,) = of(r, "duplicate")
        self.assertEqual((d["day"], d["to"], d["bank"]), ("2026-11-13", "2026-11-14", []))
        self.assertIn("not at all", d["why"])

    def test_the_same_amount_weeks_apart_is_not_a_duplicate(self):
        books = [ledger("2026-11-02", -5000, "a"), ledger("2026-11-20", -5000, "b")]
        bank = [rec("X", "2026-11-02", -5000, 2), rec("Y", "2026-11-20", 1, 3)]
        r = feed.check(books, bank, ACCOUNT)
        self.assertEqual((r["counts"]["duplicate"], r["counts"]["books_only"]), (0, 1))

    def test_three_copies_pair_once_and_the_third_stays_in_view(self):
        books = [ledger("2026-11-13", -5000, e) for e in ("a", "b", "c")]
        r = feed.check(books, [rec("X", "2026-11-13", -5000, 2)], ACCOUNT)
        self.assertEqual((r["counts"]["duplicate"], r["counts"]["books_only"]), (1, 1))


class Whole(unittest.TestCase):
    def mixed(self):
        books = [*BOOKS, ledger("2026-11-13", -120000, "chk"), ledger("2026-11-13", -120000, "chk-2"),
                 ledger("2026-11-16", -777, "lost")]  # fmt: skip
        bank = [*BANK, rec("CHECK", "2026-11-13", -120000, 7), rec("WIRE FEE", "2026-11-17", -1500, 8)]
        return books, bank

    def test_every_line_books_bank_leaves_unmatched_is_in_exactly_one_answer(self):
        books, bank = self.mixed()
        base = books_bank.check(books, bank, ACCOUNT)
        r = feed.check(books, bank, ACCOUNT)
        left_books = sorted(a["books"] for a in base["answers"] if a["kind"] == "books_only")
        left_bank = sorted(a["bank"] for a in base["answers"] if a["kind"] == "bank_only")
        cited_bank = sorted(b for a in r["answers"] if a["kind"] in ("gap", "bank_only") for b in a["bank"])
        cited_books = [b for a in r["answers"] if a["kind"] in ("duplicate", "books_only") for b in a["books"]]
        self.assertEqual(cited_bank, left_bank)
        for name in left_books:
            self.assertEqual(cited_books.count(name), 1, name)
        self.assertEqual(r["counts"], {"gap": 1, "duplicate": 1, "books_only": 1, "bank_only": 1})

    def test_the_same_files_give_the_same_bytes_twice(self):
        books, bank = self.mixed()
        runs = [json.dumps(feed.check(books, bank, ACCOUNT), sort_keys=True) for _ in range(2)]
        self.assertEqual(runs[0], runs[1])
        self.assertEqual(feed.summary(feed.check(books, bank, ACCOUNT)), feed.summary(feed.check(books, bank, ACCOUNT)))

    def test_no_bank_lines_is_said_plainly(self):
        r = feed.check(BOOKS, [], ACCOUNT)
        self.assertEqual(feed.summary(r), f"No bank lines to compare {ACCOUNT} against.")

    def test_a_clean_feed_says_so(self):
        r = feed.check([BOOKS[0]], [BANK[0]], ACCOUNT)
        self.assertIn("The feed has no gap and no duplicate.", feed.summary(r))

    def test_bad_flags_are_refused_before_any_file_is_read(self):
        for flags, said in ((["--gap", "0"], "one or more"), (["--days", "-1"], "zero or more")):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = proofs.main(["feed", "missing.csv", "bank.csv", "--account", ACCOUNT, *flags])
            self.assertEqual(code, 2, flags)
            self.assertIn(said, err.getvalue())


if __name__ == "__main__":
    unittest.main()
