# Quarter Proofs

Did every payout reach your bank, does each payout equal its itemized rows, and was every webhook event
processed once? One command, an answer per payout or per event, each citing the file lines it rests on.

Quarter Proofs reads your payment and bank exports through [Quarter Ingest](https://github.com/quarterso/ingest)
and answers three money questions on your own machine. Nothing is sent over the network.

## Run it in 60 seconds

Quarter Proofs reads every file through the `quarter-ingest` binary, so you need it beside the command.
Download the `quarter-ingest` release for your system from
[quarterso/ingest](https://github.com/quarterso/ingest/releases) (verify it, below), then point
`QUARTER_INGEST_BIN` at it and run the in-repo example:

```sh
export QUARTER_INGEST_BIN=/path/to/quarter-ingest
sh examples/proofs-gross-to-net/run.sh
```

Expected output:

```
gross-to-net: ok (6 ties, 1 off, 1 not proved, 1 without a payout; answers in <tmp>/answers)
```

It runs `quarter proofs gross-to-net` on two synthetic files under
[`fixtures/processor/gross-to-net`](fixtures/processor/gross-to-net) and checks the answer. The
other jobs have their own examples: `examples/proofs/run.sh` (payouts against the bank, on
[`examples/proofs/exports`](examples/proofs/exports)) and `examples/proofs-webhooks/run.sh`
(the processed-event log, on [`fixtures/events`](fixtures/events)).

> The standalone `quarter proofs` entrypoint (a `quarter-proofs.pyz`) is **not in this repo yet**; see
> "Not done yet". Today the examples call the `quarter` launcher from the
> [quarter](https://github.com/quarterso/quarter) repository. The job logic itself
> (`python/quarter/proofs.py`) is here and fully tested.

## Your own files

Quarter Proofs reads three kinds of export, each through Quarter Ingest:

- **Payouts report** and **bank statement** for `proofs payouts` (Stripe Payouts report; a bank CSV, BAI2
  or camt.053). Download the Payouts report from Stripe → Reports → Payouts, and the statement from your bank.
- **Itemized payout reconciliation report** for `proofs gross-to-net` (Stripe → Reports → Payout reconciliation).
- **Event export** and your **processed-event log** for `proofs webhooks`.

```sh
quarter proofs payouts PAYOUTS.csv BANK.csv --out DIR
quarter proofs gross-to-net RECON.csv [PAYOUTS.csv] [BANK.csv] --out DIR
quarter proofs webhooks EVENTS LOG [--as-of TIME] --out DIR
```

## What it answers and what it refuses

Each job writes `answers.csv`, `answers.json` and a hash-chained `receipts.jsonl`, and names its answer per payout or event:

- **payouts**: `landed`, `late`, `short`, `over`, `missing`, `failed`, `not proved yet` — did the payout reach the bank?
- **gross-to-net**: `ties`, `off` (the rows' lines named), `not proved` (no itemized rows) — does the payout equal its rows?
- **webhooks**: `processed`, `pending`, `missed`, `at risk`, `duplicate`, `out of order`, `unknown`, `not proved` — was the event handled once, in order?

**Refusals** name the file and line and what to do next (for example `payouts.csv: line 3: the amount is not a number`).
A file no reader reads is refused by Quarter Ingest with its reason, never a stack trace.

**Exit codes:** `0` every payout/event is clear, `1` something needs a look, `2` a bad input or misuse.

Amounts stay in minor units with the currency's own exponent. No customer name, email or description reaches an
answer or a receipt: the webhooks job never writes an event's payload, and `answers.csv` quotes any cell a spreadsheet
would read as a formula.

## Limits

- Every file is read through `quarter-ingest`; a format it has no reader for is refused there, not here.
  See [quarterso/ingest](https://github.com/quarterso/ingest) for what reads today.
- Receipts are hash-chained but **not signed** (signing is [Quarter Receipts](https://github.com/quarterso/receipts)).
- The gross-to-net and webhooks checks are pinned by `python/tests/test_gross_to_net_spec.py` and
  `python/tests/test_proofs_webhooks.py` (and the payout check by `python/tests/test_proofs_cli.py`); those tests
  need the `quarter` CLI and `QUARTER_INGEST_BIN` to run (see "Not done yet").
- Linux and macOS. No independent security review has been done (`SECURITY.md`, `docs/threat-model.md`).

## Use it with the rest

- **`quarter`** — `quarter proofs ...` is one of the subcommands of the [quarter](https://github.com/quarterso/quarter) command.
- **Quarter Ingest** — the reader this tool depends on, [quarterso/ingest](https://github.com/quarterso/ingest) (binary `quarter-ingest`).
- **Claude, Cursor, VS Code** — the money skills ship in the Claude plugin. Install it with:

  ```
  /plugin marketplace add quarterso/skills
  /plugin install quarter@quarter
  ```

  (Until the skills repo is public, use `/plugin marketplace add quarterso/quarter`.) These are the money
  skills; the money-code checker is Quarter Guard, a separate tool.

## Verify a download

Each release carries `SHA256SUMS` and a build attestation. For a file `F`:

```sh
gh attestation verify F --repo quarterso/proofs
sha256sum -c SHA256SUMS
```

## Not done yet

This repository is a faithful extraction of the proofs tool from the `quarter` monorepo. These items are open:

- **No standalone `quarter proofs` entrypoint / `quarter-proofs.pyz`.** The job logic is in
  `python/quarter/proofs.py` (with its own `main()`), but the user-facing command still comes from the
  `quarter` launcher in the monorepo. The pyz with the ingest client inside (spec R2 §3) is not built here yet.
- **Four tests do not run in this repo as-is:** `test_proofs_cli`, `test_proofs_webhooks`,
  `test_gross_to_net_spec` and `test_real_reader` import `quarter.cli` (the monorepo CLI, which also routes
  Quarter Watch) and/or need `QUARTER_INGEST_BIN`. They are kept here unchanged for history; the self-contained
  tests (`test_money_and_days`, `test_nickel_payouts`, `test_proofs_csv_guard`) run in CI. Adapting the four to the
  standalone entrypoint is a later change.
- **The contract test** (R2 §4) against a pinned `quarter-ingest` release is scaffolded in `ingest.lock` but the
  schema SHA-256 pin is still to be captured from the pinned binary.
- **Vendored modules.** `python/quarter/files.py` (the Quarter Ingest client) and `python/quarter/pipeline/`
  (from Quarter Flows) are vendored copies, pinned in `vendor.lock`; see `python/quarter/VENDORED.md`.
- **macOS CI** turns on when the repo goes public; while private, CI is Linux-only.

See the [Quarter family page](https://github.com/quarterso/quarter) for all the tools.
