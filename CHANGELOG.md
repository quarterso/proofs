# Changelog

All notable changes to Quarter Proofs are recorded here, following
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versions follow semantic versioning;
while the version is below 1.0.0 a minor version may change the public interface.

## Unreleased

- Reads through Quarter Ingest 0.3.12 (`ingest.lock`): its MCP read_file also returns the head line (format, one-sided and merged transactions, statements). The contract and schema hash are unchanged.
## 0.3.21 (2026-12-09)

- Reads through Quarter Ingest 0.3.11 (`ingest.lock`): Xero's General Ledger Detail and Account Transactions exports. The contract and schema hash are unchanged.
- **cash: statement chains.** A month of daily BAI2 files or weekly camt.053 statements is now judged by chaining the statements on balances (a later opening equals the earlier closing), so a weekend with no file is not a gap. A break shows as `differs` naming both statements; the first or last days of a month with no statement are `not proved`; a month end inside a statement is `computed`. Needs an Ingest that reports `opening_minor`.
- **Xero ledgers (General Ledger Detail).** `tie-out` (and the tie-out of `close`) reads Ingest's head line: every
  account a one-sided transaction touches, the line's own account and every account its Related account names, is
  `not_proved` with `one-sided transaction: row N` (all rows), never `tied`; its figures are still shown. `cash` uses
  one-sided transactions as they stand (it measures the bank side) and lists their rows in its notes. `tie-out` no
  longer reads two alike lines of one entry (an invoice with two revenue lines of one amount) as an entry posted twice.
  `anomalies` and the cash counts are unchanged: two identical same-day payments are two entries and are reported as
  duplicates, and split payments are counted once. `anomalies` now compares one-sided lines (entry_basis single) as
  duplicate candidates on the same keys as every entry, so a duplicate never hides because of how pairing came out
  (QuickBooks outputs are byte for byte unchanged). `tie-out` notes an account whose opening the ledger does not state,
  notes Xero entries of the same content as a possible duplicate for review (a note only: no state, count or exit code
  changes), says when Ingest lists `merged` lines whose duplicates cannot be told apart (`tie-out` and `anomalies`), and
  matches Related account names without regard to case. Needs the Quarter Ingest release with the Xero ledger readers; the
  pin (`ingest.lock`) moves with it. See `docs/xero-decisions.md`.
- Reads through Quarter Ingest 0.3.10 (`ingest.lock`): each statement's opening balance beside its closing balance, and the Excel readers of 0.3.9. The contract and schema hash are unchanged.
- `quarter-proofs --version` prints the release (for example `quarter-proofs 0.3.21`), so a fresh download can say what
  it is.
- **Known limits (cash statement chains).**
  - One format per account per run: the same account may be written differently by two formats (Ingest masks them differently), so files naming different accounts are refused, and different formats are matched by the last four digits only (the run says so).
  - Two accounts ending in the same four digits read as one.

