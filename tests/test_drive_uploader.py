"""Unit tests for the Google Apps Script Drive webhook uploader."""

from __future__ import annotations

import pytest
import requests

from groww_automation.drive_uploader import AppsScriptDriveUploader, DriveUploadError


class FakeResponse:
    def __init__(self, status_code: int, json_body=None, text_body: str = "", content_type="application/json"):
        self.status_code = status_code
        self._json_body = json_body
        self.text = text_body
        self.headers = {"Content-Type": content_type}

    def json(self):
        if self._json_body is None:
            raise ValueError("Not JSON")
        return self._json_body


class FakeSession:
    def __init__(self, responses: list[FakeResponse | Exception]):
        self._responses = list(responses)
        self.calls: list[dict] = []

    def post(self, url, json=None, timeout=None, allow_redirects=True):
        self.calls.append({"url": url, "json": json, "timeout": timeout})
        nxt = self._responses.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


def test_list_and_upload_created_and_skipped():
    session = FakeSession(
        [
            FakeResponse(200, {"ok": True, "files": ["Groww_CN_2026-12-10_aaaaaa.txt"]}),
            FakeResponse(200, {"ok": True, "status": "created", "fileId": "file_123"}),
            FakeResponse(200, {"ok": True, "status": "skipped", "fileId": "file_123"}),
        ]
    )
    uploader = AppsScriptDriveUploader(
        webhook_url="https://script.google.com/macros/s/demo/exec",
        webhook_secret="super-secret",
        backoff_seconds=0.0,
        session=session,
    )

    existing = uploader.list_existing_files()
    assert existing == {"Groww_CN_2026-12-10_aaaaaa.txt"}
    assert session.calls[0]["json"] == {"secret": "super-secret", "action": "list"}

    res1 = uploader.upload_text_file("Groww_CN_2026-12-12_bbbbbb.txt", "clean text")
    assert res1.status == "created"
    assert res1.file_id == "file_123"

    res2 = uploader.upload_text_file("Groww_CN_2026-12-12_bbbbbb.txt", "clean text")
    assert res2.status == "skipped"


def test_retries_transient_503_and_network_error():
    session = FakeSession(
        [
            requests.ConnectionError("transient"),
            FakeResponse(503, text_body="Service Unavailable"),
            FakeResponse(200, {"ok": True, "files": []}),
        ]
    )
    uploader = AppsScriptDriveUploader(
        webhook_url="https://script.google.com/macros/s/demo/exec",
        webhook_secret="super-secret",
        max_retries=3,
        backoff_seconds=0.0,
        session=session,
    )

    assert uploader.list_existing_files() == set()
    assert len(session.calls) == 3


def test_html_error_page_produces_helpful_permission_hint():
    session = FakeSession(
        [FakeResponse(200, None, text_body="<html>Sign in</html>", content_type="text/html")]
    )
    uploader = AppsScriptDriveUploader(
        webhook_url="https://script.google.com/macros/s/demo/exec",
        webhook_secret="super-secret",
        backoff_seconds=0.0,
        session=session,
    )

    with pytest.raises(DriveUploadError, match="Who has access: Anyone"):
        uploader.list_existing_files()


def test_unauthorized_response_raises_drive_upload_error():
    session = FakeSession([FakeResponse(200, {"ok": False, "error": "Unauthorized."})])
    uploader = AppsScriptDriveUploader(
        webhook_url="https://script.google.com/macros/s/demo/exec",
        webhook_secret="wrong",
        backoff_seconds=0.0,
        session=session,
    )

    with pytest.raises(DriveUploadError, match="Unauthorized"):
        uploader.list_existing_files()
