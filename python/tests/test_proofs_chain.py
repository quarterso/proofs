# SPDX-License-Identifier: Apache-2.0
"""`quarter-proofs cash` over statement chains: the scenarios in tests/fixtures/chain (s6 to s9), read against their keys.

Written from the statement-chain spec and the answer keys only. The keys come from fixtures/chain/make.py and the
hand arithmetic in the fixtures README; nothing here generates a key from Proofs. The s1 to s5 keys are tested in
test_proofs_cash.py and are not repeated here.

Week 1: every chain fixture input reads in Quarter Ingest (QUARTER_INGEST_BIN) with 0 refusals.
Header pin: the Ingest header's statements entry carries opening_minor (BAI2 010, camt.053 OPBD) and closing_minor
(BAI2 015, CLBD), and the coverage the spec describes. It needs Ingest with opening_minor (Lane 1, not in the pinned
0.3.8). Those tests skip, with the reason, only when the header has no opening_minor key at all, so CI on the released
pin runs them.
Keys: `cash` on each scenario equals its answer-key.csv (amounts in integer minor units, never float).
"""

import csv
import os
import re
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from test_proofs_cash import ACCOUNT, COLUMNS, minor, read_rows, run_cash  # noqa: F401

from quarter import files

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "chain"
HAVE_INGEST = bool(os.environ.get("QUARTER_INGEST_BIN"))
SKIP_REASON = "set QUARTER_INGEST_BIN to the built quarter-ingest to run"
NO_OPENING = "this quarter-ingest has no opening_minor in the header (needs Ingest from statement-opening, not 0.3.8)"

# The README's arguments after the common ones: scenario directory -> (--from, --to).
PERIODS = {
    "s6-daily-bai2": ("2026-11", "2026-11"),
    "s7-gaps": ("2026-11", "2027-01"),
    "s7b-feb-continues": ("2026-11", "2027-01"),
    "s8-chain-break": ("2026-10", "2026-10"),
    "s9-month-edge": ("2026-11", "2026-12"),
}


def scenarios():
    return sorted(p for p in FIXTURES.iterdir() if p.is_dir())


def bank_files(d):
    return sorted(p for p in (d / "bank").iterdir() if p.is_file())


def scenario_args(d):
    """The README's arguments for one scenario, with absolute paths."""
    start, end = PERIODS[d.name]
    return [
        str(d / "books.csv"),
        "--account", ACCOUNT, "--map", str(d / "map.csv"), "--classify", str(d / "classify.toml"),
        "--opening", "5000.00",
        "--bank", *[str(p) for p in bank_files(d)],
        "--from", start, "--to", end,
    ]  # fmt: skip


def bai2_balances(text):
    """(as-of date, opening_minor, closing_minor) from a one-group BAI2 file: record 02's date, record 03's 010 and 015."""
    as_of = opening = closing = None
    for line in text.splitlines():
        fields = line.strip().rstrip("/").split(",")
        if fields[0] == "02":
            as_of = date(2000 + int(fields[4][:2]), int(fields[4][2:4]), int(fields[4][4:6]))
        elif fields[0] == "03":
            for code in ("010", "015"):
                value = int(fields[fields.index(code) + 1])
                if code == "010":
                    opening = value
                else:
                    closing = value
    return as_of, opening, closing


def camt_balances(text):
    """(from date, through date, opening_minor, closing_minor) from a one-statement camt.053: FrToDt, OPBD and CLBD."""
    window = re.search(r"<FrDtTm>(\d{4}-\d{2}-\d{2}).*?<ToDtTm>(\d{4}-\d{2}-\d{2})", text, re.DOTALL)
    found = {}
    for code in ("OPBD", "CLBD"):
        bal = re.search(
            rf"<Cd>{code}</Cd>.*?<Amt[^>]*>([0-9.]+)</Amt>\s*<CdtDbtInd>(CRDT|DBIT)</CdtDbtInd>", text, re.DOTALL
        )
        value = minor(bal.group(1))
        found[code] = -value if bal.group(2) == "DBIT" else value
    return date.fromisoformat(window.group(1)), date.fromisoformat(window.group(2)), found["OPBD"], found["CLBD"]


class ChainCase(unittest.TestCase):
    def tmpdir(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name).resolve()


