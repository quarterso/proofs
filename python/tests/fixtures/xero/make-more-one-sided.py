#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Write gl-identical-one-sided.xlsx, gl-one-sided-lower-case.xlsx and gl-identical-invoices.xlsx: Xero General Ledger Details. Standard library only.

Run it from this folder to regenerate (the files are byte for byte reproducible):

    python3 -I make-more-one-sided.py /path/to/make-xero-ledger-fixtures.py

It reuses the Ledger class of Quarter Ingest's synthetic Xero generator (invented values only; pass the path of that
file, which sits in the Ingest repository at fixtures/xero).

- gl-identical-one-sided.xlsx: two identical same-day Receivable Payments in the bank account whose Related account
  (Accounts Receivable) has no section, so both are one-sided (rows 8 and 9).
- gl-one-sided-lower-case.xlsx: one Receivable Payment whose Related account cell is written in lower case
  ("120 - accounts receivable"); Accounts Receivable has no section.
- gl-identical-invoices.xlsx: two separate same-day invoices alike in every way (References INV-9301 and INV-9302).
Nothing here comes from a real Xero company.
"""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
source = Path(sys.argv[1]).read_text(encoding="utf-8").split("\nfor make in")[0]
namespace = {"__file__": str(HERE / "make-more-one-sided.py"), "__name__": "ledger_generator"}
code = compile(source, "make-xero-ledger-fixtures.py", "exec")
# A hand-run build script for invented fixtures: it runs Ingest's own generator source to reuse its Ledger class.
exec(code, namespace)  # noqa: S102

Ledger, BANK, AR, RENT = namespace["Ledger"], namespace["BANK"], namespace["AR"], namespace["RENT"]
RP, SM, d = namespace["RP"], namespace["SM"], namespace["d"]

g = Ledger()
g.account(
    BANK,
    2000,
    [
        (d(11), RP, "Payment: Alder Pottery", "INV-9201", 125, AR),
        (d(11), RP, "Payment: Alder Pottery", "INV-9201", 125, AR),
    ],
)
g.finish("gl-identical-one-sided.xlsx")

g = Ledger()
g.account(
    BANK,
    5000,
    [
        (d(6), RP, "Payment: Alder Pottery", "INV-9101", 250, AR.lower()),
        (d(8), SM, "Rent November", "RENT-11", -1200, RENT),
    ],
)
g.account(RENT, 0, [(d(8), SM, "Rent November", "RENT-11", 1200, BANK)])
g.finish("gl-one-sided-lower-case.xlsx")

# Two separate invoices that are alike in every way (same day, same customer, same amount, different References): a
# recurring charge billed twice in a day. Both are whole entries, so nothing is one-sided here.
SALES, RI = namespace["SALES"], namespace["RI"]
g = Ledger()
g.account(
    AR,
    0,
    [
        (d(12), RI, "Invoice: Birch Gallery", "INV-9301", 300, SALES),
        (d(12), RI, "Invoice: Birch Gallery", "INV-9302", 300, SALES),
    ],
)
g.account(
    SALES,
    0,
    [
        (d(12), RI, "Invoice: Birch Gallery", "INV-9301", -300, AR),
        (d(12), RI, "Invoice: Birch Gallery", "INV-9302", -300, AR),
    ],
)
g.finish("gl-identical-invoices.xlsx")
