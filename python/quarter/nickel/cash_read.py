# SPDX-License-Identifier: Apache-2.0
"""The bank files of `proofs cash`, read with the header line of the Ingest read.

quarter/files.py is vendored and pinned (vendor.lock), so it is not edited: this module builds on its public `run` and
`to_record`. The header line of a read of an OFX statement carries `statements: [{closing_minor, coverage}]`; a bank CSV
has no such entry. A file is a `statement` file when its header has statements or any of its records is not from a CSV,
and a `csv` file otherwise. Standard library only, Python 3.9 or later.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from quarter import files


@dataclass(frozen=True)
class BankFile:
    name: str  # the path as given on the command line
    kind: str  # "csv" or "statement"
    records: list = field(default_factory=list)  # bank-side Records only
    statements: list = field(default_factory=list)  # header entries: {closing_minor, coverage, ...}
    tool_version: str = ""  # the Ingest tool_version in the header line of the read


def read(path) -> tuple[BankFile, dict]:
    """One bank file as a BankFile, and Ingest's header line. Raises what files.run raises."""
    head, items = files.run(path)
    for i in items:
        rec = i.get("record") or {}
        when = str(rec.get("occurred_at") or rec.get("day") or "")[:10]
        try:
            date.fromisoformat(when)
        except ValueError:
            # A bank line with no readable date cannot be put in a month: refused, never left out (its money would be
            # uncounted while a month or year still ties).
            from quarter.nickel.cash import CashError

            raise CashError(f"{i.get('file') or path} line {i.get('line')}: bank line has no readable date") from None
    got = [files.to_record(i) for i in items]
    statements = [s for s in head.get("statements") or [] if isinstance(s, dict)]
    is_statement = bool(statements) or any(r.kind != "csv" for r in got)
    bank = [r for r in got if r.side == "bank"]
    version = str(head.get("tool_version") or "")
    return BankFile(str(path), "statement" if is_statement else "csv", bank, statements, version), head
