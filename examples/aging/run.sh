#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Does the aging tie to the A/R account? A made-up aging at 2026-11-30 and a ledger whose A/R balance that day is the
# same 2,400.00, yet nothing ties: Cobaltmere's part payment is booked and the aging still shows the full 800.00,
# Northwind is only in the aging, Pinecrest only in the ledger, and a 300.00 journal entry names no customer, so the
# three customers whose amounts match (Harbor Row's 150.00 credit among them) are not proved. A December invoice is
# left out and counted.
# Needs QUARTER_INGEST_BIN (quarter-ingest 0.3.7 or newer). Run from the repository root.
set -eu
if [ -z "${QUARTER_INGEST_BIN:-}" ]; then
  echo "set QUARTER_INGEST_BIN to a quarter-ingest binary (https://github.com/quarterso/ingest/releases)" >&2
  exit 2
fi
root=$(cd "$(dirname "$0")/../.." && pwd)
out=$(mktemp -d)/answers
code=0
python3 "$root/python/bin/quarter-proofs" aging "$root/examples/aging/exports/books.csv" \
  --aging "$root/examples/aging/exports/aging.csv" --account "Accounts Receivable (A/R)" --out "$out" > "$out.txt" || code=$?
test "$code" -eq 1
head -1 "$out.txt" | grep -q '^Aging against Accounts Receivable (A/R) at 2026-11-30: USD total equal only by offsetting differences\. Customers: 0 tie, 3 equal but not proved, 1 differ, 1 only in the aging, 1 only in the ledger\.$'
grep -q '^total_offset,,USD,2026-11-30,240000,240000,debit,0,60000,60000,aging.csv:6 aging.csv:7 aging.csv:8 aging.csv:9 aging.csv:11,8,1,50000,,' "$out/answers.csv"
grep -q '^differs,Cobaltmere Media,USD,2026-11-30,80000,50000,debit,-30000,,,aging.csv:7,2,0,0,books.csv line 10 books.csv line 13,' "$out/answers.csv"
grep -q '^aging_only,Northwind Studio,USD,2026-11-30,30000,,,-30000,,,aging.csv:9,0,0,0,,' "$out/answers.csv"
grep -q '^ledger_only,Pinecrest Supply,USD,2026-11-30,,30000,debit,30000,,,,1,0,0,books.csv line 12,' "$out/answers.csv"
grep -q '^unassigned,,USD,2026-11-30,,30000,debit,30000,,,,1,0,0,books.csv line 14,' "$out/answers.csv"
grep -q '^unproved,Harbor Row Cafe,USD,2026-11-30,-15000,-15000,credit,0,,,aging.csv:8,2,0,0,books.csv line 7 books.csv line 8,' "$out/answers.csv"
grep -q '^unproved,Orchard Lane:East Shop,USD,2026-11-30,25000,25000,debit,0,,,aging.csv:11,1,0,0,books.csv line 11,' "$out/answers.csv"
grep -q '^Does not tie: USD total equal only by offsetting differences: .* the ledger is over the aging by 600\.00 USD and under it by 600\.00 USD across the 7 answer(s) below' "$out.txt"
test "$(grep -cE '^(total_)?tied,' "$out/answers.csv" || true)" -eq 0
echo "aging: ok (does not tie: totals equal at 2,400.00 only by offsets, 600.00 over and 600.00 under: 1 differs, 1 aging only, 1 ledger only, 1 unassigned line, 3 not proved; answers in $out)"
