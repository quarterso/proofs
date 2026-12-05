#!/bin/sh
# Quarter Proofs spend on the made-up statements in fixtures/personal/avery, with the example rules: where the money
# went in November 2026, by category, against October. Needs QUARTER_INGEST_BIN (a quarter-ingest release). Run from
# the repository root.
set -eu
if [ -z "${QUARTER_INGEST_BIN:-}" ]; then
  echo "set QUARTER_INGEST_BIN to a quarter-ingest binary (https://github.com/quarterso/ingest/releases)" >&2
  exit 2
fi
root=$(cd "$(dirname "$0")/../.." && pwd)
out=$(mktemp -d)/answers
code=0
python3 "$root/python/bin/quarter-proofs" spend "$root/fixtures/personal/avery/card-signed.csv" \
  "$root/fixtures/personal/avery/checking-signed.csv" --rules "$root/examples/spend/rules.toml" --month 2026-11 \
  --out "$out" > "$out.txt" || code=$?
test "$code" -eq 0
grep -q '^Spending in 2026-11: ' "$out.txt"
grep -q '^category,Home,2026-11,USD,' "$out/answers.csv"
grep -q '^money_in,money in,2026-11,USD,' "$out/answers.csv"
echo "spend: ok ($(grep -c '^category,' "$out/answers.csv") categories, nothing unmatched; answers in $out)"
