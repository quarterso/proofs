# Changelog

All notable changes to Quarter Proofs are recorded here, following
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versions follow semantic versioning;
while the version is below 1.0.0 a minor version may change the public interface.

## Unreleased

## 0.3.2 (2026-12-04)

The first release from this repository, and the first with gross to net and webhooks.

- **Split out of the [quarter](https://github.com/quarterso/quarter) monorepo** into its own repository,
  with history. Quarter Proofs is the payout, gross-to-net and webhooks checks (`python/quarter/proofs.py`,
  the `nickel` jobs, and `money.py` / `bizdays.py`). No behaviour change in the split.
- **`quarter proofs gross-to-net RECON.csv [PAYOUTS.csv] [BANK.csv]`** proves a payout gross to net: it reads a
  processor's itemized payout reconciliation report and, per payout, sorts its rows into charges, refunds, disputes,
  fees and other, adds them up, and answers whether they tie to the Payouts report's amount (`ties`, `off` with the
  rows' lines named, or `not proved` when there are no rows). Rows whose payout the report does not hold are listed
  apart, never dropped. Amounts stay in minor units with the currency's own exponent; a negative payout is a debit;
  no customer name, email or description reaches an output. Writes `answers.csv`, `answers.json` and a hash-chained
  `receipts.jsonl`. Also a Quarter Flows step (`use = "gross_to_net"`) with a `payout_off` check. Exit 0, 1 or 2.
- **`quarter proofs webhooks EVENTS LOG`** checks the processed-event log against the processor's event export:
  one answer per event (`processed`, `pending`, `missed`, `at_risk`, `duplicate`, `out_of_order`, `unknown`,
  `not_proved`), each citing the lines it rests on, with hash-chained receipts. It reads both files through
  `quarter-ingest` (reader kinds `stripe-events` and `events-log`), never over the network, and never writes an
  event's payload. Exit 0 when every event is processed or pending, 1 when any needs a look, 2 on a bad input or a
  `--as-of` before the files end.

## Before the split

Quarter Proofs lived in the `quarter` monorepo before this repository. Its earlier history, including the first
`quarter proofs payouts` release, is in the monorepo changelog:
[quarterso/quarter `CHANGELOG.md`](https://github.com/quarterso/quarter/blob/main/CHANGELOG.md).
