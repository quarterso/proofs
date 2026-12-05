# Threat notes (Quarter Proofs)

These are the notes for Quarter Proofs: the payout, gross-to-net and webhooks checks. Reading and masking are
Quarter Ingest's; signing is Quarter Receipts'. See those repositories for their own notes.

## 1. What an answer shows

An answer (`landed`, `ties`, `processed`, and the rest) rests on the lines it cites in the input files, as read by
`quarter-ingest`. The answer is only as good as those files: Quarter Proofs does not go to a bank or a processor to
confirm them, and it moves no money.

## 2. What an answer does not show

- Whether the exported file matches what the bank or processor actually did. Quarter Proofs compares the files you
  give it; it does not fetch the truth behind them.
- Anything a reader did not read. A column `quarter-ingest` does not parse is not in the record, so it cannot change
  an answer.

## 3. No payload, no personal data in an output

Quarter Proofs must never write a customer name, email, description or an event's payload to `answers.csv`,
`answers.json` or `receipts.jsonl`. The webhooks job reads event exports whose payloads hold personal data; only the
event id, type, time and the derived answer are written. `test_proofs_webhooks` checks that a payload email in the
input never reaches an output.

## 4. Spreadsheet formulas

A value that a spreadsheet would run as a formula (a leading `=`, `+`, `-`, `@`, tab or carriage return) is written
to `answers.csv` with a leading quote, so opening the file in a spreadsheet cannot execute a cell. Blank cells are
left blank. `test_proofs_csv_guard` pins this.

## 5. The receipt chain

Each run writes `receipts.jsonl`, each line naming the hash of the line before it. The chain catches an edit, removal
or reorder of the run's receipts. It is **not signed**: anyone who can rewrite the whole file can write a new valid
chain. Signed receipts are [Quarter Receipts](https://github.com/quarterso/receipts).

## 6. Reading

Every input is read through `quarter-ingest`, a local binary, never over the network. If the binary is missing or
speaks a record contract this tool does not know, the job is refused rather than guessing.

## 7. Not covered

- The security of `quarter-ingest` itself (its own notes).
- A machine an attacker already controls, or files they can already rewrite.
- No independent security review of this code has been done.
