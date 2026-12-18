"""Browser subscription enrollment on temporary boards using signed OIDC identities."""
from __future__ import annotations

import asyncio
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from beeverforge import personal, personal_box
from beeverforge.api import app as panel
from beeverforge.api import device_login
from tests.test_panel_project_permissions import site as panel_site

API = "/api/me/subscription"


class Provider:
    """A device handle with the official SDK's public methods, no real credentials."""

    def __init__(self):
        self.approval = threading.Event()
        self.cancelled = False
        self.closed = False
        self.login_id = "this-login"
        self.verification_url = device_login.DEVICE_URL
        self.user_code = "TEST-1234"
        self.result = SimpleNamespace(success=True, login_id=self.login_id)

    async def login_chatgpt_device_code(self):
        return self

    async def wait(self):
        while not self.approval.is_set():
            await asyncio.sleep(0.01)
        return self.result

    async def cancel(self):
        self.cancelled = True

    async def close(self):
        self.closed = True


@pytest.fixture
def board(tmp_path, monkeypatch):
    fixture = panel_site.__wrapped__(tmp_path, monkeypatch)
    site = next(fixture)
    monkeypatch.setattr(personal_box, "check_host", lambda: None)
    personal.enable()
    provider = Provider()
    verified = []
    monkeypatch.setattr(device_login, "_client", lambda account: provider)
    monkeypatch.setattr(personal_box, "verify", verified.append)

    def auth(sub):
        return {"Authorization": "Bearer " + site.issuer.token(groups=["alfa"], sub=sub)}

    with TestClient(panel.app, base_url="https://board.example", headers=auth("a")) as client:
        yield SimpleNamespace(client=client, provider=provider, verified=verified, other=auth("b"))
    fixture.close()


def start(board):
    response = board.client.post(API, json={"action": "browser_start", "provider": "codex"})
    assert response.status_code == 200, response.text
    return response.json()["attempt"]


def wait_for(board, attempt, expected):
    deadline = time.monotonic() + 5
    while True:
        response = board.client.post(API, json={"action": "browser_status", "attempt": attempt})
        assert "no-store" in response.headers["cache-control"]
        assert response.status_code == 200, response.text
        if response.json()["state"] == expected:
            return response.json()
        assert time.monotonic() < deadline, response.text
        time.sleep(.02)


def test_browser_link_verifies_cli_and_pins_real_card(board):
    client = board.client
    key = start(board)
    waiting = wait_for(board, key, "waiting")
    assert waiting["user_code"] == board.provider.user_code
    assert waiting["verification_url"] == device_login.DEVICE_URL
    assert 0 < waiting["expires_in"] <= personal.LIFETIME
    assert not board.verified
    assert client.post(API, json={"action": "status"}).json() == {
        "provider": None, "browser_pending": True}
    assert client.post(API, json={"action": "browser_start", "provider": "codex"}).is_error
    board.provider.approval.set()
    assert wait_for(board, key, "linked") == {"state": "linked"}
    assert board.provider.closed and not board.provider.cancelled
    assert client.post(API, json={"action": "status"}).json() == {"provider": "codex"}
    assert client.post(API, headers=board.other, json={"action": "status"}).json() == {
        "provider": None}
    created = client.post("/api/act/card_create", json={
        "params": {"project": "a", "title": "A browser-linked card"}})
    assert created.is_success, created.text
    assert board.verified == [personal.ticket("a", "1")]
    assert client.post(API, json={"action": "browser_start", "provider": "codex"}).is_error
    assert client.post(API, json={"action": "disconnect"}).is_success
    assert not list(personal.root().iterdir())


def test_owner_and_attempt_required_for_device_code(board):
    key = start(board)
    wait_for(board, key, "waiting")
    for action in ("browser_status", "browser_cancel"):
        for headers, value in [(board.other, key), ({}, "other-attempt")]:
            r = board.client.post(API, headers=headers, json={"action": action, "attempt": value})
            assert r.is_error and board.provider.user_code not in r.text
    assert not board.provider.cancelled
    assert board.client.post(API, json={"action": "browser_cancel", "attempt": key}).is_success
    assert board.provider.cancelled and board.provider.closed
    assert not list(personal.root().iterdir())
    assert not board.verified
    assert board.client.post(API, json={"action": "browser_status", "attempt": key}).is_error


@pytest.mark.parametrize("failure", ["denied", "wrong_login", "wrong_site", "expired",
                                     "unverified", "sdk_failure"])
def test_no_credential_or_profile_after_failure(board, monkeypatch, failure):
    provider = board.provider
    if failure == "denied":
        provider.result.success = False
    if failure == "wrong_login":
        provider.result.login_id = "someone-else"
    if failure == "wrong_site":
        provider.verification_url = "https://auth.openai.com.example/codex/device"
    if failure == "expired":
        monkeypatch.setattr(device_login, "LOGIN_SECONDS", 2)
    if failure == "unverified":
        def reject(account):
            raise personal.Unavailable("No valid ChatGPT login")
        monkeypatch.setattr(personal_box, "verify", reject)
    if failure == "sdk_failure":
        async def fail():
            raise RuntimeError("Don't leak this SDK response " + provider.user_code)
        provider.login_chatgpt_device_code = fail
    key = start(board)
    if failure == "expired":
        wait_for(board, key, "waiting")
    else:
        provider.approval.set()
    expected = "expired" if failure == "expired" else "failed"
    assert wait_for(board, key, expected) == {"state": expected}
    assert provider.closed
    assert not list(personal.root().iterdir())
    assert board.client.post(API, json={"action": "status"}).json() == {"provider": None}


def test_rejects_non_oidc_cross_site_or_plaintext_and_unsupported_flows(board):
    request = {"action": "browser_start", "provider": "codex"}
    assert board.client.post(API, headers={"Sec-Fetch-Site": "cross-site"},
                             json=request).status_code == 403
    assert board.client.post("http://external.test" + API, json=request).status_code == 403
    assert board.client.post(API, json=dict(request, provider="claude_code")).status_code == 400
    assert board.client.post(API, json=dict(request, token="forbidden")).status_code == 422
    assert TestClient(panel.app).post(API, json=request).status_code == 401
    assert not list(personal.root().iterdir())


def test_panel_shutdown_reaps_pending_device_login(board):
    wait_for(board, start(board), "waiting")
    board.client.portal.call(panel._browser_signins.close)
    assert board.provider.closed and board.provider.cancelled
    assert not list(personal.root().iterdir())
