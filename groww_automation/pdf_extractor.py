"""In-memory PDF decryption and layout/table-preserving text extraction.

Decrypted PDF bytes are kept strictly in RAM (io.BytesIO) and never written
to disk. Error messages intentionally omit passwords and raw PDF content.
"""

from __future__ import annotations

import io
from typing import Sequence

import pdfplumber
from pypdf import PdfReader, PdfWriter


class DecryptionError(RuntimeError):
    """Raised when an encrypted PDF cannot be decrypted with the provided PAN."""


class PDFExtractionError(RuntimeError):
    """Raised when text/table extraction from a PDF fails."""


def _clean_cell(cell: str | None) -> str:
    """Normalize cell text for single-line Markdown table output."""
    if not cell:
        return ""
    return " ".join(str(cell).replace("|", "/").split())


def _format_tables(page_number: int, tables: Sequence[Sequence[Sequence[str | None]]]) -> str:
    """Render extracted pdfplumber tables as clean Markdown pipe tables."""
    rendered_blocks: list[str] = []
    for table_idx, table in enumerate(tables, start=1):
        cleaned_rows: list[list[str]] = []
        for row in table:
            if not row:
                continue
            cells = [_clean_cell(cell) for cell in row]
            if any(cells):
                cleaned_rows.append(cells)

        if not cleaned_rows:
            continue

        col_count = max(len(r) for r in cleaned_rows)
        padded_rows = [r + [""] * (col_count - len(r)) for r in cleaned_rows]

        lines = [f"--- TABLE {page_number}.{table_idx} ---"]
        lines.append("| " + " | ".join(padded_rows[0]) + " |")
        lines.append("| " + " | ".join(["---"] * col_count) + " |")
        for data_row in padded_rows[1:]:
            lines.append("| " + " | ".join(data_row) + " |")
        rendered_blocks.append("\n".join(lines))

    return "\n\n".join(rendered_blocks)


def decrypt_pdf_to_memory(pdf_bytes: bytes, pan_password: str) -> io.BytesIO:
    """Decrypt a password-protected PDF strictly in memory and return BytesIO.

    Args:
        pdf_bytes: Raw bytes of the PDF attachment.
        pan_password: PAN password used to unlock Groww Contract Notes.

    Returns:
        A seeked-to-0 io.BytesIO buffer containing the decrypted PDF bytes.

    Raises:
        DecryptionError: If decryption fails or the password is invalid.
        PDFExtractionError: If the input bytes cannot be parsed as a PDF.
    """
    if not pdf_bytes:
        raise PDFExtractionError("PDF attachment is empty.")

    raw_stream = io.BytesIO(pdf_bytes)
    decrypted_stream = io.BytesIO()
    try:
        try:
            reader = PdfReader(raw_stream)
        except Exception as exc:
            raise PDFExtractionError(
                f"Failed to parse PDF stream ({type(exc).__name__})."
            ) from None

        if reader.is_encrypted:
            candidates = []
            upper_pw = pan_password.strip().upper()
            raw_pw = pan_password.strip()
            if upper_pw:
                candidates.append(upper_pw)
            if raw_pw and raw_pw not in candidates:
                candidates.append(raw_pw)

            decrypted = False
            for candidate in candidates:
                try:
                    result = reader.decrypt(candidate)
                except Exception as exc:
                    raise DecryptionError(
                        f"PDF decryption failed ({type(exc).__name__})."
                    ) from None
                if result:
                    decrypted = True
                    break

            if not decrypted:
                raise DecryptionError(
                    "Unable to decrypt PDF with configured GROWW_PDF_PAN."
                )

        writer = PdfWriter()
        for page in reader.pages:
            writer.add_page(page)
        writer.write(decrypted_stream)
        decrypted_stream.seek(0)
        return decrypted_stream
    except (DecryptionError, PDFExtractionError):
        decrypted_stream.close()
        raise
    except Exception as exc:
        decrypted_stream.close()
        raise PDFExtractionError(
            f"Unexpected error while preparing decrypted PDF ({type(exc).__name__})."
        ) from None
    finally:
        raw_stream.close()


def decrypt_and_extract_text(pdf_bytes: bytes, pan_password: str) -> str:
    """Decrypt a Groww Contract Note PDF in memory and extract layout text + tables.

    Args:
        pdf_bytes: Raw encrypted (or unencrypted) PDF bytes.
        pan_password: PAN password for decryption.

    Returns:
        Combined plain text with layout-preserved page content and Markdown tables.
    """
    decrypted_stream = decrypt_pdf_to_memory(pdf_bytes, pan_password)
    sections: list[str] = []

    try:
        with pdfplumber.open(decrypted_stream) as pdf:
            for page_idx, page in enumerate(pdf.pages, start=1):
                try:
                    page_text = page.extract_text(layout=True) or ""
                except Exception:
                    page_text = page.extract_text() or ""

                page_block = [f"=== PAGE {page_idx} ==="]
                if page_text.strip():
                    page_block.append(page_text.rstrip())

                try:
                    tables = page.extract_tables() or []
                except Exception:
                    tables = []

                formatted_tables = _format_tables(page_idx, tables)
                if formatted_tables:
                    page_block.append(formatted_tables)

                sections.append("\n\n".join(page_block))
    except (DecryptionError, PDFExtractionError):
        raise
    except Exception as exc:
        raise PDFExtractionError(
            f"Failed to extract text from decrypted PDF ({type(exc).__name__})."
        ) from None
    finally:
        decrypted_stream.close()

    combined = "\n\n".join(sections).strip()
    if not combined:
        raise PDFExtractionError("Extracted PDF text is empty.")
    return combined + "\n"
