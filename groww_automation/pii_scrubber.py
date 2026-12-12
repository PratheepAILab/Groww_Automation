"""Three-layer PII scrubber enforcing a Zero-PAN / Zero-PII boundary.

Layers:
1. Exact-value redaction from environment secrets (PAN, email, REDACT_VALUES)
   plus structured client-header label redaction.
2. Regex pattern safety net for PAN, 16-digit BO IDs, NSDL DP IDs, emails,
   Indian phone numbers, and bank IFSC codes.
3. Fail-closed verification ensuring no configured secret or PAN survives.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Sequence

REDACTED = "[REDACTED]"


class PIILeakDetectedError(RuntimeError):
    """Raised when post-scrub verification detects surviving sensitive data."""


@dataclass(frozen=True)
class ScrubResult:
    """Result of scrubbing a contract note text document."""

    text: str
    exact_replacements: int
    label_replacements: int
    pattern_replacements: int

    @property
    def total_replacements(self) -> int:
        return (
            self.exact_replacements
            + self.label_replacements
            + self.pattern_replacements
        )


# Layer 1b: Client-header field labels in Groww/SEBI Common Contract Notes.
# Stops before 2+ spaces, a Markdown pipe separator, or newline so adjacent
# right-hand columns (such as "Trade Date : 12-12-2026") are never truncated.
_CLIENT_LABEL_PATTERN = re.compile(
    r"(?P<prefix>\b(?:"
    r"PAN\s+of\s+(?:the\s+)?Client|"
    r"Client\s+PAN|"
    r"Unique\s+Client\s+Code|"
    r"UCC(?:\s*/\s*Client\s+Code)?|"
    r"Client\s+Code|"
    r"BO\s*ID|"
    r"DP\s*ID|"
    r"Demat\s+Account(?:\s+No\.?)?|"
    r"Bank\s+A/?c(?:\s+No\.?)?|"
    r"Bank\s+Account(?:\s+No\.?)?|"
    r"Mobile(?:\s+No\.?|\s+Number)?|"
    r"Email(?:\s+ID|\s+Address)?"
    r")\s*[:\-]\s*)"
    r"(?P<value>[^\n|]+?)"
    r"(?=\s{2,}|\s*\||\n|$)",
    re.IGNORECASE,
)

# Layer 2: Regex pattern safety net.
_PAN_REGEX = re.compile(r"(?<![A-Za-z0-9])[A-Z]{5}\d{4}[A-Z](?![A-Za-z0-9])")

_SAFETY_NET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("pan", _PAN_REGEX),
    # 16-digit CDSL BO IDs (also masks 16-digit NSE/BSE order IDs harmlessly)
    ("bo_id_16", re.compile(r"(?<!\d)\d{16}(?!\d)")),
    # NSDL DP ID + Client ID (e.g. IN300123-12345678 or IN30012312345678)
    ("nsdl_dp", re.compile(r"(?<![A-Za-z0-9])IN\d{6}[\s-]?\d{8}(?![A-Za-z0-9])", re.IGNORECASE)),
    # Email addresses
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    # Indian mobile numbers (+91 optional, starts with 6-9, 10 digits, not decimals)
    ("phone_in", re.compile(r"(?<![\d.])(?:\+91[\s-]?)?[6-9]\d{9}(?![\d.])")),
    # Bank IFSC codes (4 uppercase letters + 0 + 6 alphanumerics; 11 chars, never matches 12-char ISIN)
    ("ifsc", re.compile(r"(?<![A-Za-z0-9])[A-Z]{4}0[A-Z0-9]{6}(?![A-Za-z0-9])")),
)


def _build_flexible_pattern(token: str) -> re.Pattern[str]:
    """Compile a case-insensitive regex matching token across wrapped whitespace."""
    parts = [re.escape(piece) for piece in token.split()]
    pattern = r"\s+".join(parts)
    # Use word/alnum boundaries when the token starts/ends with alphanumeric chars
    # so short substrings inside words aren't partially mangled unless standalone,
    # except for long identifiers (>= 8 chars) which should always be redacted even
    # if glued to punctuation or formatting tokens in PDF extraction.
    if len(token) < 8:
        if token[0].isalnum():
            pattern = r"(?<![A-Za-z0-9])" + pattern
        if token[-1].isalnum():
            pattern = pattern + r"(?![A-Za-z0-9])"
    return re.compile(pattern, re.IGNORECASE)


class PIIScrubber:
    """Three-layer PII scrubber with fail-closed leak verification."""

    def __init__(
        self,
        *,
        pan: str,
        gmail_address: str = "",
        redact_values: Sequence[str] = (),
        min_token_length: int = 4,
    ) -> None:
        self._min_token_length = min_token_length
        self._pan = pan.strip().upper()
        self.skipped_short_token_count = 0

        raw_candidates: list[str] = []
        if self._pan:
            raw_candidates.append(self._pan)
        if gmail_address.strip():
            raw_candidates.append(gmail_address.strip())
        raw_candidates.extend(redact_values)

        seen: set[str] = set()
        tokens: list[str] = []
        for raw in raw_candidates:
            normalized = " ".join(raw.strip().split())
            if not normalized:
                continue
            is_pan = normalized.upper() == self._pan and bool(self._pan)
            if not is_pan and len(normalized) < self._min_token_length:
                self.skipped_short_token_count += 1
                continue
            key = normalized.lower()
            if key not in seen:
                seen.add(key)
                tokens.append(normalized)

        # Redact longest strings first so full names/addresses match before substrings.
        tokens.sort(key=len, reverse=True)
        self._exact_tokens: tuple[str, ...] = tuple(tokens)
        self._exact_patterns: tuple[re.Pattern[str], ...] = tuple(
            _build_flexible_pattern(tok) for tok in self._exact_tokens
        )

    def scrub(self, text: str) -> ScrubResult:
        """Apply all 3 layers of PII redaction and fail closed on any leak."""
        working = text
        exact_count = 0
        label_count = 0
        pattern_count = 0

        # Layer 1a: Exact-value redaction (whitespace-flexible, case-insensitive)
        for pattern in self._exact_patterns:
            working, count = pattern.subn(REDACTED, working)
            exact_count += count

        # Layer 1b: Structured client-header label redaction
        def _replace_label(match: re.Match[str]) -> str:
            nonlocal label_count
            value = match.group("value").strip()
            if not value or value == REDACTED:
                return match.group(0)
            label_count += 1
            return f"{match.group('prefix')}{REDACTED}"

        working = _CLIENT_LABEL_PATTERN.sub(_replace_label, working)

        # Layer 2: Regex pattern safety net
        for _, pattern in _SAFETY_NET_PATTERNS:
            working, count = pattern.subn(REDACTED, working)
            pattern_count += count

        # Layer 3: Fail-closed post-scrub leak verification
        self._verify_no_leaks(working)

        return ScrubResult(
            text=working,
            exact_replacements=exact_count,
            label_replacements=label_count,
            pattern_replacements=pattern_count,
        )

    def _verify_no_leaks(self, scrubbed_text: str) -> None:
        """Raise PIILeakDetectedError if any configured secret or PAN remains."""
        if self._pan and re.search(re.escape(self._pan), scrubbed_text, re.IGNORECASE):
            raise PIILeakDetectedError(
                "Post-scrub verification failed: PAN detected in output. Upload aborted."
            )

        for pattern in self._exact_patterns:
            if pattern.search(scrubbed_text):
                raise PIILeakDetectedError(
                    "Post-scrub verification failed: configured REDACT_VALUES entry "
                    "still present in output. Upload aborted."
                )

        if _PAN_REGEX.search(scrubbed_text):
            raise PIILeakDetectedError(
                "Post-scrub verification failed: PAN-like pattern detected in output. "
                "Upload aborted."
            )
