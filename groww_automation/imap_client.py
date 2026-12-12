"""Read-only Gmail IMAP client for fetching Groww Contract Note PDFs in memory."""

from __future__ import annotations

import email
import hashlib
import imaplib
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.header import decode_header
from email.message import Message
from email.utils import parsedate_to_datetime
from typing import Callable, Iterator, Set

from groww_automation.config import SyncConfig


class IMAPFetchError(RuntimeError):
    """Raised when connecting to or querying Gmail IMAP fails."""


@dataclass(frozen=True)
class ContractNoteAttachment:
    """In-memory representation of a single Groww Contract Note PDF."""

    uid: str
    trade_date: str
    output_filename: str
    pdf_bytes: bytes = field(repr=False)


_DD_MM_YYYY_RE = re.compile(r"\b(\d{2})[-/](\d{2})[-/](\d{4})\b")
_YYYY_MM_DD_RE = re.compile(r"\b(\d{4})[-/](\d{2})[-/](\d{2})\b")


def decode_mime_header(value: str | None) -> str:
    """Decode RFC-2047 MIME-encoded email headers safely."""
    if not value:
        return ""
    parts: list[str] = []
    for chunk, charset in decode_header(value):
        if isinstance(chunk, bytes):
            encoding = charset or "utf-8"
            try:
                parts.append(chunk.decode(encoding, errors="replace"))
            except LookupError:
                parts.append(chunk.decode("utf-8", errors="replace"))
        else:
            parts.append(chunk)
    return "".join(parts).strip()


def _extract_valid_date_str(text: str) -> str | None:
    """Extract a valid YYYY-MM-DD date from DD-MM-YYYY or YYYY-MM-DD substrings."""
    if not text:
        return None

    for match in _DD_MM_YYYY_RE.finditer(text):
        day, month, year = int(match.group(1)), int(match.group(2)), int(match.group(3))
        try:
            return datetime(year, month, day).strftime("%Y-%m-%d")
        except ValueError:
            continue

    for match in _YYYY_MM_DD_RE.finditer(text):
        year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))
        try:
            return datetime(year, month, day).strftime("%Y-%m-%d")
        except ValueError:
            continue

    return None


def parse_trade_date(
    subject: str,
    attachment_filename: str = "",
    email_date_header: str = "",
) -> str:
    """Resolve the contract note trade date as YYYY-MM-DD."""
    for source in (subject, attachment_filename):
        found = _extract_valid_date_str(source)
        if found:
            return found

    if email_date_header:
        try:
            parsed = parsedate_to_datetime(email_date_header)
            return parsed.strftime("%Y-%m-%d")
        except Exception:
            pass

    return "0000-00-00"


def build_safe_output_filename(
    trade_date: str,
    message_id: str,
    attachment_index: int = 0,
) -> str:
    """Build a deterministic, PII-free output filename for Google Drive.

    Never incorporates the original PDF attachment filename (which may embed
    the user's UCC / Client Code).
    """
    seed = f"{message_id.strip()}|{attachment_index}".encode("utf-8")
    short_hash = hashlib.sha256(seed).hexdigest()[:6]
    return f"Groww_CN_{trade_date}_{short_hash}.txt"


def _format_imap_mailbox(label: str) -> str:
    """Quote an IMAP mailbox/label name safely."""
    cleaned = label.strip().strip('"')
    escaped = cleaned.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _build_imap_search_criteria(
    *,
    sender: str,
    subject_filter: str,
    lookback_days: int,
    now_utc: datetime | None = None,
) -> str:
    """Build an IMAP SEARCH query string."""
    parts = [
        f'FROM "{sender}"',
        f'SUBJECT "{subject_filter}"',
    ]
    if lookback_days > 0:
        ref_now = now_utc or datetime.now(timezone.utc)
        since_date = (ref_now - timedelta(days=lookback_days)).strftime("%d-%b-%Y")
        parts.append(f"SINCE {since_date}")
    return "(" + " ".join(parts) + ")"


def _extract_fetch_payload(fetch_data: list) -> bytes | None:
    """Extract raw bytes payload from an imaplib UID FETCH response."""
    if not fetch_data:
        return None
    for item in fetch_data:
        if isinstance(item, tuple) and len(item) >= 2 and isinstance(item[1], (bytes, bytearray)):
            return bytes(item[1])
    return None


def _iter_pdf_parts(msg: Message) -> Iterator[tuple[str, bytes]]:
    """Yield (raw_filename, pdf_bytes) for every PDF attachment in an email."""
    for part in msg.walk():
        if part.is_multipart():
            continue
        raw_filename = decode_mime_header(part.get_filename())
        content_type = (part.get_content_type() or "").lower()
        is_pdf = content_type == "application/pdf" or raw_filename.lower().endswith(".pdf")
        if not is_pdf:
            continue
        payload = part.get_payload(decode=True)
        if payload:
            yield raw_filename, payload


