# Daily AI Parsing & Google Sheet Update (Step 4)

This document defines the daily scheduled AI task that reads newly uploaded, PII-scrubbed `.txt` files from the **`Groww_Sanitized`** Google Drive folder and appends verified Buy/Sell equity trades into the **`Groww Trade Tracker`** Google Sheet.

## Target Resources

- **Google Drive Source Folder**: `Groww_Sanitized` (Folder ID: `19EZsJ0nufsnnUD4qm72bkoJfo3XtUSTC`)
- **Yearly Trackers Drive Folder**: [Groww Trade Trackers](https://drive.google.com/drive/folders/17TMkZOfafwVCb2CMHkIhTlydXz2rD6Ik) (Folder ID: `17TMkZOfafwVCb2CMHkIhTlydXz2rD6Ik`)
- **Sheet Naming Convention**: `Groww Trade Tracker_YYYY` (routed by each Contract Note's **Trade Date year**, auto-created & formatted on the first trade of every new year):
  - 2026: [Groww Trade Tracker_2026](https://docs.google.com/spreadsheets/d/1QKRMlq1r9lqnpR6o-i6hXJdNaI-mKI-nilrrquQ1TWE/edit) (`1QKRMlq1r9lqnpR6o-i6hXJdNaI-mKI-nilrrquQ1TWE`)
  - 2027+: Auto-created as `Groww Trade Tracker_2027`, etc., inside `Groww Trade Trackers`
- **Schedule**: Daily at **7:00 AM IST** (`Asia/Kolkata`) — runs after the 11:30 PM IST GitHub Actions sync, routes each note to its Trade Date year's sheet, and cleans up confirmed `PASS` `.txt` files from Drive on the last day of every month.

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
Daily Groww Contract Note Parser (Yearly Sheets) & Month-End Cleanup (7:00 AM IST):

1. List all `Groww Trade Tracker_YYYY` spreadsheets inside Google Drive folder `Groww Trade Trackers` (ID: 17TMkZOfafwVCb2CMHkIhTlydXz2rD6Ik).
2. List all `.txt` files inside Google Drive folder `Groww_Sanitized` (ID: 19EZsJ0nufsnnUD4qm72bkoJfo3XtUSTC), sorted chronologically.
3. Route each `.txt` file by its Trade Date year `YYYY` (from `Groww_CN_YYYY-MM-DD_*.txt`, not today's clock year) to `Groww Trade Tracker_YYYY`.
   - If `Groww Trade Tracker_YYYY` does not yet exist in `Groww Trade Trackers`, create it, move it into `17TMkZOfafwVCb2CMHkIhTlydXz2rD6Ik`, and configure it identically to `Groww Trade Tracker_2026` (`Asia/Kolkata` timezone, `Trades` 8-col header + frozen row + `Buy`/`Sell` validation + `yyyy-mm-dd` & `₹#,##0.00` formats + conditional highlighting, and `_Processed_Files` 6-col tab).
4. For each year's sheet, read `_Processed_Files` column A and filter to only NEW `.txt` files not yet recorded.
5. For each NEW `.txt` file:
   a. Read the sanitized contract note text (all PII is already `[REDACTED]`).
   b. Extract every equity Buy and Sell trade grouped by (Company Name, Order Type):
      - `Date`: `YYYY-MM-DD`
      - `Order Type`: strictly `Buy` or `Sell`
      - `Company Name`: clean company/security name
      - `Number of Shares`: integer share quantity
      - `Share Price`: Weighted Average Price (WAP) per share
      - `Brokerage Cost`: brokerage for that trade (or allocated proportionally by turnover if only shown as a contract-note total)
      - `Total Tax`: combined statutory levies (`STT + Exchange Transaction Charges + SEBI Turnover Fees + Stamp Duty + IPFT + CGST + SGST + IGST + UTT`), allocating Buy-only Stamp Duty across Buy rows by Buy turnover when distinguishable and all other combined levies proportionally by turnover across all trades.
      - `Total Paid`: positive net amount — Buy `(Qty * WAP + Brokerage + Total Tax)`, Sell `(Qty * WAP - Brokerage - Total Tax)`.
   c. Arithmetic Validation:
      - Per-row check within ±₹0.50; aggregate `sum(Sell Total Paid) - sum(Buy Total Paid)` matches Contract Note `Net Amount Receivable / Payable By Client` within ±₹1.00.
      - Mark `Math Check = PASS` if verified, or `WARNING` with exact discrepancy details in `Notes` (never guess).
   d. Append verified rows to `Trades` (A–H) and one audit row to `_Processed_Files` (A–F) in that year's `Groww Trade Tracker_YYYY` sheet.
6. Month-End Drive Cleanup (last day of every month in Asia/Kolkata IST):
   a. Collect all filenames with `Math Check == PASS` across ALL `Groww Trade Tracker_YYYY` sheets in `Groww Trade Trackers`. Never delete `WARNING` or unprocessed files.
   b. Find all active `.txt` files in `Groww_Sanitized` matching that `PASS` set.
   c. If any match, merge them into `_synced_archive.json` inside `Groww_Sanitized` and move each matched `.txt` file to Google Drive Trash (`gdrive mutate trash`, never empty trash).
7. Conditional Gmail Mobile Notification:
   - ONLY when new trades are added, a `WARNING` occurs, a new yearly sheet is created, or month-end cleanup trashes files (silent on quiet days):
   - Send a clean mobile-friendly HTML summary email (inline CSS table + clickable link to `Groww Trade Tracker_YYYY`) via `gmail mutate send --html` to `pratheepnokia6@gmail.com`.
8. Send a concise chat summary listing any newly created yearly sheet, newly processed files, trades added, `WARNING` flags, trashed files, and email status.
```