- Demo runs, bank files synthetic (built from each ledger's own bank lines, so books cash ties by construction):
  the QuickBooks Online sample company's general ledger ties to its trial balance on all 46 accounts; anomalies lists
  6 possible duplicates. Its cash run shows receipts and disbursements differing because the ledger is accrual; June's
  +5,000.00 is an opening-balance-equity deposit counted as revenue without `--classify`; July has no checking line,
  so a bank CSV cannot show the month: July is not proved and later roll-forwards lose their opening (a statement file
  with balances avoids this). The Xero demo company's two ledger exports read through Quarter Ingest 0.3.11 with no
  refusal, 3 entries listed as merged; its cash run: receipts differ by -1,359.48 and disbursements by -2,239.67
  (accrual), books cash ties.

## 0.3.20 (2026-12-09)

- **cash: a month-by-month proof of cash.** `quarter proofs cash BOOKS... --bank FILE... --account NAME --from YYYY-MM
  --to YYYY-MM` reconciles the bank statements of one account to the books for each month, each fiscal year and the
  trailing 12 months (roll-forward, receipts, disbursements, books cash), and to the return's lines when you type
  them in with `--tax`. Writes `answers.csv`, `answers.json`, `lines.csv` and a hash-chained `receipts.jsonl`. Exit 1
  when anything differs or is not proved. An OFX statement's closing balance is read from the header line of the
  Quarter Ingest read when the statement covers one calendar month; a month without one is `not proved`. A month is covered only by a statement that spans it or, for a CSV, a line in it. An example is in `examples/cash`.
- Tested on five synthetic scenarios whose answers were written from the scenario, not from Proofs (bank CSV and
  monthly OFX statements, two fiscal years, a month-end timing difference, a tax-return difference and a statement
  balance break). Not yet run on a public demo company's ledger with a bank file.

## 0.3.19 (2026-12-07)

- **after-close: did a closed month change after you closed it?** `quarter proofs after-close CLOSED_TB LATER_TB`
  compares the trial balance you closed on with one exported later at the same day, account by account: `changed`,
  `new`, `gone` or `same`, with both balances, the change and the line on each trial balance. Exit 1 when any account
  moved, 0 when none did, 2 when refused (different days, the same file twice, not a trial balance). An example
  with planted changes is in `examples/after-close`. Both exports must use the same basis (accrual or cash) and
  report settings; the summary says so whenever an account moved.
- **On real exports.** Run through Quarter Ingest 0.3.8 on the trial balances of two public demo companies, each
  against a byte-different copy of itself (no account moved: 28 in the Xero US demo company at 2026-12-31, 46 in
  the QuickBooks Online sample company at 2026-12-06) and against a copy with planted changes (each changed
  account found, with both lines). Two exports of one day from the books software itself are not tried yet.

## 0.3.18 (2026-12-07)

**On real exports.** Every check that reads a ledger, a trial balance or an aging was run on the real exports of two
public demo companies, read locally through Quarter Ingest 0.3.8 (the files are not in this repository):

- QuickBooks Online sample company, at 2026-12-06: the general ledger with its Account List (`--accounts`), the
  trial balance, and the A/R and A/P aging summaries.
- Xero US demo company, at 2026-12-31: Account Transactions for October to December, the trial balance, and the A/R
  and A/P aging summaries.

| Check | QuickBooks sample company | Xero US demo company |
|---|---|---|
| tie-out | 46 of 46 accounts tie. | 12 balance sheet accounts tie as opening plus lines. 20 income and expense accounts are `periods_differ`: the ledger holds October to December, the trial balance the year to date. |
| review | Undeposited Funds 2,062.52 and Opening Balance Equity 9,337.50 to look at. | Historical Adjustment 4,130.98 credit to look at. |
| flux | December against November: 13 accounts moved past 10% and 500, 25 steady. | November against October: 12 moved, 17 steady. Lines whose partner is unknown are cited as such. |
| anomalies | 126 entries: 6 duplicate, 53 weekend, 5 round. | 220 entries: 17 duplicate, 42 weekend, 3 round; 136 single lines not compared for duplicates. |
| 1099 (2026, threshold 600) | 4 vendors at or over, 12 under, 2 paid only by card. | Asks for a ledger with a transaction type column; Account Transactions has none. |
| aging | Total 5,281.52 ties; 17 customers tie. | Total 9,172.63 is equal only with the ledger's opening balance, which names no party, so it does not tie: 4 customers unproved, 2 differ, 4 only in the ledger. |
| ap-aging | Total 1,602.67 credit ties; 5 vendors tie. | Total 10,291.84 is equal only with the ledger's opening balance, which names no party, so it does not tie: 8 vendors unproved, 4 differ, 1 only in the aging. |
| close | November is not ready: tie-out waits for a trial balance dated November 30 (the export is dated December 6); flux and anomalies have items to review. | December is not ready: tie-out has 20 accounts to review. |
| verify-pack | The pack is whole. | The pack is whole. |

What comes next: books-bank, feed, payouts, gross-to-net, webhooks, journal, recurring, spend, ap, payroll and
schedule run on the example files in `examples/` today; runs on real demo-company bank statements, processor
reports, ACH files and payroll registers are next. The 1099 `unproved` kind and the trial balance findings run on
example ledgers today: neither demo company's exports hold a paying line whose partner is unknown or a trial balance
out of balance. A Xero export with transaction types for 1099 is next.

- **tie-out reports what the trial balance says about itself.** Quarter Ingest 0.3.8 reads a trial balance whose
  debits and credits differ (a finding about the books, not a broken file) and one with no total row. tie-out now
  says each plainly, for the closing and the opening trial balance: "The trial balance's debits exceed its credits by
  1.00 USD." and "The trial balance: no total row; totals checked by sum." The result carries both
  (`trial_balance`: `out_of_balance_minor`, `currency`, `notes`). Before, both were dropped unread.
- **`quarter proofs ap-aging BOOKS... --aging FILE --account NAME [--opening TB]`**: does the payables aging summary
  tie to the A/P control account, in total and by vendor? It mirrors `aging` with the side changed. A/P is a credit
  account, and the aging writes money owed to a vendor as a positive amount, so 1,200.00 owed ties only to a 1,200.00
  credit balance. A vendor's debit balance stays on its own row: an aging that nets it into another vendor gives
  `differs` beside `ledger_only` and a `total_offset`, never a tie. Answers name `vendor`, the table's column is
  `vendor`, and the format is `quarter-proofs-ap-aging/1`. It reads the QuickBooks Online A/P Aging Summary and the
  Xero Aged Payables that Quarter Ingest 0.3.8 reads as `payable_aging_line`. A receivables aging given to it is
  refused, and the other way round.
- **aging and ap-aging use the ledger's own opening balance.** When no `--opening` trial balance is given and the
  ledger states opening balances (`opening_balance_line`, as Quarter Ingest reads Xero's Account Transactions), the
  control account starts from its opening balance, and the answers say "opening from the ledger at 2026-09-30". The
  opening balance names no customer or vendor, so it is never assigned to anyone and no party is ever tied while it
  stands: a party whose amounts match is `unproved`, and the total says it "ties only with the ledger's opening
  balance, which names no party". On the Xero US demo company the totals now meet to the cent (A/R 9,172.63, A/P
  10,291.84); before, they differed by exactly the opening balances (8,852.50 and 2,298.92).
- **tie-out and schedule use the ledger's own opening balances, and say so.** When no `--opening` trial balance is
  given and the ledger states opening balances (`opening_balance_line`, as Quarter Ingest reads Xero's Account
  Transactions), each account starts from its opening balance, and the result says `opening_from: "ledger"` and gives
  the day ("Opening balances are the ledger's own, at 2026-09-30."). An `--opening` trial balance still wins. Before,
  those lines were ignored, so every balance sheet account differed by its opening balance.
- **tie-out: `periods_differ`, a new kind.** When the ledger opens after the first day of the trial balance's year, it
  holds less than a year-to-date trial balance. An account with an opening balance (a balance sheet account) compares
  as opening plus lines. An account without one (income or expense) is `periods_differ`: both amounts are shown, and it
  is never tied, even when they match. On the Xero US demo company (lines October to December against the trial
  balance at December 31), 12 balance sheet accounts tie and 20 income and expense accounts are `periods_differ`,
  among them Cost of Goods Sold, Payroll Tax Expense, Postage & Delivery and Wages and Salaries, whose amounts match by
  coincidence.
- **close: a ledger that states opening balances is the pack's ledger.** A Xero Account Transactions export holds
  `opening_balance_line` records beside its ledger lines; close set it aside as "no check in the close pack uses this
  kind of file yet", so its tie-out, books-bank, feed, flux and anomalies never ran. It is now the ledger, and its
  tie-out uses its opening balances. An account that is `periods_differ` is counted to review, so tie-out is never
  clear while any account's periods differ.
- **A line whose partner is unknown is never read as a whole entry.** Quarter Ingest marks a line `entry_basis`
  `"single"` when it could not pair it (Xero Account Transactions has no transaction id). Such a line is real money
  in its account, but only part of an entry. Per job:
  - **anomalies:** a single line is never half of a duplicate. Single lines are left out of the duplicate check and
    counted (`single_lines`), and the summary's first line says so ("...; 136 single lines not compared for
    duplicates"), so a clean result never reads as "no duplicates". Round, weekend and under-limit judge each single line alone,
    and the why says "(one line; the rest of its entry is unknown)".
  - **1099:** a single line of a paying type is never read as a payment. It is left out of every vendor's total and
    listed with its row (`single_lines`, and a line in the summary). A vendor such lines name is never `under`: it
    is `unproved`, a new kind, with the amount and rows left out shown as partner unknown (`single_minor`,
    `single_lines`), unless its counted payments are already at or over the threshold, when it stays `over` or
    `no_w9`.
  - **flux:** a single line counts in its account's month, as every line does, and its citation says
    "(partner unknown)".
  - **journal:** builds its entries from a gross-to-net report, not from a ledger, so its entries hold no single
    line.
  Before, each single line was taken as a complete entry of one line.
- **Reads through Quarter Ingest v0.3.8** (was v0.3.7; same contract and schema hash), which reads QuickBooks
  Online's current general ledger with its Account List, Xero Account Transactions, a Xero US trial balance and both
  A/P agings.
- **`--accounts FILE` on every command that reads a general ledger** (books-bank, feed, tie-out, close, flux,
  anomalies, 1099, schedule, payroll and aging): the QuickBooks Online Account List, handed to Quarter Ingest for a
  ledger that needs it. QuickBooks Online's current general ledger (with a Distribution account column) is read only
  with it. Without it, that ledger is refused in Quarter Ingest's own words: "import the account list first: in
  QuickBooks Online open Reports, run Account List, export it as CSV, and give it with --accounts FILE". Before, the
  ledger was refused with "no reader reads this file whole". Every other ledger reads as before; the list is used only
  when Quarter Ingest asks for it.
- **`quarter proofs review TB [--suspense NAME] [--undeposited NAME] [--opening NAME]`**: what would a reviewer ask about before close? The trial
  balance read for balances that should be empty by then: suspense (uncategorized income or expense, Ask My
  Accountant, Suspense), undeposited (Undeposited Funds, Payments to deposit) and opening_balance (Opening Balance
  Equity, Historical Adjustment). Matched by default name only, never guessed; a trial balance with none of these
  accounts says which names it looked for and is never read as clear. On the QuickBooks Online sample company's own trial balance export it finds
  2,062.52 in Undeposited Funds and 9,337.50 in Opening Balance Equity.

## 0.3.17 (2026-12-06)

- **close**: files that stop before the month never make it ready. A folder holding November 2026's ledger, trial
  balance and bank statement was "Ready to close" for March 2027 (and December, and September), exit 0, because no
  blocking check asked whether its files reach the month. Now tie-out needs a closing trial balance dated on the month's
  last day (one dated November 10 is not November's closing balance), and books-bank and feed need a bank line dated in the month; otherwise each is not run, with the reason, and the
  month is not ready. A statement that ends partway through the month is the statement-coverage work queued for
  Quarter Ingest 0.3.8.
- **flux**: a month whose lines cancel out is no longer called empty. An account with +8,000.00 and -8,000.00 in
  November read "stopped: nothing in 2026-11" beside its own two November lines; it now reads "0.00 USD net in 2026-11
  (2 line(s) that cancel out)". The kind is unchanged: the net activity did stop.
- **recurring**: a price rise is the whole rise. A charge that went 10.00, 12.00, 15.00 was told as "rose from 12.00
  to 15.00" with a change of 3.00, and the first 2.00 was not shown. Now `old_amount_minor` is the first amount,
  `change_minor` the whole rise, and the why names every step.
- **recurring**: refunds for a recurring payee are totalled and each is named. Refunds of 20.00 and 300.00 were told as
  "20.00 back on" the day of the 300.00 one. Now `amount_minor` is the total (320.00) and the why lists each amount
  and day.
- **1099**: a payment that names no one is no longer dropped. Each one in the year (or with no date) is listed with
  its row and amount under `unnamed_payments`, the summary names them, and the command exits 1. Before, a 5,000.00
  check with a blank Name vanished from the answers and the summary.
- **1099**: a vendor under the threshold on its dated payments, whose payments with no date could bring it over, is
  the new kind `undated`, never `under`; every answer now carries `undated_payments`, `undated_minor` and
  `undated_lines`.
- **1099**: a vendor paid in more than one currency is the new kind `mixed_currency`, never `under`: the threshold is
  in US dollars and nothing is converted, so 400.00 USD and 300.00 CAD is not proved under. Each currency's total is
  shown; a US dollar total at or over the threshold on its own stays `over`.
- **journal**: money in the reconciliation report that no entry holds is no longer left out of the answer. Rows that
  name a payout the payouts report does not hold, and rows that name no payout, are listed with their lines, named in
  the summary's first line, and make the command exit 1. Before, gross to net listed them and journal said nothing:
  on the shipped fixtures po_GTN5NoPayout (67.67) never appeared in the journal's output.
- **Files that share a name are two files**: every command that reads several files now cites them by the path given
  when two share a base name (oct/transactions.csv and nov/transactions.csv, or the same General Ledger.csv saved in
  two folders). The readers name a file by its base name, and the overlap merges told files apart by it. Before this
  release, two different files with the same name could drop or double amounts in twelve checks: ap, spend,
  recurring, books-bank, feed, tie-out, flux, anomalies, schedule, aging, payroll and 1099. Before:
  - **ap**: the second payments.ach lost its payments as repeats of the first's. On the shipped example, 3 of 6
    payments vanished, the bank change and the duplicate among them, and the command exited 0 with "0 to a new
    account". The same bytes given twice are now read once and said.
  - **spend, recurring, books-bank, feed**: two overlapping statement downloads that share a name were not merged.
    June spend on the shipped checking statement doubled (4,044.54 for 2,022.27), and recurring called 8 lines
    duplicate charges.
  - **1099, flux, anomalies, schedule, aging, payroll, tie-out**: the same ledger export saved in two folders was counted
    twice. On the 1099 example a vendor paid 450.00 came out over a 600.00 threshold.

## 0.3.16 (2026-12-06)

- **`quarter proofs aging BOOKS... --aging FILE --account NAME [--opening TB]`**: does the receivables aging summary
  tie to the A/R control account? The aging's total against the account's ledger balance on the aging's own day,
  per currency, then each customer against the ledger lines that name it. Lines after the day are left out and
  counted; a ledger with no line by then is not a zero balance. A credit balance never ties with an aging that is
  owed. A customer in only one of the two, and lines that name no customer, are their own answers, and no customer is
  called tied while unassigned lines exist. Equal totals with any customer apart are `total_offset`, never a tie: its
  line begins "Does not tie:" and gives how much the ledger is over the aging and how much under (`over_minor`,
  `under_minor`). Customer names must match exactly; a name that differs by case, spacing or punctuation comes out
  as `aging_only` beside `ledger_only`. A name map is planned. An example is in `examples/aging`.
- **Reads through Quarter Ingest v0.3.7** (was v0.3.6; same contract and schema hash), which reads a QuickBooks or
  Xero receivables aging summary as `aging_line` records.

## 0.3.15 (2026-12-06)

- **Fixed: a bank statement that covers part of a month no longer gives a clear month.** `books-bank` and `feed`
  match only books lines dated inside the bank files' dates. Lines outside were counted and left out, and `close`
  could report the month ready with half of it unchecked. Now those lines are listed, `books-bank` and `feed` do not
  say the books agree while any exist (exit 1), and `close` counts the ones in the month as to review, so the month
  is not ready. A ledger line with no date in the bank account no longer stops `books-bank` with an error: it is
  kept, counted as not checked, and never matched by guess.
- **Fixed: a payout the bank converted is no longer called landed.** When a bank credit cites a payout but is in
  another currency, its amount cannot be compared. `payouts` answered `landed` (and `late`, with no word about the
  currency, when it posted late). It now answers `not_proved`, with the credit, how late it was, and why the amount
  is not compared. A credit of any size used to read the same.
- **`gross-to-net` says how many rows cite no payout.** Rows of the reconciliation report that are in no payout
  were skipped without a word. They are in no payout's sum, so no answer covers them; the result now counts them
  and names their lines, and the summary says so.

## 0.3.14 (2026-12-06)

- **A close pack can be signed.** `quarter proofs close` writes `seal.json` last: the verdict, the counts, each input
  file's hash and the SHA-256 of `SHA256SUMS`. It is the one file `SHA256SUMS` does not list. Sign it with Quarter
  Receipts (`quarter-receipt issue --check close --result PACK/seal.json`); a reader then checks the receipt, the
  seal, `SHA256SUMS` and each file in turn. Quarter Proofs still signs nothing and reaches no network.
- **`quarter proofs verify-pack PACK`**: is this close pack what was written? Every file against `SHA256SUMS`; a
  file missing, changed or added is named; the seal must name that `SHA256SUMS` and state the month, verdict, counts
  and inputs that `index.json` holds. Exit 0 whole, 1 not.

## 0.3.13 (2026-12-06)

- **`quarter proofs payroll BOOKS... --register FILE --map FILE --from DAY --to DAY [--by pay_date|period_end]`**:
  does the payroll register tie to the ledger? Gross pay, employee withholding, employer taxes and net pay are each
  one answer, tied to the lines on their own side of the account the map names. Lines on the other side are shown
  and never netted in, and a total that ties beside them is `tied_on_side`, not `tied` (the map may say payments out
  of a liability are expected). A blank amount, or one with more decimals than its currency has, is refused. Two components in one account on one side are `not_separable`, never tied. Pay runs outside
  the period are left out and counted. Example in `examples/payroll/`.

## 0.3.12 (2026-12-06)

- **`quarter proofs schedule BOOKS... --schedule FILE --as-of YYYY-MM-DD [--opening TB]`**: does a schedule you keep
  tie to the ledger? Prepaids, accruals, fixed assets, deferred revenue: each account's rows on the schedule against
  that account's ledger balance on the day. The schedule names the side each balance should be on (a `side` or a
  `type` column; a row with neither is refused). Answers: `tied`, `differs` with the difference shown whole,
  `wrong_side` when the ledger balance is on the other side (never tied, listed first), or `not_in_ledger`. Lines
  dated after the day are left out and counted. Example in `examples/schedule/`.

## 0.3.11 (2026-12-06)

- **`quarter proofs 1099 BOOKS... --year YYYY --threshold AMOUNT [--w9 FILE] [--card-account NAME]`**: which vendors
  were paid at or over the threshold in the year, and which are not on your W-9 list? One answer per vendor and
  currency (`no_w9`, `over`, `under`, `card_only`) with the row of every payment behind its total. Card and processor
  payments are left out and listed with their rows, as the IRS Instructions for Forms 1099-MISC and 1099-NEC put them
  on Form 1099-K. The threshold is required and never assumed. It prepares the list; it does not decide what is
  reportable. Needs Quarter Ingest 0.3.6 for the name and transaction type on each ledger line. Example in
  `examples/1099/`.
- **Reads through Quarter Ingest v0.3.6** (was v0.3.5; same contract and schema hash), which names who each ledger
  line was with (`party`) and its transaction type.

## 0.3.10 (2026-12-06)

- **`quarter proofs close FOLDER --month YYYY-MM [--account NAME]`**: is the month ready to close? One folder of
  exports in, one pack out. It runs every check that applies (tie-out, books-bank, feed, flux, anomalies, payouts, gross-to-net) and writes
  an index, each check's answers in its own folder, a log of every file by SHA-256 and what it was read as, and
  SHA256SUMS over the pack. Each check is `clear`, `review` (with its count) or `not_run` (with the reason: a missing
  input, or the job's own refusal). A check that did not run is never shown as clear. Tie-out, books-bank and feed are blocking:
  the month is ready only when all three ran and are clear. Flux, anomalies, payouts and gross-to-net are advisory: they never block, and a
  ready month says how many advisory answers there are to look at. The same files give the same bytes. Example in `examples/close/`.

- **`quarter proofs tie-out BOOKS... --trial-balance TB [--opening TB]`**: does the ledger tie to the trial balance?
  Each account's ledger total against its trial balance line: `tied`, `explained` (every cent of the difference has a
  reason, each citing its rows) or `differs` (the unexplained amount is shown, never rounded and never netted against
  another account). Reasons: ledger lines dated after the trial balance's day, and an entry posted twice whose extra
  copies add up to exactly what is left. Two accounts off by equal and opposite amounts are named to each other, as a
  pointer only. `--opening` carries in a starting trial balance for a ledger that does not begin at zero. Needs
  Quarter Ingest 0.3.5 for the trial balance and the row numbers. Example in `examples/tie-out/`.

- **Reads through Quarter Ingest v0.3.5** (was v0.3.4; same contract and schema hash), which reads a trial balance as
  records and gives every ledger line the row it came from.

- **`quarter proofs feed BOOKS.csv BANK... --account NAME [--days N] [--gap N]`**: did the bank feed drop out, or post
  entries twice? `gap` is a stretch of at least `--gap` business days (default 3) with no books line of the account
  while the bank shows lines nobody booked, one answer per stretch with the money in and out kept apart and every bank
  line cited. `duplicate` is two books lines of one amount within `--days` business days where the bank shows the
  amount fewer times, one answer per pair. Every other line books-bank leaves unmatched is listed as `books_only` or
  `bank_only`, so each unmatched line is in exactly one answer. Example in `examples/feed/`.

- **A trial balance is refused by the ledger jobs.** `flux`, `anomalies` and `books-bank` take general ledger exports.
  Given a trial balance (which a later Quarter Ingest reads as `trial_balance_line` records), each now refuses the file
  by name instead of reading past its lines.

- **`quarter proofs flux ... [--top N]`**: which accounts moved most? After the flagged accounts, flux now ranks the
  top movers (default 5, `--top 0` for none) by the size of their change, flagged or not, each with its share of all
  movement in its currency (in basis points, rounded down) and the largest entries of both months. The ranking is also
  written as `movers.csv`. Ties rank by account name, so the same books give the same bytes every run.

- **`quarter proofs anomalies BOOKS... [--days] [--round] [--rare] [--rare-min] [--limit]`**: which ledger entries would an
  auditor ask about? `duplicate` (the same amount to the same account from two entries within 3 days, every line
  compared), `under_limit` (within 2% below an approval limit), `rare_account` (opt-in, lines to an account the ledger
  barely uses), `weekend`, and last `round` (whole thousands of at least 1,000, a weak signal on its own). One answer per
  entry or pair, citing it; nothing is called wrong. Example in
  `examples/anomalies/`.

## 0.3.9 (2026-12-05)

- **Reads through Quarter Ingest v0.3.4** (was v0.3.3; same contract and schema hash), which also reads Excel workbooks
  (.xlsx) row for row, so every job takes a statement or ledger saved from Excel and cites its Excel rows.

- **`quarter proofs flux BOOKS... [--month] [--against] [--pct] [--min]`**: what changed in the books this month?
  Each account's net activity in one month against another (flux analysis), from general ledger exports Quarter Ingest
  reads. An account is `up`, `down`, `new` or `stopped` when the change passes both thresholds (default 10% and 500 in
  major units), `flipped` when its activity changed sign by at least the amount threshold (+5,000 then -5,000), else
  `steady`. Each flagged account cites its ledger entries, largest first. Several exports can be
  given; a line in two of them counts once. A month with no lines is refused, never read as zero. Example in
  `examples/flux/`.

## 0.3.8 (2026-12-05)

**Fixed: wrong spend answers on some card files in 0.3.5 to 0.3.7.** A card export that writes purchases as positive
amounts with a `Type` column of Sale and Return (common on card issuers' CSV downloads) was read with every purchase
as money in. On such a file, `spend` in 0.3.5, 0.3.6 and 0.3.7 counted the purchases as money in, not as spending, so
its category totals were wrong. Any other job given such a file (books-bank, say) saw the same flipped direction. If
you ran one on a file like that, run it again with 0.3.8. Bank files, signed card files, debit and credit columns and
OFX were read correctly and their answers do not change. 0.3.8 reads through Quarter Ingest v0.3.3, which takes each
line's direction from that `Type` column.

- **recurring**: every answer has a `direction`, `in` for a positive signed amount (pay, a refund) or `out` (a
  charge, a fee), in answers.jsonl and as a new answers.csv column after `currency`. `amount_minor` stays the size.
  Pay in and subscriptions out can now be told apart and totalled separately.
- **Reads through Quarter Ingest v0.3.3** (was v0.3.2; same contract and schema hash). v0.3.3 reads a card export that
  writes purchases positive (a `Type` column of Sale and Return) as money out, so spend and recurring no longer count
  such card purchases as money in. A real-reader test reads `fixtures/personal/avery/card-positive.csv` and checks a
  recurring card charge is `out`; it fails on v0.3.2.

## 0.3.7 (2026-12-05)

- **`quarter proofs journal RECON.csv [PAYOUTS.csv] [--account KEY=NAME]...`**: journal entries for your books from
  payouts proved gross to net. One balanced entry per payout that ties (payout to the bank; sales, refunds, disputes,
  processor fees and adjustments to their own accounts), written as debit and credit lines in major units ready to
  import; payouts that are off or not proved are listed with the reason, never forced to balance. Example in
  `examples/journal/` (the gross-to-net fixtures).
- **`quarter proofs ap FILE... [--days N]`**: did we pay a vendor twice, or pay into a new bank account? Reads the bill
  payments in the bank's payment files (NACHA) and answers each once: `bank_changed` (a vendor paid into an account it
  was never paid into before, by account fingerprint), `duplicate` (the same vendor and amount again within N days,
  default 14) or `paid`, citing the lines. Example in `examples/ap/` (two made-up weekly files).
- **`quarter proofs books-bank BOOKS.csv BANK... --account NAME [--days N]`**: do the books agree with the bank? The
  bank account's lines in a general ledger export (read by Quarter Ingest as books) against that account's statements,
  one to one by signed amount within N business days (default 3). Answers are `matched`, `books_only` (a deposit that
  never arrived, a check that never cleared, or one booked at another amount) and `bank_only` (a fee or charge nobody
  booked), each citing the ledger entry and the bank line. Without `--account` the refusal lists every account in the
  ledger. Example in `examples/books-bank/` (made-up ledger and statement).

## 0.3.6 (2026-12-05)

- The default `fees.toml` now loads from inside a zipapp. `quarter-watch.pyz` vendors the recurring check, and its
  personal-finance monitor crashed opening the file beside the module. Found verifying the Watch 0.3.3 draft.
- A missing default `fees.toml` is now an error that names the package, never zero fee rules found in silence.

## 0.3.5 (2026-12-04)

- **`quarter proofs spend FILE... --rules RULES.toml [--month YYYY-MM]`**: where did the money go in a month? Money out
  is totalled by the category your own rules file names (same small format as `fees.toml`: `[[rule]]` with `name` and
  `contains`; the first match wins), each total citing every line it rests on, with its share of the month and the same
  category in the month before. A line no rule matches is listed as `unmatched`, never guessed: there is no model and no
  built-in category list. Money in is totalled apart; each currency apart; overlapping statements counted once. Writes
  `answers.csv` and `answers.jsonl`; exit 0, 1 when a line is unmatched, 2 on a refused file or a bad `--month`.
  Example in `examples/spend/`. The overlap dedupe is now one shared `recurring.dedupe()` (no behaviour change).

## 0.3.4 (2026-12-04)

- **Fix: `recurring` no longer merges two real same-day charges inside one statement.** The overlap dedupe merged any two
  lines with the same date, amount and description, so two identical charges on one statement (two coffees, or a
  genuine double charge) became one and the duplicate check never saw them. It is now a multiset across files: each key
  keeps as many lines as the file holding the most of them, so overlapping downloads still collapse and the same file
  passed twice still answers as once (found in Engineering-PM's review).

## 0.3.3 (2026-12-04)

- **`quarter proofs payouts` refuses a file that is not a Payouts report.** If any row's id is not a payout id
  (`po_...`), the whole file is refused before any answer, naming the file and the first offending line:
  `payouts.csv line 2: id 'ch_A' is not a payout id (po_...); this looks like a charges or balance export: download
  the Payouts report` (exit `2`). This closes the gap where a charges export (`ch_...`) or balance export (`txn_...`)
  read as payouts made every row come back `missing` (false alerts). A file whose rows are all `po_...` answers as
  before; a mixed file is refused as a whole and never part-answered.
- **`quarter proofs recurring FILE... [--out DIR] [--fees FILE] [--json]`** reads one or more bank or card statements
  through `quarter-ingest` and answers what recurs, one row each: `recurring` (same payee at a regular weekly,
  monthly, quarterly or yearly gap, with a typical amount, last seen and next expected; 3 hits, or 2 for yearly),
  `price_rise` (a recurring payee whose amount only rose, with the old and new lines and the change), `variable` (a
  recurring payee whose amount swings more than 20%, never called a rise), `new_recurring` (a steady payee first seen
  in the last cycle), `duplicate` (same payee and amount in the same direction within 3 days, both lines listed; a charge and its refund are never a duplicate), and `fee` (a line matching
  a rule in the shipped `python/quarter/nickel/fees.toml`, which `--fees` can replace). Every answer cites the file
  and line of every transaction it rests on; payees are matched by a documented, model-free normaliser (strips store
  numbers, card suffixes, dates and reference digits); overlapping statement lines (same date, amount and raw
  description) are counted once and the merge count is reported. Writes `answers.csv` and `answers.jsonl`; `--json`
  prints the full result. No payload text is invented and nothing leaves the machine. Exit 0 when nothing needs a
  look, 1 on a price rise, duplicate or fee, 2 when a file is refused (quoting the reader's reason). Standard library
  only, Python 3.9+. Example in `examples/recurring/`. Also detects a **refund** (an opposite-sign line for a
  recurring payee, kept out of price-rise and new-payee) and recognises a **biweekly** cadence (for example a
  payroll credit).
- **Simulated personal statements fixture.** `fixtures/personal/simulate_personal.py` generates twelve months of
  made-up bank and card statements for four invented people, in several layouts (signed CSV, debit/credit CSV, card
  positive CSV, OFX) plus two overlapping card downloads, each with an `answers.json` answer key. One person
  (`fixtures/personal/avery/`) is checked in, and `python/tests/test_recurring_sim.py` scores `recurring` against its
  key through the real `quarter-ingest` binary (skipped when `QUARTER_INGEST_BIN` is unset). Everything is invented;
  no real data.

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