class GmailContractNoteClient:
    """Context-managed read-only Gmail IMAP client for Groww Contract Notes."""

    def __init__(
        self,
        config: SyncConfig,
        *,
        imap_factory: Callable[[str, int], imaplib.IMAP4_SSL] = imaplib.IMAP4_SSL,
    ) -> None:
        self._config = config
        self._imap_factory = imap_factory
        self._conn: imaplib.IMAP4_SSL | None = None

    def _sanitize_imap_error(self, exc: Exception) -> str:
        """Return a credential-free summary of an IMAP server exception."""
        raw = str(exc)
        for secret in (self._config.gmail_app_password, self._config.gmail_address):
            if secret:
                raw = raw.replace(secret, "[REDACTED]")
        return " ".join(raw.split())[:300]

    def __enter__(self) -> GmailContractNoteClient:
        conn: imaplib.IMAP4_SSL | None = None
        try:
            conn = self._imap_factory(self._config.imap_host, self._config.imap_port)
        except Exception as exc:
            raise IMAPFetchError(
                f"Failed to connect to {self._config.imap_host}:{self._config.imap_port} "
                f"({type(exc).__name__}: {self._sanitize_imap_error(exc)})."
            ) from None

        try:
            status, _ = conn.login(
                self._config.gmail_address, self._config.gmail_app_password
            )
            if status != "OK":
                raise IMAPFetchError("Gmail IMAP login rejected by server.")
        except IMAPFetchError:
            raise
        except Exception as exc:
            raise IMAPFetchError(
                "Gmail IMAP login failed "
                f"({type(exc).__name__}: {self._sanitize_imap_error(exc)}). "
                "Verify GMAIL_ADDRESS, use a 16-character Gmail App Password "
                "(not your regular Google password), and confirm IMAP is enabled in Gmail."
            ) from None

        try:
            mailbox = _format_imap_mailbox(self._config.gmail_label)
            sel_status, sel_data = conn.select(mailbox, readonly=True)
            if sel_status != "OK":
                detail = ""
                if sel_data and isinstance(sel_data[0], (bytes, bytearray)):
                    detail = f" ({sel_data[0].decode('utf-8', errors='replace')})"
                raise IMAPFetchError(
                    f"Unable to select Gmail label '{self._config.gmail_label}'{detail}. "
                    "Verify the exact label name exists in Gmail (for nested labels, use 'Parent/Child')."
                )
        except IMAPFetchError:
            try:
                conn.logout()
            except Exception:
                pass
            raise
        except Exception as exc:
            try:
                conn.logout()
            except Exception:
                pass
            raise IMAPFetchError(
                f"Failed to select Gmail label '{self._config.gmail_label}' "
                f"({type(exc).__name__}: {self._sanitize_imap_error(exc)})."
            ) from None

        self._conn = conn
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
            try:
                self._conn.logout()
            except Exception:
                pass
            self._conn = None

    def fetch_contract_notes(
        self,
        *,
        lookback_days: int = 7,
        existing_filenames: Set[str] | None = None,
        now_utc: datetime | None = None,
    ) -> tuple[list[ContractNoteAttachment], int]:
        """Fetch unprocessed Groww Contract Note PDFs in memory.

        Args:
            lookback_days: Number of days to look back (`0` for full backfill).
            existing_filenames: Set of already-uploaded filenames on Drive for
                fast header-level skipping.
            now_utc: Optional timestamp override (used in deterministic tests).

        Returns:
            Tuple of (attachments_to_process, skipped_existing_count).
        """
        if self._conn is None:
            raise IMAPFetchError("IMAP client is not connected.")

        known = existing_filenames or set()
        criteria = _build_imap_search_criteria(
            sender=self._config.groww_sender,
            subject_filter=self._config.subject_filter,
            lookback_days=lookback_days,
            now_utc=now_utc,
        )

        status, search_data = self._conn.uid("SEARCH", None, criteria)
        if status != "OK":
            raise IMAPFetchError("Gmail IMAP search failed.")

        raw_uids = search_data[0] if search_data and search_data[0] else b""
        uids = [uid.decode("ascii") for uid in raw_uids.split()]
        if not uids:
            return [], 0

        attachments: list[ContractNoteAttachment] = []
        skipped_count = 0

        for uid in uids:
            # Fast header-only peek first so already-uploaded emails skip full body download.
            hdr_status, hdr_data = self._conn.uid(
                "FETCH",
                uid,
                "(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID SUBJECT DATE FROM)])",
            )
            if hdr_status != "OK":
                continue

            hdr_bytes = _extract_fetch_payload(hdr_data)
            if not hdr_bytes:
                continue

            hdr_msg = email.message_from_bytes(hdr_bytes)
            from_header = decode_mime_header(hdr_msg.get("From"))
            subject = decode_mime_header(hdr_msg.get("Subject"))
            date_header = decode_mime_header(hdr_msg.get("Date"))
            message_id = decode_mime_header(hdr_msg.get("Message-ID")) or f"uid-{uid}"

            if self._config.groww_sender.lower() not in from_header.lower():
                continue
            if self._config.subject_filter.lower() not in subject.lower():
                continue

            prelim_trade_date = parse_trade_date(subject, "", date_header)
            prelim_filename = build_safe_output_filename(prelim_trade_date, message_id, 0)
            if prelim_trade_date != "0000-00-00" and prelim_filename in known:
                skipped_count += 1
                continue

            # Fetch full email body in read-only mode to extract PDF attachment bytes.
            body_status, body_data = self._conn.uid("FETCH", uid, "(BODY.PEEK[])")
            if body_status != "OK":
                continue
            raw_email = _extract_fetch_payload(body_data)
            if not raw_email:
                continue

            full_msg = email.message_from_bytes(raw_email)
            for idx, (raw_pdf_name, pdf_bytes) in enumerate(_iter_pdf_parts(full_msg)):
                trade_date = parse_trade_date(subject, raw_pdf_name, date_header)
                output_filename = build_safe_output_filename(trade_date, message_id, idx)
                if output_filename in known:
                    skipped_count += 1
                    continue
                attachments.append(
                    ContractNoteAttachment(
                        uid=uid,
                        trade_date=trade_date,
                        output_filename=output_filename,
                        pdf_bytes=pdf_bytes,
                    )
                )

        # Sort chronologically by trade date, then filename for clean deterministic runs.
        attachments.sort(key=lambda item: (item.trade_date, item.output_filename))
        return attachments, skipped_count