@unittest.skipUnless(HAVE_INGEST, SKIP_REASON)
class Week1Reads(ChainCase):
    def inputs(self):
        found = []
        for d in scenarios():
            found.append(d / "books.csv")
            found += bank_files(d)
        return found

    def test_there_are_five_scenarios_and_inputs_to_read(self):
        self.assertEqual([d.name for d in scenarios()], sorted(PERIODS))
        self.assertGreater(len(self.inputs()), 100)

    def test_every_input_file_reads_with_no_refusal(self):
        for path in self.inputs():
            with self.subTest(file=str(path.relative_to(FIXTURES))):
                try:
                    _, items = files.run(path)
                except files.ReadRefused as refused:
                    self.fail(f"refused: {refused}")
                if path.name == "books.csv":  # a statement with no entries reads as 0 items
                    self.assertGreater(len(items), 0)


@unittest.skipUnless(HAVE_INGEST, SKIP_REASON)
class HeaderPin(ChainCase):
    def entry(self, path):
        head, _items = files.run(path)
        statements = head.get("statements")
        self.assertEqual(len(statements), 1, path.name)
        if "opening_minor" not in statements[0]:
            self.skipTest(NO_OPENING)
        return statements[0]

    def test_bai2_header_carries_opening_closing_and_one_day_coverage(self):
        paths = [p for d in scenarios() for p in bank_files(d) if p.suffix == ".bai"]
        self.assertGreater(len(paths), 100)
        self.entry(paths[0])  # skips the whole test when this Ingest has no opening_minor
        for path in paths:
            with self.subTest(file=f"{path.parent.parent.name}/{path.name}"):
                as_of, opening, closing = bai2_balances(path.read_text(encoding="utf-8"))
                got = self.entry(path)
                self.assertEqual(got["opening_minor"], opening)
                self.assertEqual(got["closing_minor"], closing)
                self.assertEqual(got["coverage"]["from"], as_of.isoformat())
                self.assertEqual(got["coverage"]["through"], as_of.isoformat())

    def test_camt053_header_carries_opening_closing_and_frtodt_coverage(self):
        paths = [p for d in scenarios() for p in bank_files(d) if p.name.endswith(".camt053.xml")]
        self.assertEqual(len(paths), 9)
        self.entry(paths[0])
        for path in paths:
            with self.subTest(file=path.name):
                first, through, opening, closing = camt_balances(path.read_text(encoding="utf-8"))
                got = self.entry(path)
                self.assertEqual(got["opening_minor"], opening)
                self.assertEqual(got["closing_minor"], closing)
                self.assertEqual(got["coverage"]["from"], first.isoformat())
                self.assertEqual(got["coverage"]["through"], through.isoformat())


@unittest.skipUnless(HAVE_INGEST, SKIP_REASON)
class Keys(ChainCase):
    def check_scenario(self, name):
        d = FIXTURES / name
        want = read_rows(d / "answer-key.csv")
        out = self.tmpdir() / "out"
        code, _stdout, stderr = run_cash([*scenario_args(d), "--out", str(out)])
        expected_code = 0 if all(r["state"] == "ties" for r in want) else 1
        self.assertEqual(code, expected_code, stderr)
        got = read_rows(out / "answers.csv")
        self.assertEqual(len(got), len(want), "same number of rows")
        for i, (g, w) in enumerate(zip(got, want)):
            with self.subTest(row=i, period=w["period"], measure=w["measure"]):
                self.assertEqual(g, w)

    def test_s6_daily_bai2(self):
        self.check_scenario("s6-daily-bai2")

    def test_s7_gaps(self):
        self.check_scenario("s7-gaps")

    def test_s7b_feb_continues(self):
        self.check_scenario("s7b-feb-continues")

    def test_s8_chain_break(self):
        self.check_scenario("s8-chain-break")

    def test_s9_month_edge(self):
        self.check_scenario("s9-month-edge")


class Keyfiles(unittest.TestCase):
    def test_every_answer_key_row_has_exactly_seven_csv_fields(self):
        keys = sorted(FIXTURES.glob("*/answer-key*.csv"))
        self.assertEqual(len(keys), 5)
        for key in keys:
            with open(key, newline="", encoding="utf-8") as fh:
                for n, fields in enumerate(csv.reader(fh), start=1):
                    with self.subTest(key=f"{key.parent.name}/{key.name}", row=n):
                        self.assertEqual(len(fields), 7, fields)


if __name__ == "__main__":
    unittest.main()
