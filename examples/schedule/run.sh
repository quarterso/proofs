#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Does a schedule tie to the ledger? A made-up schedule at 2026-11-30: two prepaids that tie, an accrual schedule that
# lists 900.00 the ledger never booked, a prepaid the ledger has no account for, and a customer deposit booked
# backwards, so its 1,500.00 sits at a debit balance where the schedule says credit.
# Needs QUARTER_INGEST_BIN (quarter-ingest 0.3.5 or newer). Run from the repository root.
set -eu
if [ -z "${QUARTER_INGEST_BIN:-}" ]; then
  echo "set QUARTER_INGEST_BIN to a quarter-ingest binary (https://github.com/quarterso/ingest/releases)" >&2
  exit 2
fi
root=$(cd "$(dirname "$0")/../.." && pwd)
out=$(mktemp -d)/answers
code=0
python3 "$root/python/bin/quarter-proofs" schedule "$root/examples/schedule/exports/books.csv" \
  --schedule "$root/examples/schedule/exports/schedule.csv" --as-of 2026-11-30 --out "$out" > "$out.txt" || code=$?
test "$code" -eq 1
head -1 "$out.txt" | grep -q '^Schedule against the ledger at 2026-11-30: 2 account(s) tie, 1 differ, 1 on the wrong side, 1 not in the ledger\.$'
grep -q '^differs,Accrued Expenses,USD,2026-11-30,credit,495000,credit,-405000,-90000,3,2,0,0,schedule.csv:4 schedule.csv:5 schedule.csv:6,' "$out/answers.csv"
grep -q '^not_in_ledger,Prepaid Rent,USD,2026-11-30,debit,200000,,,,1,0,0,0,schedule.csv:7,' "$out/answers.csv"
grep -q '^tied,Prepaid Insurance,USD,2026-11-30,debit,100000,debit,100000,0,1,2,0,0,schedule.csv:2,' "$out/answers.csv"
grep -q '^tied,Prepaid Software,USD,2026-11-30,debit,320000,debit,320000,0,1,2,0,0,schedule.csv:3,' "$out/answers.csv"
grep -q '^wrong_side,Customer Deposits,USD,2026-11-30,credit,150000,debit,150000,-300000,1,1,0,0,schedule.csv:8,' "$out/answers.csv"
echo "schedule: ok (2 tie, 1 differs by 900.00, 1 on the wrong side, 1 not in the ledger; answers in $out)"
