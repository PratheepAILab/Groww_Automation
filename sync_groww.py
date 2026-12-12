#!/usr/bin/env python3
"""Sync Groww stock Contract Notes from Gmail to Google Drive (Zero-PII).

Usage:
    python sync_groww.py --mode daily --lookback-days 7
    python sync_groww.py --mode backfill
    python sync_groww.py --mode daily --lookback-days 30 --dry-run
"""

from __future__ import annotations

import argparse
import logging
import sys
from dataclasses import dataclass
from typing import Sequence

from groww_automation.config import ConfigError, SyncConfig
from groww_automation.drive_uploader import AppsScriptDriveUploader, DriveUploadError
from groww_automation.imap_client import GmailContractNoteClient, IMAPFetchError
from groww_automation.pdf_extractor import (
    DecryptionError,
    PDFExtractionError,
    decrypt_and_extract_text,
)
from groww_automation.pii_scrubber import PIILeakDetectedError, PIIScrubber

logger = logging.getLogger("sync_groww")


@dataclass
class SyncStats:
    """Aggregate counters for a sync execution (contains zero PII)."""

    discovered: int = 0
    skipped_existing: int = 0
    uploaded: int = 0
    skipped_remote_duplicate: int = 0
    dry_run_scrubbed: int = 0
    failed: int = 0


def format_sanitized_document(
    *,
    trade_date: str,
    output_filename: str,
    scrubbed_body: str,
) -> str:
    """Prepend a minimal PII-free metadata header to the scrubbed contract note."""
    header = (
        "SOURCE: Groww Stock Contract Note (Sanitized)\n"
        f"TRADE_DATE: {trade_date}\n"
        f"SANITIZED_FILE: {output_filename}\n"
        "============================================================\n\n"
    )
    return header + scrubbed_body


def run_sync(
    config: SyncConfig,
    *,
    mode: str = "daily",
    lookback_days: int = 7,
    dry_run: bool = False,
    imap_client_cls=GmailContractNoteClient,
    uploader: AppsScriptDriveUploader | None = None,
) -> SyncStats:
    """Execute the end-to-end IMAP -> Decrypt -> Scrub -> Upload pipeline."""
    effective_lookback = 0 if mode == "backfill" else max(0, lookback_days)
    stats = SyncStats()

    scrubber = PIIScrubber(
        pan=config.groww_pdf_pan,
        gmail_address=config.gmail_address,
        redact_values=config.redact_values,
    )
    if scrubber.skipped_short_token_count:
        logger.warning(
            "Skipped %d REDACT_VALUES token(s) shorter than 4 characters to avoid "
            "corrupting numeric trade data.",
            scrubber.skipped_short_token_count,
        )

    active_uploader = uploader
    existing_filenames: set[str] = set()
    if not dry_run:
        if active_uploader is None:
            active_uploader = AppsScriptDriveUploader(
                webhook_url=config.drive_webhook_url,
                webhook_secret=config.webhook_secret,
            )
        logger.info("Fetching existing sanitized file list from Google Drive...")
        existing_filenames = active_uploader.list_existing_files()
        logger.info(
            "Found %d existing sanitized file(s) in Groww_Sanitized.",
            len(existing_filenames),
        )
    else:
        logger.info("Dry-run enabled: skipping Google Drive list and upload steps.")

    logger.info(
        "Connecting to Gmail label '%s' (mode=%s, lookback_days=%s)...",
        config.gmail_label,
        mode,
        "all" if effective_lookback == 0 else effective_lookback,
    )
    with imap_client_cls(config) as imap_client:
        attachments, skipped_existing = imap_client.fetch_contract_notes(
            lookback_days=effective_lookback,
            existing_filenames=existing_filenames,
        )

    stats.skipped_existing = skipped_existing
    stats.discovered = len(attachments)
    logger.info(
        "Discovered %d unprocessed contract note(s) (%d already synced).",
        stats.discovered,
        stats.skipped_existing,
    )

    for attachment in attachments:
        try:
            raw_text = decrypt_and_extract_text(
                attachment.pdf_bytes, config.groww_pdf_pan
            )
            scrub_result = scrubber.scrub(raw_text)
            final_text = format_sanitized_document(
                trade_date=attachment.trade_date,
                output_filename=attachment.output_filename,
                scrubbed_body=scrub_result.text,
            )

            if dry_run:
                stats.dry_run_scrubbed += 1
                logger.info(
                    "[DRY-RUN] %s | chars=%d | redactions=%d (exact=%d, label=%d, pattern=%d)",
                    attachment.output_filename,
                    len(final_text),
                    scrub_result.total_replacements,
                    scrub_result.exact_replacements,
                    scrub_result.label_replacements,
                    scrub_result.pattern_replacements,
                )
            else:
                assert active_uploader is not None
                result = active_uploader.upload_text_file(
                    attachment.output_filename, final_text
                )
                if result.status == "created":
                    stats.uploaded += 1
                    logger.info(
                        "Uploaded %s | redactions=%d",
                        attachment.output_filename,
                        scrub_result.total_replacements,
                    )
                else:
                    stats.skipped_remote_duplicate += 1
                    logger.info(
                        "Skipped remote duplicate %s", attachment.output_filename
                    )
        except (
            DecryptionError,
            PDFExtractionError,
            PIILeakDetectedError,
            DriveUploadError,
        ) as exc:
            stats.failed += 1
            logger.error("Failed processing %s: %s", attachment.output_filename, exc)
        except Exception as exc:
            stats.failed += 1
            logger.error(
                "Unexpected failure processing %s (%s)",
                attachment.output_filename,
                type(exc).__name__,
            )

    logger.info(
        "Sync complete | discovered=%d | skipped_existing=%d | uploaded=%d | "
        "skipped_remote_dup=%d | dry_run_ok=%d | failed=%d",
        stats.discovered,
        stats.skipped_existing,
        stats.uploaded,
        stats.skipped_remote_duplicate,
        stats.dry_run_scrubbed,
        stats.failed,
    )
    return stats


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments."""
    parser = argparse.ArgumentParser(
        description="Fetch, decrypt in memory, PII-scrub, and upload Groww Contract Notes."
    )
    parser.add_argument(
        "--mode",
        choices=("daily", "backfill"),
        default="daily",
        help="Sync mode: 'daily' uses --lookback-days; 'backfill' scans all matching emails.",
    )
    parser.add_argument(
        "--lookback-days",
        type=int,
        default=7,
        help="Rolling lookback window in days when --mode=daily (default: 7).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Fetch, decrypt, and scrub without uploading to Google Drive.",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    args = parse_args(argv)

    try:
        config = SyncConfig.from_env(dry_run=args.dry_run)
    except ConfigError as exc:
        logger.error("Configuration error: %s", exc)
        return 2

    try:
        stats = run_sync(
            config,
            mode=args.mode,
            lookback_days=args.lookback_days,
            dry_run=args.dry_run,
        )
    except (IMAPFetchError, DriveUploadError) as exc:
        logger.error("Fatal sync error: %s", exc)
        return 1

    return 1 if stats.failed > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
