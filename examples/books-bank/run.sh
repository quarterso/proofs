#!/bin/sh
# Quarter Proofs books-bank on a made-up ledger and statement: the Operating Checking account in the books, line by
# line, against the bank. Planted: a deposit booked but never received, a check booked at 1,200.00 that cleared at
# 1,250.00, and a bank fee nobody booked. Needs QUARTER_INGEST_BIN (a quarter-ingest release). Run from the
# repository root.
set -eu
if [ -z "${QUARTER_INGEST_BIN:-}" ]; then
  echo "set QUARTER_INGEST_BIN to a quarter-ingest binary (https://github.com/quarterso/ingest/releases)" >&2
  exit 2
fi
root=$(cd "$(dirname "$0")/../.." && pwd)
out=$(mktemp -d)/answers
code=0
python3 "$root/python/bin/quarter-proofs" books-bank "$root/examples/books-bank/exports/books.csv" \
  "$root/examples/books-bank/exports/bank.csv" --account "Operating Checking" --out "$out" > "$out.txt" || code=$?
test "$code" -eq 1
head -1 "$out.txt" | grep -q '^Operating Checking against the bank (2026-11-02 to 2026-11-20): 4 matched, 2 only in the books, 2 only at the bank\.$'
grep -q '^books_only,2026-11-04,31040,USD,' "$out/answers.csv"
grep -q '^bank_only,2026-11-20,-1200,USD,,bank.csv line 7,' "$out/answers.csv"
echo "books-bank: ok (4 matched, 2 only in the books, 2 only at the bank; answers in $out)"
