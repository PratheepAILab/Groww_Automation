"""End-to-end integration tests for sync_groww.py and SyncConfig."""

from __future__ import annotations

import logging
import pytest

from groww_automation.config import ConfigError, SyncConfig
from groww_automation.drive_uploader import UploadResult
from groww_automation.imap_client import ContractNoteAttachment
from sync_groww import run_sync


class StubIMAPClient:
    """Stub IMAP client returning prebuilt in-memory attachments."""

    def __init__(self, attachments: list[ContractNoteAttachment], skipped: int = 0):
        self._attachments = attachments
        self._skipped = skipped

    def __call__(self, config: SyncConfig):
        return self

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return None

    def fetch_contract_notes(self, *, lookback_days=7, existing_filenames=None):
        known = existing_filenames or set()
        remaining = [a for a in self._attachments if a.output_filename not in known]
        skipped = self._skipped + (len(self._attachments) - len(remaining))
        return remaining, skipped


class StubUploader:
    """In-memory Drive uploader capturing sanitized payloads for assertions."""

    def __init__(self, initial_files: set[str] | None = None):
        self.files: dict[str, str] = {name: "" for name in (initial_files or set())}

    def list_existing_files(self) -> set[str]:
        return set(self.files.keys())

    def upload_text_file(self, filename: str, content: str) -> UploadResult:
        if filename in self.files:
            return UploadResult(filename=filename, status="skipped", file_id="existing")
        self.files[filename] = content
        return UploadResult(filename=filename, status="created", file_id="new-id")


def test_end_to_end_pipeline_scrubs_and_uploads_zero_pii(
    encrypted_contract_note_pdf: bytes, fake_pii, caplog
):
    caplog.set_level(logging.INFO)
    config = SyncConfig(
        gmail_address=fake_pii.email,
        gmail_app_password="super-secret-app-password",
        groww_pdf_pan=fake_pii.pan,
        redact_values=(
            fake_pii.full_name,
            fake_pii.ucc,
            fake_pii.bo_id,
            fake_pii.address_line1,
            fake_pii.address_line2,
            fake_pii.bank_acct,
        ),
        drive_webhook_url="https://script.google.com/macros/s/demo/exec",
        webhook_secret="top-secret-webhook-token",
    )

    attachment = ContractNoteAttachment(
        uid="42",
        trade_date="2026-12-12",
        output_filename="Groww_CN_2026-12-12_a1b2c3.txt",
        pdf_bytes=encrypted_contract_note_pdf,
    )
    stub_imap = StubIMAPClient([attachment])
    stub_uploader = StubUploader()

    stats = run_sync(
        config,
        mode="daily",
        lookback_days=7,
        dry_run=False,
        imap_client_cls=stub_imap,
        uploader=stub_uploader,
    )

    assert stats.discovered == 1
    assert stats.uploaded == 1
    assert stats.failed == 0
    assert "Groww_CN_2026-12-12_a1b2c3.txt" in stub_uploader.files

    uploaded_text = stub_uploader.files["Groww_CN_2026-12-12_a1b2c3.txt"]
    all_logs = caplog.text

    # Zero PII in uploaded content OR logs
    for secret in (
        fake_pii.pan,
        fake_pii.full_name,
        fake_pii.ucc,
        fake_pii.bo_id,
        fake_pii.nsdl_dp,
        fake_pii.address_line1,
        fake_pii.address_line2,
        fake_pii.email,
        "9876543210",
        fake_pii.bank_acct,
        fake_pii.ifsc,
        "super-secret-app-password",
        "top-secret-webhook-token",
    ):
        assert secret not in uploaded_text
        assert secret not in all_logs

    # Clean financial data preserved in uploaded text
    assert "TRADE_DATE: 2026-12-12" in uploaded_text
    assert "INFOSYS LIMITED" in uploaded_text
    assert "TATA CONSULTANCY SERVICES" in uploaded_text
    assert "4914.11" in uploaded_text

    # Second run is 100% idempotent
    stats_second = run_sync(
        config,
        mode="daily",
        lookback_days=7,
        dry_run=False,
        imap_client_cls=stub_imap,
        uploader=stub_uploader,
    )
    assert stats_second.discovered == 0
    assert stats_second.skipped_existing == 1
    assert stats_second.uploaded == 0


def test_dry_run_skips_upload_and_succeeds(encrypted_contract_note_pdf: bytes, fake_pii):
    config = SyncConfig(
        gmail_address=fake_pii.email,
        gmail_app_password="app-password",
        groww_pdf_pan=fake_pii.pan,
        redact_values=(fake_pii.full_name, fake_pii.ucc),
    )
    attachment = ContractNoteAttachment(
        uid="1",
        trade_date="2026-12-12",
        output_filename="Groww_CN_2026-12-12_deadbe.txt",
        pdf_bytes=encrypted_contract_note_pdf,
    )
    stub_uploader = StubUploader()

    stats = run_sync(
        config,
        mode="backfill",
        dry_run=True,
        imap_client_cls=StubIMAPClient([attachment]),
        uploader=stub_uploader,
    )

    assert stats.dry_run_scrubbed == 1
    assert stats.uploaded == 0
    assert stats.failed == 0
    assert stub_uploader.files == {}


def test_config_from_env_validation_and_secret_masking(monkeypatch):
    for key in (
        "GMAIL_ADDRESS",
        "GMAIL_APP_PASSWORD",
        "GROWW_PDF_PAN",
        "REDACT_VALUES",
        "DRIVE_WEBHOOK_URL",
        "WEBHOOK_SECRET",
    ):
        monkeypatch.delenv(key, raising=False)

    with pytest.raises(ConfigError, match="GMAIL_ADDRESS"):
        SyncConfig.from_env(dry_run=False)

    monkeypatch.setenv("GMAIL_ADDRESS", "me@example.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "abcd efgh\u00a0ijkl mnop")
    monkeypatch.setenv("GROWW_PDF_PAN", "abcde1234f")
    monkeypatch.setenv("REDACT_VALUES", "Aarav Sharma, GRW889977")
    monkeypatch.setenv("DRIVE_WEBHOOK_URL", "https://script.google.com/macros/s/x/exec")
    monkeypatch.setenv("WEBHOOK_SECRET", "webhook-secret-xyz")

    cfg = SyncConfig.from_env(dry_run=False)
    assert cfg.gmail_app_password == "abcdefghijklmnop"
    assert cfg.groww_pdf_pan == "ABCDE1234F"
    assert "abcdefghijklmnop" not in repr(cfg)
    assert "ABCDE1234F" not in repr(cfg)
    assert "webhook-secret-xyz" not in repr(cfg)
    assert "me@example.com" not in repr(cfg)
