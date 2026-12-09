# Statement-chain fixtures for `proofs cash` (synthetic, invented names)

Four scenarios for Example Cash Co., one account (Operating Checking, bank account number 7730012345), opening 5,000.00 USD. Answer keys use the cash format; they come from the scenario definition in `make.py` and the chain rules in `../SPEC.md`, checked by hand below, never from Proofs. Every key row has 7 fields. All files read in Quarter Ingest 0.3.5 with no problems (checked on the Mac, 2026-12-09); the week-1 test pins the read with the pinned Ingest.

Layouts: BAI2 (one file per day: 01, 02 with the day as the as-of date, 03 with type codes 010 opening and 015 closing, 16 entries with 165 credit and 475 debit, 49, 98, 99; control totals and record counts as BAI2 version 2 sets them, the layout of Ingest's fixtures/bankfiles/operating.bai). camt.053.001.08 (FrToDt coverage, OPBD and CLBD balances, booked entries, the layout of Ingest's fixtures/bankfiles/operating.camt053.xml). Books: the QuickBooks Online general ledger CSV of the cash fixtures.

Commands (all with `--account "Operating Checking" --map map.csv --classify classify.toml --opening 5000.00`, with `--bank bank/*`):
- s6: `--from 2026-11 --to 2026-11`
- s7 and s7b: `--from 2026-11 --to 2027-01`
- s8: `--from 2026-10 --to 2026-10`
- s9: `--from 2026-11 --to 2026-12`

## s6-daily-bai2: ties

30 daily files for November 2026, weekends included with no entries. Entries: +1,200.00 (3 Nov), -500.00 (10 Nov), +800.00 (18 Nov), -150.00 (24 Nov). Each file opens at the previous close. 5,000.00 + 2,000.00 - 650.00 = 6,350.00, the 30 November closing: ties.

## s7-gaps: weekdays only, November 2026 to January 2027

- November: no file on the 9 weekend days (listed in the note); each Monday opens at the Friday close, so the chain holds. 6,350.00 as in s6: ties.
- December: +1,500.00 (3 Dec), -500.00 (10 Dec). The 14 December file opens 40.00 below the 11 December close. Lines give 6,350.00 + 1,500.00 - 500.00 = 7,350.00; the 31 December closing is 7,310.00: differs by +40.00.
- January 2027: files run to Friday 29 January and the data ends; no statement covers 30 and 31 January, so the month's closing cannot be shown: every measure `not proved`, the end edge named. (The 2 to 3 January weekend is not a problem: 4 January opens at the 1 January close.)

## s7b-feb-continues: as s7, plus Monday 1 February 2027

One more file, 1 February 2027, opening at the Friday 29 January close (7,810.00), run with `--to 2027-01`. January's end edge passes across the weekend by the same rule as the 2 to 3 January weekend: 7,310.00 + 1,000.00 - 500.00 = 7,810.00, the 29 January closing, confirmed by the 1 February opening: ties. The February file has no entries; only its opening balance is used.

## s8-chain-break: every day of October 2026

Entries +900.00 (5 Oct), -500.00 (14 Oct), -75.00 (22 Oct). The 16 October file opens 25.00 above the 15 October close. Lines give 5,000.00 + 900.00 - 575.00 = 5,325.00; the 31 October closing is 5,350.00: differs by -25.00.

## s9-month-edge: weekly camt.053, November and December 2026

Nine statements; one covers 28 November to 4 December. November: 5,000.00 + 1,200.00 - 500.00 + 800.00 (29 Nov, inside the edge statement) = 6,500.00, which is the edge statement's opening (5,700.00) plus its November entries (800.00): `computed`, no stated balance at 30 November. December opens at that computed 6,500.00: + 1,300.00 - 150.00 (2 Dec) - 500.00 (28 Dec) = 7,150.00, equal to the last statement's CLBD, but `computed` because its opening is computed.
