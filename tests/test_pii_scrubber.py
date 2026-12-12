"""Unit tests for the 3-layer PII scrubber and fail-closed verification."""

from __future__ import annotations

import pytest

from groww_automation.pdf_extractor import decrypt_and_extract_text
from groww_automation.pii_scrubber import PIILeakDetectedError, PIIScrubber, REDACTED


def test_full_contract_note_scrub_removes_all_pii_and_preserves_financials(
    encrypted_contract_note_pdf: bytes, fake_pii
):
    raw_text = decrypt_and_extract_text(encrypted_contract_note_pdf, fake_pii.pan)

    scrubber = PIIScrubber(
        pan=fake_pii.pan,
        gmail_address=fake_pii.email,
        redact_values=[
            fake_pii.full_name,
            fake_pii.ucc,
            fake_pii.bo_id,
            fake_pii.address_line1,
            fake_pii.address_line2,
            fake_pii.bank_acct,
        ],
    )
    result = scrubber.scrub(raw_text)
    scrubbed = result.text

    # Assert zero sensitive values survive
    for secret in (
        fake_pii.pan,
        fake_pii.pan.lower(),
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
    ):
        assert secret not in scrubbed, f"Sensitive value leaked: {secret}"

    # Assert financial data, ISINs, and dates remain intact
    for expected in (
        "Trade Date : 12-12-2026",
        "INFOSYS LIMITED",
        "INE009A01021",
        "TATA CONSULTANCY SERVICES",
        "INE467B01029",
        "Buy",
        "Sell",
        "1500.00",
        "4000.00",
        "20.00",
        "35.00",
        "2.25",
        "7.42",
        "4914.11",
    ):
        assert expected in scrubbed, f"Financial value corrupted: {expected}"

    assert result.total_replacements > 0


def test_wrapped_multiline_address_and_adjacent_columns_handled():
    sample = (
        "Name of Client : Aarav Sharma          Trade Date : 12-12-2026\n"
        "Address : 42 Lotus Residency\n"
        "          Indiranagar Bengaluru\n"
        "PAN of Client : ABCDE1234F             Settlement Date : 13-12-2026\n"
        "UCC / Client Code : GRW889977          Exchange : NSE\n"
    )
    scrubber = PIIScrubber(
        pan="ABCDE1234F",
        redact_values=[
            "Aarav Sharma",
            "42 Lotus Residency Indiranagar Bengaluru",
        ],
    )
    result = scrubber.scrub(sample)
    assert "Aarav Sharma" not in result.text
    assert "Lotus Residency" not in result.text
    assert "ABCDE1234F" not in result.text
    assert "GRW889977" not in result.text
    # Right-hand columns must survive!
    assert "Trade Date : 12-12-2026" in result.text
    assert "Settlement Date : 13-12-2026" in result.text
    assert "Exchange : NSE" in result.text


def test_regex_safety_net_catches_unlisted_pii():
    sample = (
        "Unlisted PAN: PQRST6789K\n"
        "Unlisted BO: 1208870011223344\n"
        "Unlisted NSDL: IN300123-87654321\n"
        "Unlisted Email: hidden.user@gmail.com\n"
        "Unlisted Mobile: +91-9123456789\n"
        "Unlisted IFSC: SBIN0004321\n"
        "Trade: RELIANCE INE002A01018 Qty 25 Price 2450.75 Total 61268.75\n"
    )
    scrubber = PIIScrubber(pan="ABCDE1234F")
    result = scrubber.scrub(sample)

    assert "PQRST6789K" not in result.text
    assert "1208870011223344" not in result.text
    assert "IN300123-87654321" not in result.text
    assert "hidden.user@gmail.com" not in result.text
    assert "9123456789" not in result.text
    assert "SBIN0004321" not in result.text
    assert result.text.count(REDACTED) >= 6

    # Stock info and decimals stay intact
    assert "RELIANCE" in result.text
    assert "INE002A01018" in result.text
    assert "2450.75" in result.text
    assert "61268.75" in result.text


def test_short_redact_tokens_are_skipped_safely():
    scrubber = PIIScrubber(pan="ABCDE1234F", redact_values=["10", "AB", "ValidName"])
    assert scrubber.skipped_short_token_count == 2
    result = scrubber.scrub("Qty: 10, Client: ValidName")
    assert "Qty: 10" in result.text
    assert "ValidName" not in result.text


def test_fail_closed_verification_raises_without_leaking_pan():
    scrubber = PIIScrubber(pan="ABCDE1234F")
    with pytest.raises(PIILeakDetectedError) as exc_info:
        scrubber._verify_no_leaks("oops ABCDE1234F leaked")
    assert "ABCDE1234F" not in str(exc_info.value)
