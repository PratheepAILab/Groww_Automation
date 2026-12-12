"""Unit tests for the read-only Gmail IMAP client and filename normalization."""

from __future__ import annotations

from datetime import datetime, timezone
from email.message import EmailMessage

from groww_automation.config import SyncConfig
from groww_automation.imap_client import (
    GmailContractNoteClient,
    build_safe_output_filename,
    parse_trade_date,
)


def _make_email_bytes(
    *,
    subject: str,
    sender: str,
    message_id: str,
    pdf_filename: str,
    pdf_bytes: bytes,
    date_header: str = "Sat, 12 Dec 2026 21:30:00 +0530",
) -> bytes:
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = "user@example.com"
    msg["Subject"] = subject
    msg["Message-ID"] = message_id
    msg["Date"] = date_header
    msg.set_content("Please find attached your Groww Contract Note.")
    msg.add_attachment(
        pdf_bytes,
        maintype="application",
        subtype="pdf",
        filename=pdf_filename,
    )
    return msg.as_bytes()


class FakeIMAPConnection:
    """In-memory fake of imaplib.IMAP4_SSL."""

    def __init__(self, messages: dict[str, bytes]) -> None:
        self.messages = messages
        self.logged_in = False
        self.selected_mailbox = None
        self.readonly = None
        self.search_queries: list[str] = []
        self.body_fetches: list[str] = []
        self.closed = False

    def login(self, user: str, password: str):
        self.logged_in = True
        return "OK", [b"Logged in"]

    def select(self, mailbox: str, readonly: bool = False):
        self.selected_mailbox = mailbox
        self.readonly = readonly
        return "OK", [str(len(self.messages)).encode()]

    def uid(self, command: str, *args):
        cmd = command.upper()
        if cmd == "SEARCH":
            self.search_queries.append(args[1])
            uid_list = " ".join(self.messages.keys()).encode("ascii")
            return "OK", [uid_list]
        if cmd == "FETCH":
            uid = args[0]
            spec = args[1]
            raw = self.messages[uid]
            if "HEADER.FIELDS" in spec:
                header_block = raw.split(b"\r\n\r\n", 1)[0] + b"\r\n\r\n"
                if b"\r\n\r\n" not in raw:
                    header_block = raw.split(b"\n\n", 1)[0] + b"\n\n"
                return "OK", [(b"1 (BODY[HEADER]", header_block), b")"]
            self.body_fetches.append(uid)
            return "OK", [(b"1 (BODY[]", raw), b")"]
        raise AssertionError(f"Unexpected IMAP command: {command}")

    def close(self):
        self.closed = True
        return "OK", []

    def logout(self):
        return "BYE", []


def test_parse_trade_date_and_safe_filename_never_leaks_ucc():
    date_str = parse_trade_date(
        "Report: Contract Note | 12-12-2026",
        "CN_GRW889977_12-12-2026.pdf",
    )
    assert date_str == "2026-12-12"

    safe_name = build_safe_output_filename(date_str, "<msg-001@groww.in>", 0)
    assert safe_name.startswith("Groww_CN_2026-12-12_")
    assert safe_name.endswith(".txt")
    assert "GRW889977" not in safe_name
    assert len(safe_name) == len("Groww_CN_2026-12-12_123456.txt")


def test_imap_client_skips_existing_without_downloading_body(
    encrypted_contract_note_pdf: bytes, fake_pii
):
    msg1 = _make_email_bytes(
        subject="Report: Contract Note | 11-12-2026",
        sender="Groww <noreply@groww.in>",
        message_id="<cn-11@groww.in>",
        pdf_filename=f"CN_{fake_pii.ucc}_11-12-2026.pdf",
        pdf_bytes=encrypted_contract_note_pdf,
    )
    msg2 = _make_email_bytes(
        subject="Report: Contract Note | 12-12-2026",
        sender="Groww <noreply@groww.in>",
        message_id="<cn-12@groww.in>",
        pdf_filename=f"CN_{fake_pii.ucc}_12-12-2026.pdf",
        pdf_bytes=encrypted_contract_note_pdf,
    )
    fake_conn = FakeIMAPConnection({"101": msg1, "102": msg2})

    config = SyncConfig(
        gmail_address="user@example.com",
        gmail_app_password="app-password",
        groww_pdf_pan=fake_pii.pan,
        drive_webhook_url="https://script.google.com/macros/s/test/exec",
        webhook_secret="secret",
    )

    already_uploaded = {
        build_safe_output_filename("2026-12-11", "<cn-11@groww.in>", 0)
    }

    with GmailContractNoteClient(config, imap_factory=lambda h, p: fake_conn) as client:
        attachments, skipped = client.fetch_contract_notes(
            lookback_days=7,
            existing_filenames=already_uploaded,
            now_utc=datetime(2026, 12, 12, 18, 0, tzinfo=timezone.utc),
        )

    assert fake_conn.readonly is True
    assert fake_conn.selected_mailbox == '"Groww"'
    assert "SINCE 05-Dec-2026" in fake_conn.search_queries[0]
    assert skipped == 1
    assert len(attachments) == 1
    assert attachments[0].trade_date == "2026-12-12"
    assert fake_pii.ucc not in attachments[0].output_filename
    # Body was only fetched for UID 102, NOT for already-uploaded UID 101!
    assert fake_conn.body_fetches == ["102"]


def test_backfill_mode_omits_since_filter(encrypted_contract_note_pdf: bytes, fake_pii):
    msg = _make_email_bytes(
        subject="Report: Contract Note | 01-01-2025",
        sender="noreply@groww.in",
        message_id="<cn-old@groww.in>",
        pdf_filename="CN_OLD_01-01-2025.pdf",
        pdf_bytes=encrypted_contract_note_pdf,
    )
    fake_conn = FakeIMAPConnection({"1": msg})
    config = SyncConfig(
        gmail_address="user@example.com",
        gmail_app_password="app-password",
        groww_pdf_pan=fake_pii.pan,
    )

    with GmailContractNoteClient(config, imap_factory=lambda h, p: fake_conn) as client:
        attachments, skipped = client.fetch_contract_notes(lookback_days=0)

    assert "SINCE" not in fake_conn.search_queries[0]
    assert skipped == 0
    assert len(attachments) == 1
    assert attachments[0].trade_date == "2025-01-01"


def test_imap_login_error_surfaces_sanitized_reason_without_leaking_secrets(fake_pii):
    import imaplib
    import pytest
    from groww_automation.imap_client import IMAPFetchError

    class FailingLoginIMAP:
        def login(self, user: str, password: str):
            raise imaplib.IMAP4.error(
                f"[AUTHENTICATIONFAILED] Invalid credentials for {user} ({password})"
            )

    config = SyncConfig(
        gmail_address="secret.user@example.com",
        gmail_app_password="abcdefghijklmnop",
        groww_pdf_pan=fake_pii.pan,
    )

    with pytest.raises(IMAPFetchError) as exc_info:
        with GmailContractNoteClient(
            config, imap_factory=lambda h, p: FailingLoginIMAP()
        ):
            pass

    err_text = str(exc_info.value)
    assert "AUTHENTICATIONFAILED" in err_text
    assert "secret.user@example.com" not in err_text
    assert "abcdefghijklmnop" not in err_text

