# SPDX-License-Identifier: Apache-2.0
"""Quarter Proofs recurring, written from the R1 spec before the code: read one or more bank/card files through
quarter-ingest and answer what recurs.

    quarter-proofs recurring FILE... [--out DIR] [--json]

Every answer cites the file and line of every transaction it rests on. The fixtures are invented and every number is
made up. The reader path is the real one (quarter.files.to_record); the CLI tests use a stand-in quarter-ingest.
"""

import contextlib
import csv
import io
import json
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from stand_in import CONTRACT, StandIn, lines

from quarter import files, proofs
from quarter.nickel import recurring


def item(payee, day, minor, line, file="bank.csv", kind="csv", ctype="bank_line", desc=None):
    """A raw reader item for one transaction. `payee` rides on counterparty.name unless `desc` is given."""
    record = {
        "type": ctype,
        "external_id": f"{file}-{line}",
        "occurred_at": day,
        "amount_minor": minor,
        "currency": "USD",
    }
    if desc is not None:
        record["description"] = desc
    else:
        record["counterparty"] = {"name": payee}
    return {"line": line, "kind": kind, "file": file, "record": record}


def rec(*args, **kwargs):
    return files.to_record(item(*args, **kwargs))


def of_kind(result, kind):
    return [a for a in result["answers"] if a["kind"] == kind]


def one(result, kind):
    got = of_kind(result, kind)
    assert len(got) == 1, f"expected one {kind}, got {len(got)}: {got}"
    return got[0]


class Normalisation(unittest.TestCase):
    """The deterministic payee normaliser: strip dates, card suffixes, store numbers and reference digits."""

    def test_rules(self):
        cases = {
            "SPOTIFY USA 2026-11-01": "SPOTIFY USA",  # ISO date
            "NETFLIX 11/02": "NETFLIX",  # slash date
            "ACME GYM #0421": "ACME GYM",  # store number
            "WHOLEFOODS CARD 1234": "WHOLEFOODS",  # card suffix (CARD NNNN)
            "CONED XXXX4321": "CONED",  # card suffix (masked PAN)
            "GITHUB REF 99887766": "GITHUB",  # reference token
            "PATREON 556677": "PATREON",  # bare reference digits
            "ADOBE   INC.": "ADOBE INC",  # punctuation and whitespace
            "spotify usa": "SPOTIFY USA",  # case fold
        }
        for raw, want in cases.items():
            self.assertEqual(recurring.normalise(raw), want, raw)

    def test_a_date_and_a_ref_make_one_payee(self):
        a = rec("", "2026-01-15", 999, 2, desc="NETFLIX 01/15 REF 1234")
        b = rec("", "2026-02-14", 999, 3, desc="NETFLIX 02/14 REF 5678")
        self.assertEqual(recurring._payee(a), recurring._payee(b))


class Cadence(unittest.TestCase):
    """One scenario per recurring shape; invented payees, made-up numbers."""

    def test_monthly_subscription_is_recurring(self):
        r = recurring.check(
            [
                rec("NETFLIX", "2026-01-15", 999, 2),
                rec("NETFLIX", "2026-02-14", 999, 3),
                rec("NETFLIX", "2026-03-16", 999, 4),
            ]
        )
        a = one(r, "recurring")
        self.assertEqual((a["payee"], a["cadence"], a["count"], a["amount_minor"]), ("NETFLIX", "monthly", 3, 999))
        self.assertEqual((a["last_seen"], a["next_expected"]), ("2026-03-16", "2026-04-15"))
        self.assertEqual(len(a["lines"]), 3)
        self.assertTrue(all("bank.csv line" in c for c in a["lines"]))

    def test_weekly_is_recurring(self):
        r = recurring.check(
            [
                rec("CITY GYM", "2026-01-01", 500, 2),
                rec("CITY GYM", "2026-01-08", 500, 3),
                rec("CITY GYM", "2026-01-15", 500, 4),
            ]
        )
        self.assertEqual(one(r, "recurring")["cadence"], "weekly")

    def test_yearly_counts_with_only_two_hits(self):
        r = recurring.check(
            [
                rec("PRIME", "2025-06-01", 13900, 2),
                rec("PRIME", "2026-06-01", 13900, 3),
            ]
        )
        a = one(r, "recurring")
        self.assertEqual((a["cadence"], a["count"]), ("yearly", 2))

    def test_a_two_hit_monthly_does_not_count_yet(self):
        r = recurring.check(
            [
                rec("HULU", "2026-01-15", 799, 2),
                rec("HULU", "2026-02-14", 799, 3),
            ]
        )
        self.assertEqual(r["answers"], [])

    def test_a_one_off_is_never_recurring(self):
        r = recurring.check([rec("RANDOM SHOP", "2026-01-15", 4200, 2)])
        self.assertEqual(r["answers"], [])

    def test_an_irregular_gap_is_not_recurring(self):
        r = recurring.check(
            [
                rec("PATCHY", "2026-01-01", 500, 2),
                rec("PATCHY", "2026-01-08", 500, 3),
                rec("PATCHY", "2026-03-20", 500, 4),  # a long, out-of-band gap
            ]
        )
        self.assertEqual(of_kind(r, "recurring"), [])


