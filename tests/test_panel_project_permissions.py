"""Exercise signed identities against real panel routes and temporary local boards."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from beeverforge.adapters.board_setup.local import LocalBoardSetup
from beeverforge.api import app as panel
from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.identity import oidc
from beeverforge.policy import project_access
from beeverforge.registry import ProjectRegistry
from tests.test_sso_is_a_row_the_core_ships import CLIENT, Issuer, flight_of


@pytest.fixture
def site(tmp_path, monkeypatch):
    oidc.reset_cache()
    issuer = Issuer("https://sso.example/application/o/forge/")
    monkeypatch.setenv("BEEVERFORGE_IDENTITY", "oidc")
    monkeypatch.setenv(oidc.ISSUER_ENV, issuer.issuer)
    monkeypatch.setenv(oidc.CLIENT_ID_ENV, CLIENT)
    monkeypatch.setattr(oidc, "_http_json", issuer.fetch)
    monkeypatch.setattr(oidc, "_http_post_form", issuer.post)
    policy = tmp_path / "access.json"
    policy.write_text(json.dumps({
        "admin_groups": ["ops"], "shared_read_only": ["omega"],
        "teams": {"alfa": ["a", "omega"], "bravo": ["b"], "charlie": ["c"], "delta": ["d"]},
    }))
    monkeypatch.setenv(project_access.ACCESS_FILE, str(policy))
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    registry = ProjectRegistry()
    for name in ["a", "b", "c", "d", "omega", "unassigned"]:
        project = Project(name=name, repo_path=str(tmp_path / name),
                          product=ProductConfig(docs_repo=f"{name}/docs"),
                          tracker=ProviderRef(kind="local", repo=name, options={}))
        registry.add(project)
        LocalBoardSetup().create(project=project, owner="", title=name, token=None)
    monkeypatch.setattr(panel, "_box_health", lambda p: {"state": "proven"})

    def client(*groups):
        token = issuer.token(groups=list(groups))
        return TestClient(panel.app, headers={"Authorization": "Bearer " + token})

    yield SimpleNamespace(client=client, issuer=issuer, policy=policy)
    oidc.reset_cache()


def test_documented_policy_grants_twenty_brands_and_shared_read_only(site):
    example = Path(__file__).parents[1] / "docs" / "project-access.example.json"
    site.policy.write_bytes(example.read_bytes())
    policy = project_access.load_policy()
    assert len({p for projects in policy.teams.values() for p in projects}) == 20
    registry = ProjectRegistry()
    for name in "efghijklmnopqrst":
        registry.add(Project(name=name, repo_path=f"/example/{name}",
                             tracker=ProviderRef(kind="local", repo=name, options={})))
    for team, allowed in policy.teams.items():
        client = site.client(team)
        assert client.get("/api/whoami").json()["read_only_projects"] == ["omega"]
        reply = client.get("/api/projects")
        assert {p["name"] for p in reply.json()} == set(allowed) | {"omega"}


@pytest.mark.parametrize(("group", "brand"), [
    ("alfa", "a"), ("bravo", "b"), ("charlie", "c"), ("delta", "d"),
])
def test_project_lists_and_direct_board_reads(site, group, brand):
    client = site.client(group)
    for prefix in ["/api", "/api/v1"]:
        for path in ("/projects", "/product/projects"):
            response = client.get(prefix + path)
            assert response.status_code == 200, response.text
            assert {r["name"] for r in response.json()} == {brand, "omega"}
        assert client.get(f"{prefix}/board/{brand}").status_code == 200
        assert client.get(f"{prefix}/board/omega").status_code == 200
        assert client.get(f"{prefix}/board/unassigned?card=1").status_code == 403
    assert client.get("/api/whoami").json()["read_only_projects"] == ["omega"]


@pytest.mark.parametrize("groups", [[], ["other"], ["floor"], ["product"], {"alfa": 1}, [7]])
def test_unassigned_people_cannot_even_read_omega(site, groups):
    token = site.issuer.token(groups=groups)
    client = TestClient(panel.app, headers={"Authorization": "Bearer " + token})
    assert client.get("/api/board/omega").status_code == 403


def test_authentik_callback_and_denied_login(site):
    for group, status in [("unknown", 403), ("alfa", 302)]:
        client = TestClient(panel.app)
        client.get("/auth/login", follow_redirects=False)
        flight = flight_of(client)
        site.issuer.answer = {"id_token": site.issuer.token(nonce=flight["n"], groups=[group])}
        reply = client.get(f"/auth/callback?code=sample&state={flight['s']}",
                           follow_redirects=False)
        assert reply.status_code == status, reply.text
        assert (oidc.TOKEN_COOKIE in client.cookies) == (group == "alfa")
        if group == "alfa":
            assert client.get("/api/board/omega").status_code == 200
            assert client.get("/api/board/b").status_code == 403


def test_missing_or_invalid_config_never_restores_legacy_access(site, monkeypatch):
    client = site.client("alfa")
    site.policy.unlink()
    assert client.get("/api/projects").status_code == 503
    for data in ["{", "{}", '{"teams": {}, "teams": {}}', '{"teams": "all"}']:
        site.policy.write_text(data)
        assert client.get("/api/projects").status_code == 503
    monkeypatch.setenv("BEEVERFORGE_IDENTITY", "local")
    assert client.get("/api/projects").status_code in (401, 403, 503)


def test_team_union_operator_and_existing_area_scopes(site):
    client = site.client("alfa", "bravo")
    assert {p["name"] for p in client.get("/api/projects").json()} == {"a", "b", "omega"}
    assert len(site.client("ops").get("/api/projects").json()) == 6
    assert site.client("alfa", "product").get("/api/projects").status_code == 403
    assert site.client("alfa", "floor").get("/api/product/projects").status_code == 403


def test_one_product_cannot_span_two_access_levels(site):
    registry = ProjectRegistry()
    registry.add(Project(name="other", repo_path="/example/other",
                         product=ProductConfig(docs_repo="a/docs"),
                         tracker=ProviderRef(kind="local", repo="other", options={})))
    assert site.client("alfa").get("/api/product/projects").status_code == 503
    assert site.client("bravo").get("/api/product/projects").status_code == 200
    assert site.client("ops").get("/api/product/projects").status_code == 200


def test_actions_on_real_boards_reject_other_projects_and_shared_writes(site):
    client = site.client("alfa")
    for name, expected in [("b", 403), ("omega", 403), ("a", 200)]:
        reply = client.post("/api/act/card_create",
                            json={"params": {"project": name, "title": "Our ticket"}})
        assert reply.status_code == expected, reply.text
    operator = site.client("ops")
    assert operator.get("/api/board/a").json()["cards"][0]["title"] == "Our ticket"
    for name in ["b", "omega"]:
        assert operator.get(f"/api/board/{name}").json()["cards"] == []
    for action, params in [
        ("merge", {"issue": "1"}), ("pr_merge", {"pr": "1"}),
        ("people_invite", {"person": "user"}), ("enable", {}),
        ("card_move", {"issue": "1", "column": "Done"}),
        ("approve_prod", {"issue": "1", "version": "1", "approver": "user", "password": "x"}),
    ]:
        if action != "people_invite":
            params["project"] = "a"
        assert client.post("/api/act/" + action, json={"params": params}).status_code == 403


def test_project_paths_and_global_operations_fail_closed(site):
    client = site.client("alfa")
    for path in ("board/b?pr=1", "v1/board/b", "floor/b", "floor?project=b", "loops/b",
                 "metrics?project=b",
                 "jobs/b/1/stream", "jobs/b/1/events", "jobs/b/1/detail", "messages/b",
                 "product/b/documents", "product/b/search?q=x", "projects/b/memory",
                 "preview/b/1", "address", "coordinator/messages", "factory/b"):
        assert client.get("/api/" + path).status_code == 403, path
    for path in ("jobs", "temporal/jobs", "projects", "projects/a/enabled", "promote/a/1",
                 "projects/omega/scan", "product/omega/attachments", "messages/b/answer",
                 "preview/b/1/start", "temporal/act/b/1", "temporal/approve/a/1"):
        assert client.post("/api/" + path, json={"project": "b"}).status_code == 403, path


def test_aggregate_reads_filter_before_reporting_and_leave_cache_intact(site, monkeypatch):
    from beeverforge import floor
    from beeverforge.api import metrics_view
    from beeverforge.floor.ladder import FloorInputs

    jobs = [{"project": name, "issue": "1", "title": name + "-ticket", "state": "running"}
            for name in ["a", "b", "omega"]]
    tv = SimpleNamespace(connect=AsyncMock(), list_jobs=AsyncMock(return_value=jobs))
    monkeypatch.setattr(panel, "_temporal", lambda: (tv, "engine", "default"))
    monkeypatch.setattr(panel, "_stamp_the_acceptances", AsyncMock())
    source = FloorInputs(jobs=jobs, projects=[{"name": name, "enabled": True}
                                              for name in ["a", "b", "omega"]],
                         intake={"known": True, "watchers": {"b-ticket": {}}})
    monkeypatch.setattr(floor, "gather", AsyncMock(return_value=source))
    monkeypatch.setattr(metrics_view, "scan_all_or_raise",
                        lambda _: [{"pk": name, "kind": "agent_run"} for name in ["a", "b"]])
    client = site.client("alfa")
    assert {j["project"] for j in client.get("/api/temporal/jobs").json()["jobs"]} == {"a", "omega"}
    result = client.get("/api/floor")
    assert result.status_code == 200 and "b-ticket" not in result.text
    assert client.get("/api/metrics").json()["projects"] == ["a"]
    assert len(source.jobs) == len(source.projects) == 3 and "watchers" in source.intake


def test_board_socket_checks_open_subscribe_and_shared_snapshots(site, monkeypatch):
    snapshot = {"projects": [{"name": name} for name in ["a", "b", "omega"]]}
    monkeypatch.setattr(panel, "_stream_snapshot", lambda project: snapshot)
    client = site.client("alfa")
    with pytest.raises(WebSocketDisconnect) as error, client.websocket_connect("/api/stream?project=b"):
        pytest.fail("foreign project stream opened")
    assert error.value.code == 1008
    with client.websocket_connect("/api/stream?project=a") as ws:
        assert ws.receive_json()["kind"] == "hello"
        assert [p["name"] for p in ws.receive_json()["projects"]] == ["a", "omega"]
        assert len(snapshot["projects"]) == 3
        ws.send_json({"project": "b"})
        assert ws.receive_json()["kind"] == "bye"
    with client.websocket_connect("/api/product/stream") as ws:
        assert ws.receive_json()["kind"] == "hello"
        ws.send_json({"kind": "subscribe", "project": "b"})
        assert ws.receive_json()["kind"] == "refused"
        ws.send_json({"kind": "subscribe", "project": "omega"})
        assert ws.receive_json()["kind"] == "subscribed"
        assert ws.receive_json()["kind"] == "history"
        for action in ("say", "stop"):
            ws.send_json({"kind": action, "text": "not sent", "id": "sample"})
            reply = ws.receive_json()
            while reply["kind"] == "presence":
                reply = ws.receive_json()
            assert reply["kind"] == "ack" and reply["ok"] is False
            assert "denied" in reply["text"]


async def test_live_permissions_are_rechecked(site):
    watch = panel._CredentialWatch("/api/stream", site.issuer.token(groups=["alfa"]))
    assert await watch.asked() is None
    site.policy.write_text(json.dumps({
        "admin_groups": [], "teams": {"alfa": ["a"]}, "shared_read_only": [],
    }))
    assert (await watch.ended())["status"] == 403
