#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# What changed in the books this month? A made-up general ledger for October and November 2026: a software bill that
# more than doubled, contractors halved, new travel, advertising that stopped, and rent, sales and office supplies
# within the thresholds. The top movers rank every account by its change, flagged or not.
set -eu
if [ -z "${QUARTER_INGEST_BIN:-}" ]; then
  echo "set QUARTER_INGEST_BIN to a quarter-ingest binary (https://github.com/quarterso/ingest/releases)" >&2
  exit 2
fi
root=$(cd "$(dirname "$0")/../.." && pwd)
out=$(mktemp -d)/answers
code=0
python3 "$root/python/bin/quarter-proofs" flux "$root/examples/flux/exports/books.csv" --out "$out" > "$out.txt" || code=$?
test "$code" -eq 1
head -1 "$out.txt" | grep -q '^2026-11 against 2026-10: 4 account(s) changed past 10% and 500, 4 steady\.$'
grep -q '^up,Software Subscriptions,USD,2026-11,264000,2026-10,120000,144000,120.0,2,1,' "$out/answers.csv"
grep -q '^down,Contractors,USD,2026-11,200000,2026-10,400000,-200000,-50.0,1,1,' "$out/answers.csv"
grep -q '^new,Travel,USD,2026-11,185000,2026-10,0,185000,,1,0,' "$out/answers.csv"
grep -q '^stopped,Advertising,USD,2026-11,0,2026-10,90000,-90000,-100.0,0,1,' "$out/answers.csv"
grep -q '^1\. Contractors: -2,000\.00 USD, 28\.6% of all movement$' "$out.txt"
grep -q '^1,Contractors,USD,down,200000,400000,-200000,2857,' "$out/movers.csv"
grep -q '^5,Sales,USD,steady,-1260000,-1200000,-60000,857,' "$out/movers.csv"
test "$(wc -l < "$out/movers.csv")" -eq 6
echo "flux: ok (1 up, 1 down, 1 new, 1 stopped, 4 steady; answers in $out)"