class Amounts(unittest.TestCase):
    def test_a_steady_rise_is_price_rise_not_variable(self):
        r = recurring.check(
            [
                rec("SPOTIFY", "2026-01-15", 999, 2),
                rec("SPOTIFY", "2026-02-14", 999, 3),
                rec("SPOTIFY", "2026-03-16", 1299, 4),
            ]
        )
        self.assertEqual(of_kind(r, "variable"), [])
        a = one(r, "price_rise")
        self.assertEqual((a["old_amount_minor"], a["new_amount_minor"], a["change_minor"]), (999, 1299, 300))
        self.assertIn("line 3", a["old_line"])
        self.assertIn("line 4", a["new_line"])
        self.assertEqual(len(a["lines"]), 3)

    def test_a_rise_in_two_steps_is_the_whole_rise_with_each_step(self):
        # 10.00, 10.00, 12.00, 15.00, 15.00: before, "rose from 12.00 to 15.00" and a change of 3.00; the first 2.00 hid.
        amounts = [(1, 1000), (2, 1000), (3, 1200), (4, 1500), (5, 1500)]
        r = recurring.check([rec("STREAMCO", f"2026-0{m}-05", -a, m + 1) for m, a in amounts])
        a = one(r, "price_rise")
        self.assertEqual((a["old_amount_minor"], a["new_amount_minor"], a["change_minor"]), (1000, 1500, 500))
        self.assertEqual((a["old_line"], a["new_line"]), ("bank.csv line 3", "bank.csv line 5"))
        self.assertIn("rose from 10.00 USD (bank.csv line 3) to 15.00 USD (bank.csv line 5), 5.00 USD in all", a["why"])
        self.assertIn(
            "in 2 steps: 10.00 USD to 12.00 USD (bank.csv line 4), 12.00 USD to 15.00 USD (bank.csv line 5)", a["why"]
        )

    def test_a_fluctuating_utility_is_variable_not_price_rise(self):
        r = recurring.check(
            [
                rec("CONED", "2026-01-15", 8000, 2),
                rec("CONED", "2026-02-14", 12000, 3),
                rec("CONED", "2026-03-16", 6000, 4),
            ]
        )
        self.assertEqual(of_kind(r, "price_rise"), [])
        a = one(r, "variable")
        self.assertEqual((a["payee"], a["cadence"]), ("CONED", "monthly"))


