"""Environment configuration and secret validation with redaction-safe repr."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field


class ConfigError(ValueError):
    """Raised when required environment configuration is missing or invalid."""


def parse_redact_values(raw: str | None) -> tuple[str, ...]:
    """Parse comma- or newline-separated sensitive values from REDACT_VALUES.

    Preserves multi-word phrases (such as full names or street addresses),
    strips surrounding whitespace, and deduplicates case-insensitively while
    retaining longest values first.
    """
    if not raw:
        return ()

    parts = re.split(r"[,;\r\n]+", raw)
    seen: set[str] = set()
    cleaned: list[str] = []
    for part in parts:
        token = " ".join(part.strip().split())
        if not token:
            continue
        key = token.lower()
        if key not in seen:
            seen.add(key)
            cleaned.append(token)

    cleaned.sort(key=len, reverse=True)
    return tuple(cleaned)


@dataclass(frozen=True)
class SyncConfig:
    """Validated runtime configuration for sync_groww.py."""

    gmail_address: str = field(repr=False)
    gmail_app_password: str = field(repr=False)
    groww_pdf_pan: str = field(repr=False)
    redact_values: tuple[str, ...] = field(default=(), repr=False)
    drive_webhook_url: str = field(default="", repr=False)
    webhook_secret: str = field(default="", repr=False)
    gmail_label: str = "Groww"
    groww_sender: str = "noreply@groww.in"
    subject_filter: str = "Report: Contract Note"
    imap_host: str = "imap.gmail.com"
    imap_port: int = 993

    def __repr__(self) -> str:
        return (
            "SyncConfig("
            f"gmail_label={self.gmail_label!r}, "
            f"groww_sender={self.groww_sender!r}, "
            f"subject_filter={self.subject_filter!r}, "
            f"imap_host={self.imap_host!r}, "
            f"imap_port={self.imap_port!r}, "
            f"redact_value_count={len(self.redact_values)}, "
            f"webhook_configured={bool(self.drive_webhook_url and self.webhook_secret)})"
        )

    @classmethod
    def from_env(cls, *, dry_run: bool = False) -> SyncConfig:
        """Load and validate configuration from environment variables."""
        missing: list[str] = []

        gmail_address = os.environ.get("GMAIL_ADDRESS", "").strip()
        if not gmail_address:
            missing.append("GMAIL_ADDRESS")

        gmail_app_password = "".join(
            os.environ.get("GMAIL_APP_PASSWORD", "").split()
        )
        if not gmail_app_password:
            missing.append("GMAIL_APP_PASSWORD")

        groww_pdf_pan = os.environ.get("GROWW_PDF_PAN", "").strip().upper()
        if not groww_pdf_pan:
            missing.append("GROWW_PDF_PAN")

        drive_webhook_url = os.environ.get("DRIVE_WEBHOOK_URL", "").strip()
        webhook_secret = os.environ.get("WEBHOOK_SECRET", "").strip()
        if not dry_run:
            if not drive_webhook_url:
                missing.append("DRIVE_WEBHOOK_URL")
            if not webhook_secret:
                missing.append("WEBHOOK_SECRET")

        if missing:
            raise ConfigError(
                f"Missing required environment variable(s): {', '.join(missing)}"
            )

        if drive_webhook_url and not drive_webhook_url.startswith("https://"):
            raise ConfigError("DRIVE_WEBHOOK_URL must use HTTPS.")

        redact_values = parse_redact_values(os.environ.get("REDACT_VALUES"))

        gmail_label = os.environ.get("GMAIL_LABEL", "Groww").strip() or "Groww"
        groww_sender = (
            os.environ.get("GROWW_SENDER", "noreply@groww.in").strip()
            or "noreply@groww.in"
        )
        subject_filter = (
            os.environ.get("SUBJECT_FILTER", "Report: Contract Note").strip()
            or "Report: Contract Note"
        )
        imap_host = os.environ.get("IMAP_HOST", "imap.gmail.com").strip() or "imap.gmail.com"
        imap_port_raw = os.environ.get("IMAP_PORT", "993").strip() or "993"
        try:
            imap_port = int(imap_port_raw)
        except ValueError as exc:
            raise ConfigError("IMAP_PORT must be a valid integer.") from exc

        return cls(
            gmail_address=gmail_address,
            gmail_app_password=gmail_app_password,
            groww_pdf_pan=groww_pdf_pan,
            redact_values=redact_values,
            drive_webhook_url=drive_webhook_url,
            webhook_secret=webhook_secret,
            gmail_label=gmail_label,
            groww_sender=groww_sender,
            subject_filter=subject_filter,
            imap_host=imap_host,
            imap_port=imap_port,
        )
