# Daily AI Parsing & Google Sheet Update (Step 4)

This document defines the daily scheduled AI task that reads newly uploaded, PII-scrubbed `.txt` files from the **`Groww_Sanitized`** Google Drive folder and appends verified Buy/Sell equity trades into the **`Groww Trade Tracker`** Google Sheet.

## Target Resources

- **Google Drive Source Folder**: `Groww_Sanitized` (Folder ID: `19EZsJ0nufsnnUD4qm72bkoJfo3XtUSTC`)
- **Google Sheet**: [Groww Trade Tracker](https://docs.google.com/spreadsheets/d/1QKRMlq1r9lqnpR6o-i6hXJdNaI-mKI-nilrrquQ1TWE/edit)
- **Spreadsheet ID**: `1QKRMlq1r9lqnpR6o-i6hXJdNaI-mKI-nilrrquQ1TWE`
- **Schedule**: Daily at **7:00 AM IST** (`Asia/Kolkata`) — runs after the 11:30 PM IST GitHub Actions sync, and cleans up processed `.txt` files from Drive on the last day of every month.

---

## Google Sheet Schema

### Tab 1: `Trades` (8 Columns)

| Col | Header | Format | Notes |
|---|---|---|---|
| A | `Date` | `YYYY-MM-DD` | Trade date from the Contract Note |
| B | `Order Type` | `Buy` or `Sell` | Strict dropdown validation |
| C | `Company Name` | Text | Clean security/company name |
| D | `Number of Shares` | Integer (`#,##0`) | Total quantity executed for that stock & side |
| E | `Share Price` | Currency (`₹#,##0.00`) | Weighted Average Price (WAP) per share |
| F | `Brokerage Cost` | Currency (`₹#,##0.00`) | Total brokerage for that trade |
| G | `Total Tax` | Currency (`₹#,##0.00`) | Combined statutory levies: STT + Exchange Txn Charges + SEBI Turnover Fee + Stamp Duty + IPFT + GST (CGST/SGST/IGST) |
| H | `Total Paid` | Currency (`₹#,##0.00`) | Positive net amount **debited** for Buy (`Qty * WAP + Brokerage + Total Tax`) or **credited** for Sell (`Qty * WAP - Brokerage - Total Tax`) |

### Tab 2: `_Processed_Files` (Idempotency & Audit Log)

| Col | Header | Purpose |
|---|---|---|
| A | `Filename` | Exact filename from `Groww_Sanitized` (e.g., `Groww_CN_2026-12-12_a1b2c3.txt`) |
| B | `Trade Date` | `YYYY-MM-DD` |
| C | `Trades Extracted` | Number of rows appended to `Trades` |
| D | `Math Check` | `PASS` or `WARNING` |
| E | `Processed At` | ISO-8601 timestamp (IST) |
| F | `Notes` | Any rounding variance, discrepancy details, or month-end cleanup date |

---

## Copy-Paste Scheduled Task Prompt

Use the prompt below for your daily **7:00 AM IST** scheduled task:

```text
Daily Groww Contract Note Parser & Month-End Cleanup (7:00 AM IST):

1. Open Google Sheet "Groww Trade Tracker" (ID: 1QKRMlq1r9lqnpR6o-i6hXJdNaI-mKI-nilrrquQ1TWE) and read all existing rows from the `_Processed_Files` tab (columns A–F).
2. List all `.txt` files inside the Google Drive folder `Groww_Sanitized` (ID: 19EZsJ0nufsnnUD4qm72bkoJfo3XtUSTC).
3. Filter to only NEW `.txt` files whose exact filename does not yet appear in `_Processed_Files` column A, sorted chronologically by filename.
4. For each new `.txt` file:
   a. Read the sanitized contract note text carefully. Note that all PII has already been replaced with `[REDACTED]`.
   b. Extract every equity Buy and Sell trade grouped by (Company Name, Order Type):
      - `Date`: Trade date in `YYYY-MM-DD`.
      - `Order Type`: strictly `Buy` or `Sell`.
      - `Company Name`: clean company/security name (strip redundant ISIN suffixes if already clear).
      - `Number of Shares`: integer share quantity.
      - `Share Price`: Weighted Average Price (WAP) per share.
      - `Brokerage Cost`: brokerage for that trade (if only shown as a contract-note total, allocate proportionally by trade value `Shares * Share Price`).
      - `Total Tax`: combined statutory levies (`STT + Exchange Transaction Charges + SEBI Turnover Fees + Stamp Duty + IPFT + CGST + SGST + IGST + UTT`).
        * Multi-stock allocation rule: When statutory taxes are listed as a combined summary at the bottom of the Contract Note across multiple stocks:
          - Allocate Buy-only Stamp Duty across Buy rows proportionally by Buy trade value (`Shares * Share Price`) when distinguishable.
          - Allocate all other combined statutory levies proportionally by trade value (`Shares * Share Price`) across all trades so that the sum of row-level `Total Tax` equals the Contract Note's total statutory taxes (within ±₹0.05 rounding).
      - `Total Paid`: positive net amount:
        * For `Buy`: `(Number of Shares * Share Price) + Brokerage Cost + Total Tax` (net debited).
        * For `Sell`: `(Number of Shares * Share Price) - Brokerage Cost - Total Tax` (net credited).
   c. Arithmetic Validation:
      - Check each Buy row: `abs((Number of Shares * Share Price + Brokerage Cost + Total Tax) - Total Paid) <= 0.50`.
      - Check each Sell row: `abs((Number of Shares * Share Price - Brokerage Cost - Total Tax) - Total Paid) <= 0.50`.
      - Check Contract Note net total: `sum(Sell Total Paid) - sum(Buy Total Paid)` matches the Contract Note's `Net Amount Receivable / Payable By Client` within ±₹1.00.
      - If all checks pass, mark `Math Check = PASS`. If there is any variance > ₹1.00, DO NOT guess—mark `Math Check = WARNING`, explain the exact discrepancy in `Notes`, and flag it clearly in your summary to the user.
   d. Append the verified trade rows to the `Trades` tab (columns A–H) and append one audit row to `_Processed_Files` (columns A–F).
5. Month-End Drive Cleanup (last day of every month in Asia/Kolkata IST, i.e. tomorrow is the 1st of the next month):
   a. Re-read `_Processed_Files` and collect every filename where `Math Check == PASS`. Never delete any file with `WARNING` or any file not yet recorded in `_Processed_Files`.
   b. Find all active `.txt` files in `Groww_Sanitized` matching that `PASS` set.
   c. If any match:
      - Update (or create) `_synced_archive.json` inside `Groww_Sanitized` as a sorted, deduplicated JSON array merging any existing archived filenames with the newly cleaned-up filenames (prevents `sync_groww.py` from re-uploading deleted notes during its 7-day rolling lookback or a future backfill).
      - Move each matched `.txt` file to Google Drive Trash (`gdrive mutate trash <FILE_ID>` — never empty trash).
6. Send a concise summary to the user listing newly processed filenames, trades added, any `WARNING` flags, and (on month-end) how many processed `.txt` files were trashed from `Groww_Sanitized`.
```