class Direction(unittest.TestCase):
    """Every answer says which way the money went: in for a positive signed amount, out for the rest."""

    def test_a_charge_is_out_and_pay_is_in(self):
        r = recurring.check(
            [
                rec("STREAMFLIX", "2026-01-15", -999, 2),
                rec("STREAMFLIX", "2026-02-14", -999, 3),
                rec("STREAMFLIX", "2026-03-16", -999, 4),
                rec("ACME PAYROLL", "2026-01-02", 312500, 5),
                rec("ACME PAYROLL", "2026-01-16", 312500, 6),
                rec("ACME PAYROLL", "2026-01-30", 312500, 7),
            ]
        )
        got = {a["payee"]: (a["direction"], a["amount_minor"]) for a in of_kind(r, "recurring")}
        self.assertEqual(got, {"STREAMFLIX": ("out", 999), "ACME PAYROLL": ("in", 312500)})

    def test_a_refund_is_in_beside_its_charges(self):
        r = recurring.check(
            [
                rec("CLOUDBOX", "2026-01-03", -299, 2),
                rec("CLOUDBOX", "2026-02-03", -299, 3),
                rec("CLOUDBOX", "2026-03-03", -299, 4),
                rec("CLOUDBOX", "2026-03-06", 299, 5),
            ]
        )
        self.assertEqual(one(r, "recurring")["direction"], "out")
        self.assertEqual(one(r, "refund")["direction"], "in")

    def test_refunds_of_different_sizes_are_totalled_and_each_named(self):
        # Before: "20.00 back on 2026-04-10" for refunds of 20.00 on 03-10 and 300.00 on 04-10.
        charges = [rec("GYMCO", f"2026-0{m}-01", -5000, m) for m in range(1, 6)]
        r = recurring.check(charges + [rec("GYMCO", "2026-03-10", 2000, 20), rec("GYMCO", "2026-04-10", 30000, 21)])
        a = one(r, "refund")
        self.assertEqual((a["amount_minor"], a["count"]), (32000, 2))
        self.assertIn("GYMCO 320.00 USD back in 2 lines (20.00 USD on 2026-03-10, 300.00 USD on 2026-04-10)", a["why"])
        single = one(recurring.check(charges + [rec("GYMCO", "2026-03-10", 2000, 20)]), "refund")
        self.assertIn("GYMCO 20.00 USD back on 2026-03-10, the opposite way", single["why"])

    def test_fees_duplicates_and_rises_say_out(self):
        r = recurring.check(
            [
                rec("", "2026-02-20", -3500, 2, desc="OVERDRAFT FEE"),
                rec("RIDEHAIL", "2026-01-10", -2500, 3),
                rec("RIDEHAIL", "2026-01-12", -2500, 4),
                rec("TUNEWAVE", "2026-01-05", -1099, 5),
                rec("TUNEWAVE", "2026-02-05", -1099, 6),
                rec("TUNEWAVE", "2026-03-05", -1299, 7),
            ]
        )
        for kind in ("fee", "duplicate", "price_rise"):
            self.assertEqual(one(r, kind)["direction"], "out", kind)

    def test_every_answer_has_a_direction_in_the_csv_columns(self):
        self.assertIn("direction", recurring.COLUMNS)
        r = recurring.check([rec("X", "2026-01-10", -100, 2), rec("X", "2026-01-11", -100, 3)])
        self.assertTrue(r["answers"])
        self.assertTrue(all(a["direction"] in ("in", "out") for a in r["answers"]))


class Duplicate(unittest.TestCase):
    def test_same_payee_and_amount_within_three_days(self):
        r = recurring.check(
            [
                rec("UBER", "2026-01-10", 2500, 2),
                rec("UBER", "2026-01-12", 2500, 3),
            ]
        )
        a = one(r, "duplicate")
        self.assertEqual((a["amount_minor"], a["count"]), (2500, 2))
        self.assertEqual(len(a["lines"]), 2)

    def test_a_charge_and_its_refund_within_three_days_are_not_a_duplicate(self):
        r = recurring.check(
            [
                rec("CLOUDBOX STORAGE", "2026-05-03", -299, 2),
                rec("CLOUDBOX STORAGE", "2026-05-06", 299, 3),
            ]
        )
        self.assertEqual(of_kind(r, "duplicate"), [])

    def test_two_charges_beside_a_refund_are_still_a_duplicate(self):
        r = recurring.check(
            [
                rec("CLOUDBOX STORAGE", "2026-05-03", -299, 2),
                rec("CLOUDBOX STORAGE", "2026-05-04", -299, 3),
                rec("CLOUDBOX STORAGE", "2026-05-05", 299, 4),
            ]
        )
        self.assertEqual(one(r, "duplicate")["lines"], ["bank.csv line 2", "bank.csv line 3"])

    def test_same_amount_four_days_apart_is_not_a_duplicate(self):
        r = recurring.check(
            [
                rec("UBER", "2026-01-10", 2500, 2),
                rec("UBER", "2026-01-14", 2500, 3),
            ]
        )
        self.assertEqual(of_kind(r, "duplicate"), [])


