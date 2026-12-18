"""Personal CLI subscriptions for the single-host, local-board deployment.

The board stores opaque identifiers and a digest of a short-lived pairing code.
Only the vendor CLI authenticates. No provider credential enters this module.
"""
from __future__ import annotations

import hashlib
import os
import re
import secrets
import shutil
import sqlite3
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path

from beeverforge.adapters.board_db import connect, db_path

PROVIDERS = {"codex": "codex", "claude_code": "claude"}
LIFETIME = 600


class Unavailable(RuntimeError):
    """Only fixed, safe messages may reach the panel and ticket history."""


def root() -> Path:
    # Panel and worker share this path with the local board. No per-process switch
    # that could silently turn a personal ticket back into a shared-credential run.
    board = db_path().absolute()
    return board.with_name(board.name + ".personal")


def enabled() -> bool:
    path = root()
    # A missing profile volume must not switch billing back to the service account.
    for candidate in (path, path.with_name(path.name + ".required")):
        try:
            candidate.lstat()
            return True
        except FileNotFoundError:
            pass
    return False


def check_root() -> Path:
    path = root()
    try:
        info = path.lstat()
    except OSError:
        raise Unavailable("Cannot reach the personal profile directory.") from None
    if (path.is_symlink() or not path.is_dir() or info.st_uid != os.getuid()
            or info.st_mode & 0o077):
        raise Unavailable("The account directory requires service ownership and mode 700.")
    return path


def enable() -> None:
    from beeverforge.personal_box import check_host

    if os.environ.get("BEEVERFORGE_IDENTITY") != "oidc":
        raise Unavailable("Configure individual OIDC sign-in before enabling personal accounts.")
    if not db_path().is_absolute():
        raise Unavailable("Use the same absolute board database path for all processes.")
    check_host()
    root().mkdir(mode=0o700, parents=True, exist_ok=True)
    path = check_root()
    path.with_name(path.name + ".required").touch(mode=0o600, exist_ok=True)
    with connect(write=True) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS personal_accounts (
            owner TEXT PRIMARY KEY, provider TEXT, profile TEXT UNIQUE,
            pending TEXT, digest TEXT UNIQUE, expires INTEGER)""")
        db.execute("""CREATE TABLE IF NOT EXISTS personal_tickets (
            project TEXT, ref INTEGER, owner TEXT NOT NULL, provider TEXT NOT NULL,
            profile TEXT NOT NULL, PRIMARY KEY(project,ref))""")


def principal(issuer: str, subject: str) -> str:
    if not issuer or not isinstance(subject, str) or not subject.strip():
        return ""
    return hashlib.sha256((issuer + "\0" + subject).encode()).hexdigest()


def _digest(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def _require(owner: str) -> None:
    if not re.fullmatch("[0-9a-f]{64}", owner):
        raise Unavailable("Sign in with your individual OIDC account.")
    check_root()


def account(owner: str) -> dict:
    _require(owner)
    with connect() as db:
        row = db.execute("SELECT provider FROM personal_accounts WHERE owner=?",
                         (owner,)).fetchone()
    return {"provider": row["provider"] if row else None}


def begin(owner: str, provider: str) -> dict:
    _require(owner)
    if provider not in PROVIDERS:
        raise Unavailable("Choose Codex or Claude Code.")
    code = secrets.token_urlsafe(24)
    with connect(write=True) as db:
        if db.execute("SELECT 1 FROM personal_accounts WHERE owner=? AND profile IS NOT NULL",
                      (owner,)).fetchone():
            raise Unavailable("Disconnect your current subscription before replacing it.")
        db.execute("""INSERT INTO personal_accounts(owner,pending,digest,expires) VALUES(?,?,?,?)
                    ON CONFLICT(owner) DO UPDATE SET pending=excluded.pending,
                    digest=excluded.digest, expires=excluded.expires""",
                   (owner, provider, _digest(code), int(time.time()) + LIFETIME))
    return {"code": code, "expires_in": LIFETIME}


def disconnect(owner: str) -> None:
    _require(owner)
    with connect(write=True) as db:
        row = db.execute("SELECT * FROM personal_accounts WHERE owner=?", (owner,)).fetchone()
        db.execute("DELETE FROM personal_accounts WHERE owner=?", (owner,))
    # Revoke first, even if a filesystem fault prevents local profile removal.
    if row and row["profile"]:
        linked = Account(owner, row["provider"], row["profile"])
        try:
            shutil.rmtree(linked.directory)
        except (OSError, Unavailable):
            raise Unavailable("Disconnected. Ask the operator to remove the old profile.") from None


@dataclass(frozen=True)
class Account:
    owner: str
    provider: str
    profile: str

    @property
    def directory(self) -> Path:
        if self.provider not in PROVIDERS or not re.fullmatch("[0-9a-f]{32}", self.profile):
            raise Unavailable("Invalid personal account.")
        path = check_root() / self.profile
        if path.is_symlink() or not path.is_dir():
            raise Unavailable("Personal profile missing. Reconnect in My account.")
        return path

    def check(self) -> None:
        with connect() as db:
            if not db.execute("""SELECT 1 FROM personal_accounts
                               WHERE owner=? AND provider=? AND profile=?""",
                              (self.owner, self.provider, self.profile)).fetchone():
                raise Unavailable("Original subscription disconnected. Create a new ticket.")


def pair(code: str) -> None:
    """Run only on the user's interactive terminal, never inside an HTTP request."""
    from beeverforge.personal_box import login

    with pairing(code) as linked:
        login(linked)


