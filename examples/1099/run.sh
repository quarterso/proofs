#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Which vendors were paid at or over the threshold in 2026, and which have no W-9 on the list? A made-up ledger: one
# vendor paid 4,800.00 by check with a W-9 on file, one paid 1,700.00 by check (and 1,200.00 by card, left out) with
# no W-9, one under the threshold, one paid only by card, and a January 2027 check that belongs to the next year.
# Needs QUARTER_INGEST_BIN (quarter-ingest 0.3.6 or newer). Run from the repository root.
set -eu
if [ -z "${QUARTER_INGEST_BIN:-}" ]; then
  echo "set QUARTER_INGEST_BIN to a quarter-ingest binary (https://github.com/quarterso/ingest/releases)" >&2
  exit 2
fi
root=$(cd "$(dirname "$0")/../.." && pwd)
out=$(mktemp -d)/answers
code=0
python3 "$root/python/bin/quarter-proofs" 1099 "$root/examples/1099/exports/books.csv" --year 2026 --threshold 600 \
  --w9 "$root/examples/1099/exports/w9.csv" --out "$out" > "$out.txt" || code=$?
test "$code" -eq 1
head -1 "$out.txt" | grep -q '^Vendors paid in 2026, threshold 600: 2 at or over (1 with no W-9 on the list), 1 under, 1 paid only by card or processor\.$'
grep -q '^no_w9,Maple Court Design,USD,2026,170000,2,60000,120000,1,missing,books.csv:10 books.csv:11,books.csv:15,' "$out/answers.csv"
grep -q '^over,Northwind Staffing,USD,2026,480000,2,60000,0,0,on_file,books.csv:7 books.csv:9,,' "$out/answers.csv"
grep -q '^under,Alder Bookkeeping,USD,2026,45000,1,' "$out/answers.csv"
grep -q '^card_only,Paper Lantern Supply,USD,2026,0,0,60000,135000,1,missing,,books.csv:16,' "$out/answers.csv"
echo "1099: ok (1 vendor with no W-9, 1 over, 1 under, 1 card only; answers in $out)"
