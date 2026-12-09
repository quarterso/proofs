#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Write gl-two-one-sided.xlsx: a Xero General Ledger Detail with TWO one-sided payments. Standard library only.

Run it to regenerate (the file is byte for byte reproducible):

    python3 -I make-two-one-sided.py /path/to/make-xero-ledger-fixtures.py

It reuses the Ledger class of Quarter Ingest's synthetic Xero generator (invented values only; pass the path of that
file, which sits in the Ingest repository at fixtures/xero). The bank account holds two Receivable Payments whose
receivable side is not in the file (rows 8 and 9, different days and amounts so nothing can pair them), and a rent
payment that pairs with its own other side. Nothing here comes from a real Xero company.
"""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
source = Path(sys.argv[1]).read_text(encoding="utf-8").split("\nfor make in")[0]
namespace = {"__file__": str(HERE / "make-two-one-sided.py"), "__name__": "ledger_generator"}
code = compile(source, "make-xero-ledger-fixtures.py", "exec")
# A hand-run build script for invented fixtures: it runs Ingest's own generator source to reuse its Ledger class.
exec(code, namespace)  # noqa: S102

g, BANK, AR, RENT = namespace["Ledger"](), namespace["BANK"], namespace["AR"], namespace["RENT"]
RP, SM, d = namespace["RP"], namespace["SM"], namespace["d"]
g.account(
    BANK,
    5000,
    [
        (d(6), RP, "Payment: Alder Pottery", "INV-9101", 250, AR),
        (d(7), RP, "Payment: Birch Gallery", "INV-9102", 175, AR),
        (d(8), SM, "Rent November", "RENT-11", -1200, RENT),
    ],
)
g.account(RENT, 0, [(d(8), SM, "Rent November", "RENT-11", 1200, BANK)])
g.finish("gl-two-one-sided.xlsx")