@contextmanager
def pairing(code: str):
    """Reserve one private home and publish it only after verified provider login."""
    digest = _digest(code)
    nonce = secrets.token_hex(32)
    with connect(write=True) as db:
        row = db.execute("""SELECT owner,pending FROM personal_accounts
                         WHERE digest=? AND expires>?""", (digest, time.time())).fetchone()
        if not row:
            raise Unavailable("Invalid or expired pairing code.")
        # Consume before leaving the transaction. A new request or disconnect
        # while the user is in the browser invalidates this specific attempt.
        db.execute("UPDATE personal_accounts SET digest=? WHERE digest=?", (nonce, digest))
    _require(row["owner"])
    profile = secrets.token_hex(16)
    path = root() / profile
    path.mkdir(mode=0o700)
    linked = Account(row["owner"], row["pending"], profile)
    try:
        yield linked
        with connect(write=True) as db:
            change = db.execute("""UPDATE personal_accounts SET provider=pending,profile=?,
                                pending=NULL,digest=NULL,expires=NULL
                                WHERE owner=? AND digest=? AND expires>?""",
                                (profile, linked.owner, nonce, time.time()))
            if change.rowcount != 1:
                raise Unavailable("Pairing expired or cancelled. Start again on the board.")
    except BaseException:
        shutil.rmtree(path, ignore_errors=True)
        raise


def bind(db: sqlite3.Connection, project: str, ref: int, owner: str, *,
         expected_profile: str = "") -> None:
    """Same transaction as INSERT INTO cards. An unlinked user cannot enqueue a paid run."""
    _require(owner)
    row = db.execute("""INSERT INTO personal_tickets(project,ref,owner,provider,profile)
                     SELECT ?,?,owner,provider,profile FROM personal_accounts
                     WHERE owner=? AND profile IS NOT NULL AND (?='' OR profile=?)""",
                     (project, ref, owner, expected_profile, expected_profile))
    if row.rowcount != 1:
        raise Unavailable("Connect your subscription in My account before opening a ticket.")


def ticket(project: str, issue: str) -> Account:
    from beeverforge.adapters.tracker.local import _number

    check_root()
    with connect() as db:
        row = db.execute("""SELECT owner,provider,profile FROM personal_tickets
                         WHERE project=? AND ref=?""", (project, _number(issue))).fetchone()
    if not row:
        raise Unavailable("No personal subscription bound. Create a new ticket from the board.")
    linked = Account(**dict(row))
    linked.check()
    return linked


_active: ContextVar[Account | None] = ContextVar("personal_ticket", default=None)


def current() -> Account | None:
    return _active.get()


@contextmanager
def for_ticket(project: str, issue: str, sandbox: str = "worktree"):
    if not enabled():
        yield
        return
    if sandbox != "worktree":
        raise Unavailable("Personal subscriptions require a Linux worktree on this board host.")
    from beeverforge.registry import ProjectRegistry
    if ProjectRegistry().get(project).tracker.kind != "local":
        raise Unavailable("Personal subscriptions require a local board.")
    linked = ticket(project, issue)
    token = _active.set(linked)
    try:
        yield
    finally:
        _active.reset(token)


def main() -> None:
    import argparse
    import getpass
    import sys

    parser = argparse.ArgumentParser(description="Personal CLI accounts on the local board host")
    parser.add_argument("command", choices=["enable", "login"])
    args = parser.parse_args()
    try:
        if args.command == "enable":
            enable()
            print("Personal mode enabled. Restart the board and workers together.")
        else:
            if not sys.stdin.isatty() or not sys.stdout.isatty():
                raise Unavailable("Use your own private interactive terminal.")
            check_root()
            pair(getpass.getpass("One-time code from your own BeeverForge account: ").strip())
            print("Connected. Refresh My account on the board.")
    except (Unavailable, OSError, sqlite3.Error) as exc:
        parser.exit(1, (str(exc) if isinstance(exc, Unavailable) else
                        "Cannot open the private board or login program.") + "\n")


if __name__ == "__main__":
    # Keep the exception class identical to the one imported by personal_box.
    from beeverforge.personal import main as run
    run()
