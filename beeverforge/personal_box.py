"""Private Linux execution for a single bound ticket. No secrets in argv or env."""
from __future__ import annotations

import json
import os
import subprocess
from contextvars import ContextVar
from pathlib import Path

from beeverforge import personal

# Only the actual adapter call mounts the private home. A setup script, test,
# or tool command containing the word "codex" must never select a login.
_invoking: ContextVar[str] = ContextVar("personal_invocation", default="")
_HOME = "/home/agent"


def invoke(provider, run, **kwargs):
    if not personal.enabled() and not personal.current():
        return run(**kwargs)
    account = personal.current()
    from beeverforge.adapters.sandbox.worktree import WorktreeSandbox
    if (not account or account.provider != provider
            or not isinstance(getattr(run, "__self__", None), WorktreeSandbox)):
        raise personal.Unavailable("This command has no matching personal worktree.")
    token = _invoking.set(provider)
    try:
        return run(**kwargs)
    finally:
        _invoking.reset(token)


def check_host():
    if not Path("/usr/bin/bwrap").is_file() or os.getuid() == 0:
        raise personal.Unavailable("Use a non-root Linux service with bubblewrap installed.")
    if subprocess.run(_base() + ["/usr/bin/true"], env={}, capture_output=True).returncode:
        raise personal.Unavailable("Cannot create the private Linux workspace.")


def _base() -> list[str]:
    # Deliberately do not bind /, /home, /run, the host temp dir, or all of /etc.
    args = ["/usr/bin/bwrap", "--unshare-all", "--share-net", "--die-with-parent",
            "--clearenv", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
            "--ro-bind", "/usr", "/usr"]
    for name in ("/bin", "/sbin", "/lib", "/lib64"):
        path = Path(name)
        if path.is_symlink():
            args += ["--symlink", os.readlink(name), name]
        elif path.exists():
            args += ["--ro-bind", name, name]
    for name in ("hosts", "resolv.conf", "nsswitch.conf", "ssl", "ca-certificates",
                 "pki", "localtime", "passwd", "group", "ld.so.cache"):
        path = Path("/etc") / name
        if path.exists():
            args += ["--ro-bind", str(path.resolve()), str(path)]
    for key, value in {"PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8",
                       "HOME": _HOME, "USER": "agent", "TERM": "xterm-256color",
                       "CODEX_HOME": _HOME + "/.codex", "CLAUDE_CONFIG_DIR": _HOME + "/.claude",
                       "DOTNET_CLI_HOME": _HOME, "GIT_TERMINAL_PROMPT": "0"}.items():
        args += ["--setenv", key, value]
    return args


def _cli(account: personal.Account) -> list[str]:
    binary = personal.PROVIDERS[account.provider]
    for directory in ("/usr/local/bin", "/usr/bin"):
        path = Path(directory) / binary
        if path.is_file() and path.resolve().is_relative_to("/usr"):
            return [str(path)]
    raise personal.Unavailable("Install the official CLI under /usr on this worker.")


def _private(account: personal.Account) -> list[str]:
    return _base() + ["--bind", str(account.directory), _HOME, "--chdir", _HOME]


def login_command(account: personal.Account) -> list[str]:
    config = ".codex" if account.provider == "codex" else ".claude"
    (account.directory / config).mkdir(mode=0o700, exist_ok=True)
    return _private(account) + _cli(account)


def login(account: personal.Account) -> None:
    auth = ["login", "--device-auth"] if account.provider == "codex" else ["auth", "login"]
    # Inherit only this terminal. Never relay a link, a device code or a token through HTTP.
    print("Sign in to your own subscription using the provider's official CLI.", flush=True)
    if subprocess.run(login_command(account) + auth, env={}).returncode:
        raise personal.Unavailable("Provider sign-in failed. Start again from My account.")
    verify(account)


def verify(account: personal.Account) -> None:
    codex = account.provider == "codex"
    status = ["login", "status"] if codex else ["auth", "status", "--json"]
    try:
        probe = subprocess.run(_private(account) + _cli(account) + status,
                               env={}, capture_output=True, timeout=20, stdin=subprocess.DEVNULL)
        if probe.returncode == 0:
            if codex:
                if b"logged in using chatgpt" in (probe.stdout + probe.stderr).lower().splitlines():
                    return
            else:
                data = json.loads(probe.stdout)
                if (isinstance(data, dict) and data.get("loggedIn") is True
                        and data.get("authMethod") == "claude.ai"
                        and data.get("apiProvider", "firstParty") == "firstParty"
                        and data.get("subscriptionType") in
                        ("pro", "max", "team", "enterprise", "ultra")):
                    return
    except (ValueError, OSError, subprocess.TimeoutExpired):
        pass
    raise personal.Unavailable("Verify your subscription in My account. No shared login was used.")


def command_for(box, workspace, command: str) -> list[str]:
    account = personal.current()
    provider = _invoking.get()
    if provider:
        if not account or account.provider != provider:
            raise personal.Unavailable("Wrong personal subscription.")
        account.check()
        verify(account)
        args = _private(account)
    else:
        args = _base() + ["--dir", _HOME]
    wd = Path(workspace.path).resolve(strict=True)
    private = personal.root().resolve()
    if (wd == Path("/tmp") or private.is_relative_to(wd) or wd.is_relative_to(private)
            or wd.is_relative_to(_HOME) or wd == Path("/home") or wd == Path("/")):
        raise personal.Unavailable("A separate project workspace is required.")
    # Judging a checkout must not make the project's working copy writable.
    mode = "--bind" if wd.is_relative_to(box.root.resolve()) else "--ro-bind"
    args += [mode, str(wd), str(wd), "--chdir", str(wd)]
    if provider:
        for prompt in box._staged:
            if prompt.is_file() and not prompt.is_symlink():
                args += ["--ro-bind", str(prompt), str(prompt)]
    return args + ["--new-session", "/bin/sh", "-c", command]
