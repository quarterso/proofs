#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
# Did the bank feed drop out, or post entries twice? A made-up November ledger whose bank feed was off from the 5th to
# the 11th (three bank lines nobody booked), with one check posted twice when it came back, and a wire fee nobody
# booked. Needs QUARTER_INGEST_BIN (a quarter-ingest release). Run from the repository root.
set -eu
if [ -z "${QUARTER_INGEST_BIN:-}" ]; then
  echo "set QUARTER_INGEST_BIN to a quarter-ingest binary (https://github.com/quarterso/ingest/releases)" >&2
  exit 2
fi
root=$(cd "$(dirname "$0")/../.." && pwd)
out=$(mktemp -d)/answers
code=0
python3 "$root/python/bin/quarter-proofs" feed "$root/examples/feed/exports/books.csv" \
  "$root/examples/feed/exports/bank.csv" --account "Operating Checking" --out "$out" > "$out.txt" || code=$?
test "$code" -eq 1
head -1 "$out.txt" | grep -q '^Operating Checking against the bank (2026-11-02 to 2026-11-17): 1 feed gap(s), 1 duplicate(s), 0 other line(s) only in the books, 1 other line(s) only at the bank\.$'
grep -q '^gap,2026-11-05,2026-11-11,-15160,31040,46200,USD,3,,bank.csv line 5; bank.csv line 6; bank.csv line 7,' "$out/answers.csv"
grep -q '^duplicate,2026-11-13,2026-11-13,-120000,,,USD,2,' "$out/answers.csv"
grep -q '^bank_only,2026-11-17,2026-11-17,-1500,,,USD,1,,bank.csv line 11,' "$out/answers.csv"
echo "feed: ok (1 gap, 1 duplicate, 1 other bank line; answers in $out)"
