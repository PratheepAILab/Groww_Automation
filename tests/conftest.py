"""Shared synthetic Groww Contract Note fixtures (zero real PII)."""

from __future__ import annotations

import io
from dataclasses import dataclass

import pytest
from pypdf import PdfReader, PdfWriter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from reportlab.lib.styles import getSampleStyleSheet


@dataclass(frozen=True)
class FakeClientPII:
    pan: str = "ABCDE1234F"
    full_name: str = "Aarav Sharma"
    ucc: str = "GRW889977"
    bo_id: str = "1208870098765432"
    nsdl_dp: str = "IN300476-40998877"
    address_line1: str = "42 Lotus Residency Indiranagar"
    address_line2: str = "Bengaluru Karnataka 560038"
    email: str = "aarav.sharma.test@example.com"
    mobile: str = "+91 9876543210"
    bank_acct: str = "50100234567890"
    ifsc: str = "HDFC0001234"


def build_synthetic_groww_pdf(*, pii: FakeClientPII, encrypt: bool = True) -> bytes:
    """Build a realistic Groww Contract Note PDF in memory (optionally AES-256 encrypted)."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4)
    styles = getSampleStyleSheet()
    story = []

    story.append(Paragraph("GROWW INVEST TECH PRIVATE LIMITED — CONTRACT NOTE CUM TAX INVOICE", styles["Heading4"]))
    story.append(Spacer(1, 8))

    header_data = [
        [f"Name of Client : {pii.full_name}", "Contract Note No : CN/2026/000912"],
        [f"Address : {pii.address_line1}\n{pii.address_line2}", "Trade Date : 12-12-2026"],
        [f"PAN of Client : {pii.pan}", "Settlement Date : 13-12-2026"],
        [f"UCC / Client Code : {pii.ucc}", "Exchange : NSE Equity"],
        [f"BO ID : {pii.bo_id}", f"DP ID : {pii.nsdl_dp}"],
        [f"Mobile No : {pii.mobile}", f"Email ID : {pii.email}"],
        [f"Bank Account No : {pii.bank_acct}", f"IFSC : {pii.ifsc}"],
    ]
    header_table = Table(header_data, colWidths=[270, 230])
    header_table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    story.append(header_table)
    story.append(Spacer(1, 12))

    trades_data = [
        ["Order No", "Security / Company Name", "ISIN", "Buy/Sell", "Qty", "WAP (INR)", "Brokerage", "Net Total"],
        ["1100000012345678", "INFOSYS LIMITED", "INE009A01021", "Buy", "10", "1500.00", "20.00", "15020.00"],
        ["1100000087654321", "TATA CONSULTANCY SERVICES", "INE467B01029", "Sell", "5", "4000.00", "20.00", "19980.00"],
    ]
    trades_table = Table(trades_data, colWidths=[80, 125, 70, 42, 30, 52, 48, 53])
    trades_table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.5, colors.black),
                ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                ("FONTSIZE", (0, 0), (-1, -1), 7.5),
            ]
        )
    )
    story.append(trades_table)
    story.append(Spacer(1, 12))

    summary_data = [
        ["Particulars", "Amount (INR)"],
        ["Pay-in / (Pay-out) Obligation", "-5000.00"],
        ["Taxable Value of Supply (Brokerage)", "40.00"],
        ["Securities Transaction Tax (STT)", "35.00"],
        ["Exchange Transaction Charges", "1.14"],
        ["SEBI Turnover Fees", "0.04"],
        ["Stamp Duty (Buy Only)", "2.25"],
        ["IPFT Charges", "0.04"],
        ["CGST (9%) + SGST (9%)", "7.42"],
        ["Net amount receivable by Client", "4914.11"],
    ]
    summary_table = Table(summary_data, colWidths=[320, 180])
    summary_table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.5, colors.black),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
            ]
        )
    )
    story.append(summary_table)

    doc.build(story)
    raw_pdf = buf.getvalue()

    if not encrypt:
        return raw_pdf

    reader = PdfReader(io.BytesIO(raw_pdf))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    writer.encrypt(user_password=pii.pan.upper(), algorithm="AES-256")
    enc_buf = io.BytesIO()
    writer.write(enc_buf)
    return enc_buf.getvalue()


@pytest.fixture
def fake_pii() -> FakeClientPII:
    return FakeClientPII()


@pytest.fixture
def encrypted_contract_note_pdf(fake_pii: FakeClientPII) -> bytes:
    return build_synthetic_groww_pdf(pii=fake_pii, encrypt=True)


@pytest.fixture
def unencrypted_contract_note_pdf(fake_pii: FakeClientPII) -> bytes:
    return build_synthetic_groww_pdf(pii=fake_pii, encrypt=False)
