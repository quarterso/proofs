#!/bin/sh
# Quarter Proofs journal on the made-up gross-to-net fixtures: one balanced entry per payout that ties, with the bank
# account renamed; the payout that is off, the one with no rows and the rows of a payout the payouts report lacks are
# listed, never journaled. Needs QUARTER_INGEST_BIN (a quarter-ingest release). Run from the repository root.
set -eu
if [ -z "${QUARTER_INGEST_BIN:-}" ]; then
  echo "set QUARTER_INGEST_BIN to a quarter-ingest binary (https://github.com/quarterso/ingest/releases)" >&2
  exit 2
fi
root=$(cd "$(dirname "$0")/../.." && pwd)
F="$root/fixtures/processor/gross-to-net"
out=$(mktemp -d)/entries
code=0
python3 "$root/python/bin/quarter-proofs" journal "$F/payout-reconciliation.csv" "$F/payouts.csv" \
  --account bank="Operating Checking" --out "$out" > "$out.txt" || code=$?
test "$code" -eq 1
head -1 "$out.txt" | grep -q '^6 payout(s) journaled, 2 not journaled; not in the journal either: 1 payout(s) the payouts report does not hold\.$'
grep -q '^- po_GTN5NoPayout: not journaled: 1 row(s) of 67.67 USD name this payout, which the payouts report does not hold' "$out.txt"
grep -q '^payout-po_GTN1Ties,2026-11-06,Operating Checking,361.53,,USD,' "$out/journal.csv"
grep -q '^payout-po_GTN1Ties,2026-11-06,Sales,,399.00,USD,' "$out/journal.csv"
grep -q '^po_GTN3Off,not_journaled,' "$out/answers.csv"
echo "journal: ok (6 balanced entries, 3 payouts listed; entries in $out)"
