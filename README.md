# Groww Contract Note Automation

Automated, privacy-first pipeline that fetches daily and historical Groww stock Contract Note emails from Gmail, decrypts PAN-protected PDFs **strictly in memory**, scrubs all PII via a 3-layer defense-in-depth sanitizer, and uploads clean `.txt` files to Google Drive (`Groww_Sanitized`) for daily AI parsing into the **Groww Trade Tracker** Google Sheet.

## Privacy Architecture (Zero-PAN / Zero-PII to AI)

- **In-memory decryption only**: PDFs are decrypted with `pypdf` + `cryptography` into `io.BytesIO` RAM streams and extracted with `pdfplumber`—never written to disk.
- **PII-free filenames**: Original attachment filenames (`CN_<UCC>_DD-MM-YYYY.pdf`) are discarded; Drive uploads use deterministic normalized names (`Groww_CN_YYYY-MM-DD_<6hex>.txt`).
- **3-layer PII scrubbing**:
  1. **Exact-value + client-header redaction**: Replaces `GROWW_PDF_PAN`, `GMAIL_ADDRESS`, and every value in `REDACT_VALUES` (whitespace-tolerant for multi-line wrapped addresses), plus structured client-header fields (`PAN of Client`, `UCC`, `Client Code`, `BO ID`, `DP ID`, `Bank A/c`, `Mobile`, `Email`).
  2. **Pattern regex safety net**: Redacts PANs, 16-digit Demat/BO IDs, NSDL DP IDs, emails, Indian mobile numbers, and bank IFSC codes.
  3. **Fail-closed leak guard**: Aborts upload immediately if any configured secret or PAN pattern survives scrubbing.
- **Secret-free logs**: Passwords, PANs, webhook secrets, and raw document contents are never printed to stdout/stderr.

---

## Repository Structure

| File | Purpose |
|---|---|
| `sync_groww.py` | CLI orchestrator (`--mode daily\|backfill`, `--lookback-days`, `--dry-run`) |
| `groww_automation/config.py` | Environment & secret loader with masked `repr` |
| `groww_automation/imap_client.py` | Read-only Gmail IMAP client with header-level deduplication |
| `groww_automation/pdf_extractor.py` | In-memory AES/RC4 decryption + layout/table extraction |
| `groww_automation/pii_scrubber.py` | 3-layer PII scrubber & fail-closed verification |
| `groww_automation/drive_uploader.py` | Google Apps Script Web App webhook client with retries |
| `apps_script_webhook.gs` | Lightweight Google Apps Script Web App (`list` + idempotent `upload`) |
| `.github/workflows/sync_groww.yml` | Daily schedule (`11:30 PM IST`, Mon–Sat) + manual backfill/dry-run |
| `.github/workflows/ci.yml` | Automated `pytest` CI workflow |
| `docs/gemini_scheduled_task.md` | Step 4 AI parser prompt & Google Sheet schema |
| `tests/` | Offline `pytest` suite using synthetic PAN-encrypted PDFs |

---

## One-Time Setup Guide

### 1. Gmail Label & App Password
1. In Gmail, create a label named **`Groww`** and a filter matching `from:(noreply@groww.in) subject:("Report: Contract Note")` that applies label **`Groww`**.
2. Enable IMAP in Gmail Settings → *Forwarding and POP/IMAP*.
3. Ensure 2-Step Verification is enabled on your Google Account, then generate a **Gmail App Password** (16 characters).

### 2. Deploy Google Apps Script Webhook
1. Open [script.google.com](https://script.google.com) → **New project**.
2. Copy the contents of [`apps_script_webhook.gs`](apps_script_webhook.gs) into `Code.gs` and save.
3. Open **Project Settings → Script Properties** and add:
   - `WEBHOOK_SECRET`: A strong random string (e.g., `openssl rand -hex 32`).
   - `DRIVE_FOLDER_ID` *(optional)*: Existing Drive folder ID; if omitted, the script automatically finds or creates `Groww_Sanitized` in My Drive root.
4. Click **Deploy → New deployment → Web app**:
   - **Execute as**: `Me`
   - **Who has access**: `Anyone`
5. Authorize Drive access and copy the Web App URL ending in `/exec`.

### 3. Configure GitHub Repository Secrets
In your GitHub repository → **Settings → Secrets and variables → Actions**, add:

| Secret | Value |
|---|---|
| `GMAIL_ADDRESS` | Your Gmail address |
| `GMAIL_APP_PASSWORD` | 16-character Gmail App Password |
| `GROWW_PDF_PAN` | Your uppercase 10-character PAN (PDF password) |
| `REDACT_VALUES` | Comma- or newline-separated personal strings to redact: full name, UCC/Client Code, DP/BO ID, address lines, bank account digits |
| `DRIVE_WEBHOOK_URL` | Deployed Apps Script Web App URL (`https://script.google.com/macros/s/.../exec`) |
| `WEBHOOK_SECRET` | Same random secret configured in Apps Script Properties |

### 4. Verify & Run Initial Backfill
1. Go to GitHub **Actions → Sync Groww Contract Notes → Run workflow**:
   - First run: `mode = daily`, `lookback_days = 30`, `dry_run = true`. Confirm emails are found, PDFs decrypt cleanly, and zero PII appears in logs.
   - Second run: `mode = daily`, `lookback_days = 7`, `dry_run = false`. Open one generated `.txt` file in Drive's `Groww_Sanitized` folder to visually verify zero PII remains.
   - Historical backfill: `mode = backfill`, `dry_run = false`.
2. Daily automated sync runs at **11:30 PM IST** (`18:00 UTC`) Monday–Saturday with a 7-day rolling lookback and automatic deduplication.

### 5. Set Up Daily AI Parsing, Yearly Sheets, Month-End Cleanup & Mobile Alerts (Step 4)
Follow [`docs/gemini_scheduled_task.md`](docs/gemini_scheduled_task.md) to run the daily **7:00 AM IST** AI task. Trades are routed by their **Trade Date year** into `Groww Trade Tracker_YYYY` sheets stored inside the [Groww Trade Trackers](https://drive.google.com/drive/folders/17TMkZOfafwVCb2CMHkIhTlydXz2rD6Ik) Drive folder (starting with [Groww Trade Tracker_2026](https://docs.google.com/spreadsheets/d/1QKRMlq1r9lqnpR6o-i6hXJdNaI-mKI-nilrrquQ1TWE/edit); `Groww Trade Tracker_2027` and future years are auto-created and formatted automatically on the first trade of each new year). On the last day of every month (IST), the scheduled task moves all confirmed `PASS` `.txt` files in `Groww_Sanitized` to Drive Trash and logs their names in `_synced_archive.json` so `apps_script_webhook.gs` never re-uploads them. Whenever new trades are added, a `WARNING` occurs, a new yearly sheet is created, or month-end cleanup runs, a mobile-friendly HTML summary email is sent via Gmail (completely quiet on non-trading days).

---

## Local Development & Testing

```bash
pip install -r requirements-dev.txt
pytest -v
```
