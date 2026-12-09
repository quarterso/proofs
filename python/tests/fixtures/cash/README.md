# Fixtures for `proofs cash` (synthetic, invented names)

Five scenarios for Example Cash Co., one bank account (Operating Checking). Every scenario opens at 1,000.00 USD.

Layouts:
- `books.csv`: QuickBooks Online General Ledger CSV, the debit-positive layout used by Proofs' `examples/books-bank` and `examples/tie-out` (title lines, a header row, one section per account, "Total for" lines, a TOTAL line).
- `bank.csv` (s1 to s3): `Date,Description,Amount,Transaction ID`, the bank CSV layout of Proofs' `examples/books-bank`. No balance, so the roll-forward is `computed` from `--opening`.
- `bank/statement-YYYY-MM.ofx` (s4, s5): one OFX 2.2 statement per month (Open Financial Exchange 2.2, ofx.net: `BANKTRANLIST` with `STMTTRN` lines and a closing `LEDGERBAL`).
- `map.csv`, `classify.toml`, `tax.csv`: the inputs the spec defines.

Answer keys: `period,measure,first,second,difference,note,state`; every amount column is a number or empty. They come from the scenario definition in `make.py` (plain sums of the bank and books lines by month, fiscal year and trailing 12 months), checked by hand below. Nothing in them comes from running Proofs. `python3 -I make.py <dir>` rewrites everything.

Period rule (as in the spec): every fiscal year the months touch, then the trailing 12 months ending `--to`; a period not fully covered gets one `all measures` row, `not proved`, with "N of 12 months".

Commands (all with `--account "Operating Checking" --map map.csv --classify classify.toml --opening 1000.00`):
- s1 to s3: `--bank bank.csv --from 2026-10 --to 2026-12` (s1 adds `--tax tax.csv`).
- s4: `--bank bank/*.ofx --from 2025-01 --to 2026-12 --tax tax.csv` gives `answer-key.csv`; the same with `--to 2026-11` gives `answer-key-to-2026-11.csv`.
- s5: `--bank bank/*.ofx --from 2026-10 --to 2026-11`.

## s1-clean

Everything ties. October: revenue deposits 1,200.00 + 800.00 = 2,000.00 (the 2,000.00 owner contribution is not revenue); books Sales 2,000.00. Expenses 500.00 + 150.00 = 650.00 both sides. Closing 1,000.00 + 4,000.00 - 650.00 = 4,350.00. November: revenue 1,500.00 + 700.00 = 2,200.00; withdrawals 1,625.50 less the 1,000.00 transfer to savings = 625.50 = rent 500.00 + supplies 125.50. Closing 4,924.50. December: deposits 7,200.00 less loan proceeds 5,000.00 = 2,200.00 = 1,300.00 + 900.00; withdrawals 824.25 less the loan payment 250.00 = 574.25. Closing 11,300.25. FY2026, the trailing 12 months and both tax lines: `not proved`, 3 of 12 months.

## s2-unrecorded-deposit

As s1, plus a bank deposit on 2026-11-18, CUSTOMER PAYMENT DELTA 450.00, that the books never recorded. November receipts differ by +450.00 (bank higher) and so does books cash. Closings 4,350.00, 5,374.50, 11,750.25.

## s3-fees-not-recorded

As s1, but the two October customer payments arrive as processor payouts net of fees: 1,164.90 (gross 1,200.00, fee 35.10) and 776.50 (gross 800.00, fee 23.50). The books recorded the gross amounts as deposits and no fee expense. October receipts differ by -58.60 (bank lower) and so does books cash. Closings 4,291.40, 4,865.90, 11,241.65.

## s4-two-years (Jan 2025 to Dec 2026, 24 monthly OFX statements)

Every month (i = 0 for Jan 2025 to 23 for Dec 2026): ACME pays 1,000.00 + 10.00 x i on the 5th, BLUE 600.00 + 5.00 x i on the 18th; rent 500.00 on the 8th and supplies 120.00 on the 24th (expenses 620.00 a month). Events: owner contribution 3,000.00 (2025-03-12), loan proceeds 10,000.00 (2025-06-02), loan payment 300.00 on the 15th from July 2025, transfer to savings 2,000.00 (2026-02-16).

Timing case: CUSTOMER PAYMENT LATE OCT 1,000.00 is in the books on 2026-10-30 and at the bank on 2026-11-02. October receipts and books cash differ by -1,000.00, November by +1,000.00, and FY2026 and the trailing 12 months tie. The no-tolerance rule shows both months and the year agrees.

FY2025 by hand: ACME 12 x 1,000.00 + 10.00 x (0 + ... + 11 = 66) = 12,660.00; BLUE 12 x 600.00 + 5.00 x 66 = 7,530.00; revenue 20,190.00 both sides. Non-revenue deposits 3,000.00 + 10,000.00 = 13,000.00, so deposits 33,190.00. Expenses 12 x 620.00 = 7,440.00; loan payments 6 x 300.00 = 1,800.00, so withdrawals 9,240.00. Closing 1,000.00 + 33,190.00 - 9,240.00 = 24,950.00.

FY2026 by hand: ACME 12,000.00 + 10.00 x (12 + ... + 23 = 210) = 14,100.00; BLUE 7,200.00 + 5.00 x 210 = 8,250.00; plus the late October payment 1,000.00: revenue 23,350.00 both sides. Withdrawals 7,440.00 + 12 x 300.00 + 2,000.00 = 13,040.00. Closing 24,950.00 + 23,350.00 - 13,040.00 = 35,260.00. With `--to 2026-12` the trailing 12 months are FY2026.

Tax: 2025 gross receipts 20,190.00 and deductions 7,440.00 tie. 2026 gross receipts on the return are 23,850.00, 500.00 above both the revenue deposits and books revenue (23,350.00): `differs`, +500.00. 2026 deductions 7,440.00 tie.

With `--to 2026-11` (`answer-key-to-2026-11.csv`): FY2026 is `not proved`, 11 of 12 months, and so are its tax lines. The trailing 12 months run Dec 2025 to Nov 2026: Dec 2025 revenue 1,110.00 + 655.00 = 1,765.00; Jan to Nov 2026 is 23,350.00 less Dec 2026 (1,230.00 + 715.00 = 1,945.00) = 21,405.00; total 23,170.00. Withdrawals 12 x 620.00 + 12 x 300.00 + 2,000.00 = 13,040.00. Opening on 2025-12-01: 24,950.00 less Dec 2025's net (1,765.00 - 920.00 = 845.00) = 24,105.00. Closing 24,105.00 + 23,170.00 - 13,040.00 = 34,235.00, the November 2026 statement balance.

## s5-balance-break (Oct and Nov 2026, two OFX statements)

October: 900.00 in, 500.00 rent out, ledger balance 1,400.00: ties. November: 950.00 in, 500.00 out, so the lines give 1,850.00, but the statement's ledger balance is 1,775.00 because a 75.00 service charge the bank posted on 2026-11-20 is missing from the exported transaction list (and from the books). The roll-forward differs by +75.00 (lines minus statement); receipts, disbursements and books cash tie. FY2026 and the trailing 12 months: `not proved`, 2 of 12 months.
