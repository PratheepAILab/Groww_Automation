# Daily AI Parsing & Google Sheet Update (Step 4)

This document defines the daily scheduled AI task that reads newly uploaded, PII-scrubbed `.txt` files from the **`Groww_Sanitized`** Google Drive folder and appends verified Buy/Sell equity trades into the **`Groww Trade Tracker`** Google Sheet.

## Target Resources

- **Google Drive Source Folder**: `Groww_Sanitized`
- **Google Sheet**: [Groww Trade Tracker](https://docs.google.com/spreadsheets/d/1QKRMlq1r9lqnpR6o-i6hXJdNaI-mKI-nilrrquQ1TWE/edit)
- **Spreadsheet ID**: `1QKRMlq1r9lqnpR6o-i6hXJdNaI-mKI-nilrrquQ1TWE`
- **Recommended Schedule**: Daily at **7:00 AM IST** (`Asia/Kolkata`) — runs after the 11:30 PM IST GitHub Actions sync.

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
| F | `Notes` | Any rounding variance or discrepancy details |

---

## Copy-Paste Scheduled Task Prompt

Use the prompt below when creating your daily **7:00 AM IST** scheduled task (e.g., in Gemini Scheduled Actions or via `/schedule` once Google Drive + Google Sheets are connected):

```text
Daily Groww Contract Note Parser (7:00 AM IST):

1. Open Google Sheet "Groww Trade Tracker" (ID: 1QKRMlq1r9lqnpR6o-i6hXJdNaI-mKI-nilrrquQ1TWE) and read all existing filenames from column A of the `_Processed_Files` tab.
2. List all `.txt` files inside the Google Drive folder named `Groww_Sanitized`.
3. Filter to only NEW files whose exact filename does not yet appear in `_Processed_Files`, sorted chronologically by filename. If there are no new files, reply briefly that everything is up to date and stop.
4. For each new `.txt` file:
   a. Read the sanitized contract note text carefully. Note that all PII has already been replaced with `[REDACTED]`.
   b. Extract every equity Buy and Sell trade grouped by (Company Name, Order Type):
      - `Date`: Trade date in `YYYY-MM-DD`.
      - `Order Type`: strictly `Buy` or `Sell`.
      - `Company Name`: clean company/security name (strip redundant ISIN suffixes if already clear).
      - `Number of Shares`: integer share quantity.
      - `Share Price`: Weighted Average Price (WAP) per share.
      - `Brokerage Cost`: brokerage for that trade (if only shown as a contract-note total, allocate proportionally by trade value `Shares * Share Price`).
      - `Total Tax`: combined statutory levies (`STT + Exchange Transaction Charges + SEBI Turnover Fees + Stamp Duty + IPFT + CGST + SGST + IGST`).
        * Multi-stock allocation rule: When statutory taxes are listed as a combined summary at the bottom of the Contract Note across multiple stocks:
          - Allocate Buy-only Stamp Duty across Buy rows proportionally by Buy trade value (`Shares * Share Price`) when distinguishable.
          - Allocate all other combined statutory levies proportionally by trade value (`Shares * Share Price`) across all trades so that the sum of row-level `Total Tax` equals the Contract Note's total statutory taxes (within ±₹0.05 rounding).
      - `Total Paid`: positive net amount:
        * For `Buy`: `(Number of Shares * Share Price) + Brokerage Cost + Total Tax` (net debited).
        * For `Sell`: `(Number of Shares * Share Price) - Brokerage Cost - Total Tax` (net credited).
   c. Arithmetic Validation:
      - Check each Buy row: `abs((Number of Shares * Share Price + Brokerage Cost + Total Tax) - Total Paid) <= 0.50`.
      - Check each Sell row: `abs((Number of Shares * Share Price - Brokerage Cost - Total Tax) - Total Paid) <= 0.50`.
      - Check Contract Note net total: `sum(Sell Total Paid) - sum(Buy Total Paid)` matches the Contract Note's `Net amount receivable by Client / (payable by Client)` within ±₹1.00.
      - If all checks pass, mark `Math Check = PASS`. If there is any variance > ₹1.00, DO NOT guess—mark `Math Check = WARNING`, explain the exact discrepancy in `Notes`, and flag it clearly in your summary to the user.
   d. Append the verified trade rows to the `Trades` tab (columns A–H) and append one audit row to `_Processed_Files` (columns A–F).
5. Send a concise summary to the user listing the newly processed filenames, trades added, and any `WARNING` flags requiring review.
```