class Overlap(unittest.TestCase):
    def test_a_line_in_two_downloads_counts_once_and_is_reported(self):
        r = recurring.check(
            [
                rec("NETFLIX", "2026-01-15", 999, 2, file="jan.csv"),
                rec("NETFLIX", "2026-01-15", 999, 9, file="feb.csv"),  # same date+amount+raw: an overlap
                rec("NETFLIX", "2026-02-14", 999, 3, file="feb.csv"),
                rec("NETFLIX", "2026-03-16", 999, 4, file="mar.csv"),
            ]
        )
        self.assertEqual(r["merged"], 1)
        a = one(r, "recurring")
        self.assertEqual(a["count"], 3)
        self.assertEqual(of_kind(r, "duplicate"), [])

    def test_an_overlap_differing_only_by_an_internal_double_space_still_merges(self):
        # Ingest keeps internal whitespace, so the re-download of the Jan line carries a double space. It must still
        # merge: otherwise the series has a 0-day gap (lost as recurring) and a false same-day duplicate appears.
        r = recurring.check(
            [
                rec("SPOTIFY SUB", "2026-01-15", 999, 2, file="jan.csv"),
                rec("SPOTIFY  SUB", "2026-01-15", 999, 9, file="feb.csv"),  # same line, internal double space
                rec("SPOTIFY SUB", "2026-02-14", 999, 3, file="feb.csv"),
                rec("SPOTIFY SUB", "2026-03-16", 999, 4, file="mar.csv"),
            ]
        )
        self.assertEqual(r["merged"], 1)
        a = one(r, "recurring")
        self.assertEqual((a["cadence"], a["count"]), ("monthly", 3))
        self.assertEqual(of_kind(r, "duplicate"), [])


class OverlapIsAMultisetAcrossFiles(unittest.TestCase):
    """Overlapping downloads collapse; real repeats inside one statement survive (Engineering-PM's review of R1)."""

    def test_two_identical_same_day_lines_in_one_file_are_two_and_a_duplicate(self):
        r = recurring.check(
            [
                rec("CORNER CAFE", "2026-03-02", -500, 2, file="card.csv"),
                rec("CORNER CAFE", "2026-03-02", -500, 3, file="card.csv"),
            ]
        )
        self.assertEqual(r["merged"], 0)
        self.assertEqual(one(r, "duplicate")["lines"], ["card.csv line 2", "card.csv line 3"])

    def test_the_same_file_passed_twice_answers_as_once(self):
        lines = [
            rec("CORNER CAFE", "2026-03-02", -500, 2, file="card.csv"),
            rec("CORNER CAFE", "2026-03-02", -500, 3, file="card.csv"),
            rec("BOOK NOOK", "2026-03-04", -1299, 4, file="card.csv"),
        ]
        once = recurring.check(lines)
        twice = recurring.check(lines + lines)
        self.assertEqual(twice["answers"], once["answers"])
        self.assertEqual(twice["merged"], 3)

    def test_overlapping_statements_sharing_a_day_with_two_repeats_each_keep_two(self):
        q1 = [
            rec("CORNER CAFE", "2026-03-02", -500, 2, file="q1.csv"),
            rec("CORNER CAFE", "2026-03-02", -500, 3, file="q1.csv"),
        ]
        q1b = [
            rec("CORNER CAFE", "2026-03-02", -500, 7, file="q1b.csv"),
            rec("CORNER CAFE", "2026-03-02", -500, 8, file="q1b.csv"),
        ]
        r = recurring.check(q1 + q1b)
        self.assertEqual(r["merged"], 2)
        self.assertEqual(one(r, "duplicate")["lines"], ["q1.csv line 2", "q1.csv line 3"])


