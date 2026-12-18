"""Real signed panel logins and local boards. Provider simulations never call a model."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from beeverforge import personal as accounts
from beeverforge import personal_box as box
from beeverforge.adapters.agent import registry
from beeverforge.adapters.agent.base import AgentContext
from beeverforge.adapters.reviewer.base import ReviewInput
from beeverforge.adapters.sandbox.base import Workspace
from beeverforge.adapters.sandbox.worktree import WorktreeSandbox
from beeverforge.adapters.tracker.local import LocalTracker
from beeverforge.api import app as panel
from beeverforge.contracts import JobState, Ticket
from beeverforge.runtime.temporal import activities
from beeverforge.runtime.temporal.io import CiRepairInput, ReviewPassInput, RunJobInput
from tests.test_panel_project_permissions import site as panel_site


@pytest.fixture
def site(tmp_path, monkeypatch):
    yield from panel_site.__wrapped__(tmp_path, monkeypatch)

API = "/api/me/subscription"


def _client(site, sub):
    # Deliberately identical verified emails; only issuer + sub can distinguish them.
    token = site.issuer.token(groups=["alfa"], sub=sub)
    return TestClient(panel.app, headers={"Authorization": "Bearer " + token})


@pytest.fixture
def users(site, monkeypatch):
    monkeypatch.setattr(box, "check_host", lambda: None)
    accounts.enable()
    monkeypatch.setattr(box, "login", lambda a: (a.directory / "marker").write_text(a.owner))
    return _client(site, "one"), _client(site, "two")


def _connect(user, provider="codex"):
    r = user.post(API, json={"action": "connect", "provider": provider})
    assert r.status_code == 200, r.text
    assert "no-store" in r.headers["cache-control"]
    code = r.json()["code"]
    accounts.pair(code)
    assert user.post(API, json={"action": "status"}).json() == {"provider": provider}
    return code


def _create(user, project="a"):
    return user.post("/api/act/card_create", json={"params": {
        "project": project, "title": "Test ticket", "body": "author: someone else"}})


def test_disabled(site):
    user = site.client("alfa")
    assert "personal_accounts" not in user.get("/api/whoami").json()
    assert user.post(API, json={"action": "status"}).status_code == 404
    assert _create(user).is_success


def test_one_time_and_cancel(users, monkeypatch):
    a, b = users
    assert a.get("/api/whoami").json()["personal_accounts"]
    assert a.post(API, json={"action": "connect", "provider": "api"}).status_code == 400
    assert a.post(API, json={"action": "status", "owner": "two"}).status_code == 422
    assert TestClient(panel.app).post(API, json={"action": "status"}).status_code == 401
    code = _connect(a)
    with pytest.raises(accounts.Unavailable):
        accounts.pair(code)
    assert b.post(API, json={"action": "status"}).json()["provider"] is None
    code = b.post(API, json={"action": "connect", "provider": "codex"}).json()["code"]
    monkeypatch.setattr(box, "login", lambda a: b.post(API, json={"action": "disconnect"}))
    with pytest.raises(accounts.Unavailable):
        accounts.pair(code)
    assert b.post(API, json={"action": "status"}).json()["provider"] is None
    code = b.post(API, json={"action": "connect", "provider": "codex"}).json()["code"]
    monkeypatch.setattr(accounts.time, "time", lambda: 1e12)
    with pytest.raises(accounts.Unavailable):
        accounts.pair(code)


def test_personal_ticket_cannot_be_reassigned(users, site):
    a, b = users
    assert not _create(a).is_success
    assert a.get("/api/board/a").json()["cards"] == []
    _connect(a)
    _connect(b, "claude_code")
    assert _create(a, "omega").status_code == 403
    assert _create(a).is_success
    assert _create(b).is_success
    assert accounts.ticket("a", "#1").owner == accounts.principal(site.issuer.issuer, "one")
    assert accounts.ticket("a", "2").owner == accounts.principal(site.issuer.issuer, "two")
    assert b.post("/api/act/card_edit", json={"params": {
        "project": "a", "issue": "1", "title": "changed"}}).status_code == 403
    old = accounts.ticket("a", "1").directory
    assert a.post(API, json={"action": "disconnect"}).is_success
    assert not old.exists()
    _connect(a, "claude_code")
    for func, inp in [
        (activities._do_run_job, RunJobInput(project="a", issue="1", sandbox="worktree")),
        (activities._run_review_pass, ReviewPassInput(project="a", issue="1", pr_url="x",
                                                      sandbox="worktree")),
        (activities._run_ci_repair, CiRepairInput(project="a", issue="1", pr_url="x",
                                                 sandbox="worktree")),
        (activities._do_run_job, RunJobInput(project="a", issue="2", sandbox="container")),
        (activities._do_run_job, RunJobInput(project="a", issue="99", sandbox="worktree")),
    ]:
        result = func(inp)
        assert result.state == JobState.ON_HOLD and result.merge_refused
    assert accounts.ticket("a", "2").provider == "claude_code"
    with pytest.raises(accounts.Unavailable):
        registry.build_executor()


def test_activity_review_repair_and_split_keep_original_provider(users, monkeypatch):
    member, other = users
    _connect(member, "claude_code")
    _connect(other)
    assert _create(member).is_success
    bound = accounts.ticket("a", "1")
    child = LocalTracker("a").create_ticket(title="split", body="", personal_id=bound.owner,
                                            expected_profile=bound.profile)
    assert accounts.ticket("a", child) == bound
    assert not accounts.current()
    monkeypatch.setenv("BEEVERFORGE_HARNESS_EXECUTOR", "codex")

    class Observed(Exception):
        pass

    def observed(*args, **kwargs):
        assert accounts.current() == bound
        assert registry.harness_kind() == "claude_code"
        raise Observed

    monkeypatch.setattr(activities, "_runner_view", observed)
    monkeypatch.setattr(activities, "_ref_repo", lambda *args: ("a", "1"))
    for func, inp in [
        (activities._do_run_job, RunJobInput(project="a", issue="1", sandbox="worktree")),
        (activities._run_review_pass, ReviewPassInput(project="a", issue=child, pr_url="x",
                                                      sandbox="worktree")),
        (activities._run_ci_repair, CiRepairInput(project="a", issue="1", pr_url="x",
                                                 sandbox="worktree")),
    ]:
        with pytest.raises(Observed):
            func(inp, **({"ci_log": "fix"} if isinstance(inp, CiRepairInput) else {}))
        assert accounts.current() is None
    member.post(API, json={"action": "disconnect"})
    _connect(member)
    with pytest.raises(accounts.Unavailable):
        LocalTracker("a").create_ticket(title="late", body="", personal_id=bound.owner,
                                        expected_profile=bound.profile)
    assert len(member.get("/api/board/a").json()["cards"]) == 2


def test_missing_profile_storage_never_restores_shared_billing(users):
    member, _ = users
    _connect(member)
    assert _create(member).is_success
    accounts.root().rename(accounts.root().with_suffix(".offline"))
    assert accounts.enabled()
    result = activities._do_run_job(RunJobInput(project="a", issue="1", sandbox="worktree"))
    assert result.state == JobState.ON_HOLD and result.merge_refused


def test_pairing_refuses_failed_login_and_discards_directory(users, monkeypatch):
    a, _ = users
    code = a.post(API, json={"action": "connect", "provider": "codex"}).json()["code"]

    def reject(account):
        raise accounts.Unavailable("Subscription required")

    monkeypatch.setattr(box, "login", reject)
    with pytest.raises(accounts.Unavailable):
        accounts.pair(code)
    assert not list(accounts.root().iterdir())
    assert a.post(API, json={"action": "status"}).json()["provider"] is None


@pytest.mark.parametrize("provider", ["codex", "claude_code"])
def test_provider_probe_rejects_non_subscription(users, provider, monkeypatch):
    _connect(users[0], provider)
    assert _create(users[0]).is_success
    account = accounts.ticket("a", "1")
    monkeypatch.setattr(box, "_cli", lambda a: ["test"])
    for output in (b"Logged in using an API key",
                   b'{"loggedIn":true,"authMethod":"api_key","subscriptionType":"pro"}',
                   b'{"loggedIn":false,"authMethod":"claude.ai","subscriptionType":"max"}'):
        monkeypatch.setattr(box.subprocess, "run",
                            lambda *a, out=output, **k: subprocess.CompletedProcess([], 0, out, b""))
        with pytest.raises(accounts.Unavailable):
            box.verify(account)


@pytest.mark.skipif(not shutil.which("bwrap") or getattr(os, "getuid", int)() == 0,
                    reason="needs Linux user namespaces")
def test_two_parallel_private_clis(users, monkeypatch, tmp_path):
    # Exercise the actual bwrap mount boundary, command builder, adapter and stream parser.
    a, b = users
    _connect(a)
    _connect(b, "claude_code")
    assert _create(a).is_success and _create(b).is_success
    before = box._base
    overrides = ["--tmpfs", "/usr/local/bin", "--ro-bind", sys.base_prefix, "/opt/test-python"]
    for name in ["codex", "claude"]:
        file = tmp_path / ("mock-" + name)
        file.write_text("""#!/opt/test-python/bin/python3
