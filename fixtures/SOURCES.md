# Fixture sources

Every file here is synthetic or public, never a customer file. Fixtures that are **copies** of another tool's
fixtures name their source so CI can keep them in step (R2 spec section 4).

## Copied from Quarter Ingest (keep in step)

- `events/` — the webhook event export and processed-event log scenario (`stripe-events.jsonl`,
  `processed-events.csv`, the `*.expected.jsonl` records, `expected.json`, and `refused/`). Source:
  [quarterso/ingest](https://github.com/quarterso/ingest) tag `v0.3.2`, path `fixtures/events`. These are the records
  the Rust `stripe-events` and `events-log` readers are tested against; Quarter Proofs keeps a copy for its webhooks
  tests and example.
- `processor/stripe-payouts-default-columns.csv` — a default-columns Stripe Payouts report, read by
  `test_real_reader.py` (RealReaderDefaultPayoutsReport) through the pinned `quarter-ingest`. Source:
  [quarterso/ingest](https://github.com/quarterso/ingest) tag `v0.3.2`, path
  `fixtures/processor/stripe-payouts-default-columns.csv`.

When Ingest changes these, refresh the copy and compare SHA-256 against the pinned tag.

## Owned by Quarter Proofs

- `processor/gross-to-net/` — the itemized payout-reconciliation scenario for `quarter proofs gross-to-net`
  (`payout-reconciliation.csv`, `payouts.csv`, `expected.json`, `README.md`). Carved from the `quarter` monorepo with
  this tool; Proofs is its home (not Ingest).

## Example data (not under fixtures/)

- `examples/proofs/exports/{payouts.csv,bank.csv}` — the payouts-against-the-bank example files. Copied from the
  Quarter Flows example (`examples/flows/exports/` in the `quarter` monorepo at `e849738`) so the example runs
  without reaching into another repository.
