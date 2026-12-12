"""Groww Contract Note Automation package.

Fetches Groww stock Contract Note emails via IMAP, decrypts PAN-protected PDFs
strictly in memory, applies 3-layer PII scrubbing, and uploads anonymized text
files to Google Drive via a Google Apps Script webhook.
"""

__all__ = [
    "config",
    "imap_client",
    "pdf_extractor",
    "pii_scrubber",
    "drive_uploader",
]