import json, os, sys, pathlib
home = pathlib.Path.home()
who = (home / "marker").read_text()
assert not {"ANTHROPIC_API_KEY", "OPENAI_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"} & os.environ.keys()
action = sys.argv[1]
if action == 'auth':
    print('{"loggedIn":true,"authMethod":"claude.ai","subscriptionType":"pro"}')
elif action == 'login':
    print("Logged in using ChatGPT", file=sys.stderr)
else:
    assert action in ("exec", "-p")
    if action == "exec":
        assert 'forced_login_method="chatgpt"' in sys.argv
    else:
        assert '--setting-sources' in sys.argv
    if (home / "review").exists():
        who = json.dumps(dict(decision="approved",score=1,summary=who))
    if action == 'exec':
        print(json.dumps(dict(type="item.completed",item=dict(type="agent_message",text=who))))
    else:
        print(json.dumps(dict(type="result",subtype="success",result=who)))
""")
        file.chmod(0o700)
        overrides.extend(["--ro-bind", str(file), "/usr/local/bin/" + name])
    monkeypatch.setattr(box, "_base", lambda: before() + overrides)
    monkeypatch.setattr(box, "_cli", lambda a: [accounts.PROVIDERS[a.provider]])
    monkeypatch.setenv("BEEVERFORGE_HARNESS_EXECUTOR", "unknown")
    monkeypatch.setenv("BEEVERFORGE_EXECUTOR_MODEL", "wrong")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "test")
    monkeypatch.setattr("beeverforge.adapters.agent.claude_code._load_agent_token_pool",
                        lambda: pytest.fail("shared credentials consulted"))

    def exercise(issue):
        with accounts.for_ticket("a", issue):
            who = accounts.current()
            for role in ("techlead", "executor", "reviewer", "product"):
                assert registry.harness_kind(None, role) == who.provider
                assert registry.model_for(None, role) is None
            reviewer = registry.build_reviewer()
            agent = registry.build_executor()
            tree = tmp_path / issue
            tree.mkdir()
            sb = WorktreeSandbox(root=tree)
            ws = Workspace(path=tree, branch="job", base_branch="main")
            code, output = sb.run(workspace=ws, command='test ! -f "$HOME/marker"', timeout=5)
            assert code == 0, output
            result = agent.ask(sandbox=sb, workspace=ws, prompt="hello")
            assert result.ok, result.raw_output
            assert result.summary == who.owner
            ticket = Ticket(id=issue, repo="a", title="Synthetic ticket", objective="Check me")
            ctx = AgentContext(ticket=ticket)
            for turn in (agent.plan, agent.execute):
                response = turn(sandbox=sb, workspace=ws, context=ctx)
                assert response.ok and response.summary == who.owner, response.raw_output
            (who.directory / "review").touch()
            review = reviewer.review(sandbox=sb, workspace=ws,
                                     review_input=ReviewInput(ticket=ticket, diff="change"))
            assert review.decision == "approved" and review.summary == who.owner, review.summary
            assert not Path(tree, ".beeverforge-codex-last-message").exists()
            return result.summary

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(exercise, ("1", "2"))
    assert first != second
    assert accounts.current() is None
