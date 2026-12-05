#!/bin/sh
# Quarter Proofs ap on two made-up weekly payment files (NACHA) from the bank: Quillfern Studio is paid 980.00 twice a
# week apart, and Northpeak Freightways is paid into an account it was never paid into before. Needs
# QUARTER_INGEST_BIN (a quarter-ingest release). Run from the repository root.
set -eu
if [ -z "${QUARTER_INGEST_BIN:-}" ]; then
  echo "set QUARTER_INGEST_BIN to a quarter-ingest binary (https://github.com/quarterso/ingest/releases)" >&2
  exit 2
fi
root=$(cd "$(dirname "$0")/../.." && pwd)
out=$(mktemp -d)/answers
code=0
python3 "$root/python/bin/quarter-proofs" ap "$root/examples/ap/exports/week-1.ach" \
  "$root/examples/ap/exports/week-2.ach" --out "$out" > "$out.txt" || code=$?
test "$code" -eq 1
head -1 "$out.txt" | grep -q '^6 payment(s), 19,520.00 USD in all: 1 to a new account, 1 possible duplicate(s)\.$'
grep -q '^bank_changed,Northpeak Freightways,2026-11-13,231000,USD,' "$out/answers.csv"
grep -q '^duplicate,Quillfern Studio,2026-11-13,98000,USD,' "$out/answers.csv"
echo "ap: ok (1 new account, 1 duplicate; answers in $out)"
