"""Owner-scoped browser sign-in using the official Codex SDK and its stdio transport."""
from __future__ import annotations

import asyncio
import math
import re
import secrets
import time
from contextlib import suppress
from dataclasses import dataclass, field

from beeverforge import personal, personal_box

DEVICE_URL = "https://auth.openai.com/codex/device"
MAX_ACTIVE = 8
START_SECONDS = 45
# Allow time to verify the saved login before the board's reservation expires.
LOGIN_SECONDS = personal.LIFETIME - 30


def _client(account: personal.Account):
    # Optional on shared-login deployments. Keep the installed CLI in the exact
    # same bubblewrap home and clear environment used for subsequent ticket work.
    from openai_codex import AsyncCodex, CodexConfig

    command = personal_box.login_command(account) + ["app-server", "--listen", "stdio://"]
    return AsyncCodex(CodexConfig(
        client_name="beeverforge", client_title="BeeverForge", experimental_api=False,
        launch_args_override=tuple(command),
    ))


@dataclass
class Attempt:
    key: str = field(default_factory=lambda: secrets.token_urlsafe(24), repr=False)
    deadline: float = field(default_factory=lambda: time.monotonic() + LOGIN_SECONDS)
    code: str = field(default="", repr=False)
    task: asyncio.Task | None = field(default=None, repr=False)

    async def authenticate(self, account: personal.Account) -> None:
        client = await asyncio.to_thread(_client, account)
        try:
            async with asyncio.timeout(START_SECONDS):
                handle = await client.login_chatgpt_device_code()
            try:
                if (handle.verification_url != DEVICE_URL
                        or not re.fullmatch(r"[A-Za-z0-9-]{6,32}", handle.user_code)):
                    raise ValueError("Unexpected device challenge")
                self.code = handle.user_code
                completion = await handle.wait()
                if completion.login_id != handle.login_id or not completion.success:
                    raise ValueError("Provider did not confirm this login")
            except BaseException:
                self.code = ""
                with suppress(Exception):
                    await asyncio.wait_for(handle.cancel(), timeout=3)
                raise
        finally:
            self.code = ""
            await client.close()
        # The notification alone is insufficient. Confirm that the worker's CLI
        # can actually use this profile as ChatGPT, without an API key.
        await asyncio.to_thread(personal_box.verify, account)

    async def run(self, owner: str) -> str:
        try:
            async with asyncio.timeout(LOGIN_SECONDS):
                # The server consumes the one-use board reservation internally.
                # Only the official device challenge ever reaches the browser.
                reservation = personal.begin(owner, "codex")
                with personal.pairing(reservation["code"]) as account:
                    await self.authenticate(account)
            return "linked"
        except TimeoutError:
            return "expired"
        except Exception:
            # SDK exceptions may include the original challenge or provider response.
            return "failed"
        finally:
            self.code = ""

    def status(self) -> dict:
        if self.task and self.task.done():
            return {"state": "cancelled" if self.task.cancelled() else self.task.result()}
        remaining = math.ceil(self.deadline - time.monotonic())
        # Hide the challenge immediately, but report expiry only after the SDK
        # has closed and the temporary profile has been discarded.
        if self.code and remaining > 0:
            return {"state": "waiting", "verification_url": DEVICE_URL,
                    "user_code": self.code, "expires_in": remaining}
        return {"state": "starting" if remaining > 0 else "closing"}


class BrowserSignIns:
    """One in-memory challenge per signed-in owner on this single-host panel."""

    def __init__(self):
        self.active: dict[str, Attempt] = {}

    def start(self, owner: str) -> dict:
        current = self.active.get(owner)
        if current and current.task and not current.task.done():
            raise personal.Unavailable("A sign-in is already open. Cancel it before retrying.")
        if sum(not a.task.done() for a in self.active.values() if a.task) >= MAX_ACTIVE:
            raise personal.Unavailable("All sign-in slots are busy. Try again shortly.")
        attempt = Attempt()
        self.active[owner] = attempt
        attempt.task = asyncio.create_task(attempt.run(owner))
        loop = asyncio.get_running_loop()
        attempt.task.add_done_callback(
            lambda _: loop.call_later(LOGIN_SECONDS, self._forget, owner, attempt))
        return {"attempt": attempt.key, "state": "starting"}

    def _forget(self, owner: str, attempt: Attempt) -> None:
        if self.active.get(owner) is attempt:
            self.active.pop(owner)

    def find(self, owner: str, key: str) -> Attempt:
        attempt = self.active.get(owner)
        if not attempt or not key or key != attempt.key:
            raise personal.Unavailable("Sign-in ended. Start again from My account.")
        return attempt

    async def stop(self, owner: str) -> None:
        attempt = self.active.get(owner)
        if attempt and attempt.task:
            if not attempt.task.done() and not attempt.task.cancelling():
                attempt.task.cancel()
            with suppress(asyncio.CancelledError):
                await asyncio.shield(attempt.task)
            if self.active.get(owner) is attempt:
                self.active.pop(owner)

    async def close(self) -> None:
        await asyncio.gather(*(self.stop(owner) for owner in list(self.active)))