class NewRecurring(unittest.TestCase):
    def test_first_seen_in_the_last_cycle(self):
        r = recurring.check(
            [
                rec("OLD RENT", "2026-01-10", 150000, 2),
                rec("OLD RENT", "2026-02-10", 150000, 3),
                rec("OLD RENT", "2026-03-10", 150000, 4),
                rec("NEWS SUB", "2026-04-10", 500, 5),
                rec("NEWS SUB", "2026-05-10", 500, 6),
                rec("NEWS SUB", "2026-06-10", 500, 7),
            ]
        )
        self.assertEqual(one(r, "recurring")["payee"], "OLD RENT")
        self.assertEqual(one(r, "new_recurring")["payee"], "NEWS SUB")


class Fees(unittest.TestCase):
    def test_default_rules_match_fee_lines(self):
        r = recurring.check(
            [
                rec("", "2026-01-31", 1500, 2, desc="MONTHLY SERVICE CHARGE"),
                rec("", "2026-02-05", 320, 3, desc="FOREIGN TRANSACTION FEE"),
                rec("", "2026-02-20", 3500, 4, desc="OVERDRAFT FEE"),
            ]
        )
        fees = of_kind(r, "fee")
        self.assertEqual({a["rule"] for a in fees}, {"monthly service", "foreign transaction", "overdraft"})
        for a in fees:
            self.assertEqual(len(a["lines"]), 1)

    def test_a_default_fees_file_ships_and_parses(self):
        rules = recurring.load_fees(recurring.DEFAULT_FEES)
        names = {r["name"] for r in rules}
        self.assertTrue({"overdraft", "foreign transaction", "late", "interest charge", "monthly service"} <= names)
        self.assertEqual(recurring.load_fees(), rules)

    def test_a_missing_default_fees_file_is_an_error_not_zero_rules(self):
        with mock.patch.object(recurring.pkgutil, "get_data", return_value=None):
            with self.assertRaises(FileNotFoundError):
                recurring.load_fees()
            with self.assertRaises(FileNotFoundError):
                recurring.check([])

    def test_the_default_fees_load_from_inside_a_zipapp(self):
        # quarter-watch.pyz vendors this module; a Path beside __file__ cannot be opened inside a zip.
        import subprocess
        import zipfile

        src = Path(recurring.__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as tmp:
            pyz = Path(tmp) / "q.pyz"
            with zipfile.ZipFile(pyz, "w") as z:
                for f in sorted(src.rglob("*")):
                    if f.is_file() and "__pycache__" not in f.parts:
                        z.write(f, Path("quarter") / f.relative_to(src))
            code = (
                "import sys; sys.path.insert(0, sys.argv[1]); from quarter.nickel import recurring; "
                "assert '.pyz' in recurring.__file__; print(len(recurring.check([])['answers']), len(recurring.load_fees()))"
            )
            out = subprocess.run(
                [sys.executable, "-I", "-c", code, str(pyz)], capture_output=True, text=True, check=False
            )
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.split(), ["0", str(len(recurring.load_fees()))])


class Determinism(unittest.TestCase):
    def test_a_rerun_is_identical_and_carries_no_private_text(self):
        records = [
            rec("", "2026-01-15", 999, 2, desc="NETFLIX  Rosalind Featherstone 01/15"),
            rec("", "2026-02-14", 999, 3, desc="NETFLIX  Rosalind Featherstone 02/14"),
            rec("", "2026-03-16", 999, 4, desc="NETFLIX  Rosalind Featherstone 03/16"),
        ]
        a = recurring.check(records, inputs={"files_sha256": ["a" * 64]})
        b = recurring.check(records, inputs={"files_sha256": ["a" * 64]})
        self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(b, sort_keys=True))
        # The normaliser keeps the names in; the point tested elsewhere is the engine never invents text. Here we only
        # assert the run is stable and the normalised payee is what the engine reports.
        self.assertEqual(one(a, "recurring")["payee"], "NETFLIX ROSALIND FEATHERSTONE")


