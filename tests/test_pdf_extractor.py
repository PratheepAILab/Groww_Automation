"""Unit tests for in-memory PDF decryption and layout/table extraction."""

from __future__ import annotations

import pytest

from groww_automation.pdf_extractor import (
    DecryptionError,
    PDFExtractionError,
    decrypt_and_extract_text,
)


def test_decrypt_and_extract_aes256_pdf_in_memory(
    encrypted_contract_note_pdf: bytes, fake_pii, tmp_path, monkeypatch
):
    """Decrypts AES-256 PDF in RAM, extracts trades & taxes, writes zero files to disk."""
    monkeypatch.chdir(tmp_path)
    before_files = set(tmp_path.iterdir())

    # Also verifies lowercase PAN input gets normalized to uppercase.
    extracted = decrypt_and_extract_text(
        encrypted_contract_note_pdf, fake_pii.pan.lower()
    )

    after_files = set(tmp_path.iterdir())
    assert before_files == after_files

    assert "INFOSYS LIMITED" in extracted
    assert "TATA CONSULTANCY SERVICES" in extracted
    assert "1500.00" in extracted
    assert "4000.00" in extracted
    assert "Securities Transaction Tax (STT)" in extracted
    assert "4914.11" in extracted
    assert "--- TABLE 1." in extracted


def test_decrypt_fails_cleanly_on_wrong_pan_without_leaking_password(
    encrypted_contract_note_pdf: bytes,
):
    wrong_pan = "ZZZZZ9999Z"
    with pytest.raises(DecryptionError) as exc_info:
        decrypt_and_extract_text(encrypted_contract_note_pdf, wrong_pan)

    assert wrong_pan not in str(exc_info.value)


def test_unencrypted_pdf_extracts_cleanly(unencrypted_contract_note_pdf: bytes, fake_pii):
    extracted = decrypt_and_extract_text(unencrypted_contract_note_pdf, fake_pii.pan)
    assert "INFOSYS LIMITED" in extracted
    assert "INE009A01021" in extracted


def test_empty_or_corrupt_bytes_raise_extraction_error(fake_pii):
    with pytest.raises(PDFExtractionError):
        decrypt_and_extract_text(b"", fake_pii.pan)

    with pytest.raises(PDFExtractionError):
        decrypt_and_extract_text(b"not a real pdf", fake_pii.pan)
