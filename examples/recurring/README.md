# Quarter Proofs: what recurs on a statement?

Export one or more bank or card statements as CSV (or OFX, BAI2, camt.053), then:

```sh
quarter-proofs recurring statement1.csv statement2.csv
```

Every file is read once through quarter-ingest. The command groups transactions by payee and answers, one row each:

- **recurring**: the same payee at a regular gap (weekly, monthly, quarterly or yearly), with a typical amount, when
  it was last seen and when the next one is expected. 3 or more hits, or 2 for a yearly gap.
- **price_rise**: a recurring payee whose amount only ever rose; the old line, the new line and the change are named.
- **variable**: a recurring payee whose amount moves up and down by more than 20% (a utility, say); never a rise.
- **new_recurring**: a recurring, steady-amount payee first seen in the last cycle of the period.
- **duplicate**: the same payee and amount, in the same direction, within 3 days; both lines are listed. A charge and its refund are not a duplicate.
- **fee**: a line matching a fee rule in [`fees.toml`](../../python/quarter/nickel/fees.toml) (overdraft, foreign
  transaction, late, interest charge, monthly service). Point `--fees` at your own copy to extend it.

Each answer cites the file and line of every transaction it rests on. Overlapping statements (the same date, amount
and raw description in two downloads) are counted once, and how many were merged is reported. Payees are matched by a
deterministic, model-free normaliser (it strips store numbers, card suffixes, dates and reference digits). The
answers go to `answers.csv` and `answers.jsonl` in a new folder next to the first file (or `--out`). Nothing is
written over an input, and nothing leaves your machine.

Exit 0 when nothing needs a look, 1 when a price rise, duplicate or fee is found, 2 when a file cannot be read.

`run.sh` runs it on the two synthetic downloads in `exports/`: four recurring payees (one of them a price rise, one a
variable utility), a duplicate charge, a fee, a one-off that is not recurring, and two overlapping lines that merge.