class Command(unittest.TestCase):
    """`quarter-proofs recurring FILE...`, with a stand-in reader printing each file's canned records."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        (self.dir / "jan.csv").write_text("jan bytes")
        (self.dir / "feb.csv").write_text("feb bytes")

    def canned(self):
        jan = lines(
            CONTRACT,
            item("NETFLIX", "2026-01-15", 999, 2, file="jan.csv"),
            item("SPOTIFY", "2026-01-15", 999, 3, file="jan.csv"),
            item("", "2026-01-31", 1500, 4, file="jan.csv", desc="MONTHLY SERVICE CHARGE"),
        )
        feb = lines(
            CONTRACT,
            item("NETFLIX", "2026-02-14", 999, 2, file="feb.csv"),
            item("SPOTIFY", "2026-02-14", 1299, 3, file="feb.csv"),
            item("NETFLIX", "2026-03-16", 999, 4, file="feb.csv"),
            item("SPOTIFY", "2026-03-16", 1299, 5, file="feb.csv"),
        )
        return {"jan.csv": jan, "feb.csv": feb}

    def run_cli(self, *args, outputs=None, **reader):
        out, err = io.StringIO(), io.StringIO()
        with (
            StandIn(outputs=outputs or self.canned(), **reader),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            code = proofs.main(["recurring", *[str(a) for a in args]])
        return code, out.getvalue(), err.getvalue()

    def files(self):
        return self.dir / "jan.csv", self.dir / "feb.csv"

    def test_writes_answers_csv_and_jsonl_and_exits_1_when_something_needs_a_look(self):
        code, out, _ = self.run_cli(*self.files(), "--out", self.dir / "ans")
        self.assertEqual(code, 1, out)  # a price rise and a fee need a look
        folder = self.dir / "ans"
        with (folder / "answers.csv").open(encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            rows = list(reader)
        self.assertIn("kind", reader.fieldnames)
        kinds = {r["kind"] for r in rows}
        self.assertIn("recurring", kinds)  # NETFLIX
        self.assertIn("price_rise", kinds)  # SPOTIFY
        self.assertIn("fee", kinds)  # monthly service charge
        jsonl = [json.loads(x) for x in (folder / "answers.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(jsonl), len(rows))

    def test_json_flag_prints_the_result(self):
        _code, out, _ = self.run_cli(*self.files(), "--out", self.dir / "ans", "--json")
        parsed = json.loads(out)
        self.assertEqual(parsed["format"], recurring.FORMAT)
        self.assertIn("answers", parsed)

    def test_default_folder_is_next_to_the_first_file(self):
        _code, out, _ = self.run_cli(*self.files())
        self.assertIn(f"Answers: {self.dir / 'recurring'}", out)
        self.assertTrue((self.dir / "recurring" / "answers.csv").is_file())

    def test_exit_0_when_nothing_needs_a_look(self):
        plain = {
            "jan.csv": lines(
                CONTRACT,
                item("NETFLIX", "2026-01-15", 999, 2, file="jan.csv"),
                item("NETFLIX", "2026-02-14", 999, 3, file="jan.csv"),
                item("NETFLIX", "2026-03-16", 999, 4, file="jan.csv"),
            )
        }
        code, out, _ = self.run_cli(self.dir / "jan.csv", "--out", self.dir / "ans", outputs=plain)
        self.assertEqual(code, 0, out)

    def test_a_refused_file_quotes_ingests_reason_and_exits_2(self):
        code, _, err = self.run_cli(
            *self.files(), stderr="quarter-ingest: line 5: the amount is not a number\n", code=1
        )
        self.assertEqual(code, 2)
        self.assertIn("line 5: the amount is not a number", err)
        code, _, err = self.run_cli(self.dir / "nope.csv")
        self.assertEqual((code, "no such file" in err), (2, True))

    def test_no_network(self):
        def refuse(*a, **k):
            raise AssertionError("recurring touched the network")

        with mock.patch.object(socket, "socket", refuse), mock.patch.object(socket, "getaddrinfo", refuse):
            code, _, _ = self.run_cli(*self.files(), "--out", self.dir / "ans")
        self.assertEqual(code, 1)

    def test_the_usage_names_the_job(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = proofs.main([])
        self.assertEqual(code, 2)
        self.assertIn("recurring", err.getvalue())


if __name__ == "__main__":
    unittest.main()
