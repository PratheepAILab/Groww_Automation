"""Google Apps Script Web App webhook client for uploading sanitized .txt files."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Literal

import requests


class DriveUploadError(RuntimeError):
    """Raised when communicating with the Google Apps Script webhook fails."""


@dataclass(frozen=True)
class UploadResult:
    """Outcome of uploading a single sanitized contract note to Drive."""

    filename: str
    status: Literal["created", "skipped"]
    file_id: str | None = None


_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


class AppsScriptDriveUploader:
    """HTTP client for the Groww_Sanitized Google Apps Script Web App webhook."""

    def __init__(
        self,
        *,
        webhook_url: str,
        webhook_secret: str,
        timeout_seconds: int = 30,
        max_retries: int = 3,
        backoff_seconds: float = 1.5,
        session: requests.Session | None = None,
    ) -> None:
        if not webhook_url.startswith("https://"):
            raise DriveUploadError("DRIVE_WEBHOOK_URL must use HTTPS.")
        if not webhook_secret:
            raise DriveUploadError("WEBHOOK_SECRET must not be empty.")

        self._webhook_url = webhook_url
        self._webhook_secret = webhook_secret
        self._timeout_seconds = timeout_seconds
        self._max_retries = max(1, max_retries)
        self._backoff_seconds = backoff_seconds
        self._session = session or requests.Session()

    def _post_json(self, payload: dict) -> dict:
        """Send an authenticated JSON request to Apps Script with retries."""
        body = {"secret": self._webhook_secret, **payload}
        last_error: Exception | None = None

        for attempt in range(1, self._max_retries + 1):
            try:
                response = self._session.post(
                    self._webhook_url,
                    json=body,
                    timeout=self._timeout_seconds,
                    allow_redirects=True,
                )
            except requests.RequestException as exc:
                last_error = exc
                if attempt < self._max_retries:
                    time.sleep(self._backoff_seconds * attempt)
                    continue
                raise DriveUploadError(
                    f"Network error calling Drive webhook ({type(exc).__name__})."
                ) from None

            if response.status_code in _RETRYABLE_STATUS_CODES and attempt < self._max_retries:
                time.sleep(self._backoff_seconds * attempt)
                continue

            if response.status_code >= 400:
                raise DriveUploadError(
                    f"Drive webhook returned HTTP {response.status_code}."
                )

            try:
                data = response.json()
            except ValueError:
                content_type = response.headers.get("Content-Type", "unknown")
                raise DriveUploadError(
                    "Drive webhook returned non-JSON response "
                    f"(Content-Type: {content_type}). Verify the Apps Script Web App "
                    "is deployed with 'Who has access: Anyone'."
                ) from None

            if not isinstance(data, dict):
                raise DriveUploadError("Drive webhook returned unexpected JSON shape.")

            if not data.get("ok"):
                err_msg = str(data.get("error") or "Unknown Apps Script error")
                raise DriveUploadError(f"Drive webhook rejected request: {err_msg}")

            return data

        raise DriveUploadError(
            f"Drive webhook failed after {self._max_retries} attempts "
            f"({type(last_error).__name__ if last_error else 'unknown'})."
        )

    def list_existing_files(self) -> set[str]:
        """Fetch the set of filenames currently stored in Groww_Sanitized."""
        data = self._post_json({"action": "list"})
        files = data.get("files", [])
        if not isinstance(files, list):
            raise DriveUploadError("Drive webhook 'list' response missing 'files' list.")
        return {str(name) for name in files if isinstance(name, str)}

    def upload_text_file(self, filename: str, content: str) -> UploadResult:
        """Upload a sanitized .txt contract note (idempotent on filename)."""
        data = self._post_json(
            {
                "action": "upload",
                "filename": filename,
                "content": content,
            }
        )
        status = data.get("status")
        if status not in ("created", "skipped"):
            raise DriveUploadError(
                f"Drive webhook returned unexpected upload status: {status!r}"
            )
        file_id = data.get("fileId")
        return UploadResult(
            filename=filename,
            status=status,
            file_id=str(file_id) if file_id else None,
        )
