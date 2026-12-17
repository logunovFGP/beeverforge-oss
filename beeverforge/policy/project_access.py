"""Opt-in, deployment-owned project permissions for the HTTP panel and its sockets."""

from __future__ import annotations

import json
import os
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from beeverforge.identity.base import Subject

ACCESS_FILE = "BEEVERFORGE_PROJECT_ACCESS_FILE"


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    admin_groups: list[str]
    shared_read_only: list[str]
    teams: dict[str, list[str]]


def _unique(pairs: list[tuple[str, object]]) -> dict:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate project policy key")
        result[key] = value
    return result


def load_policy() -> Policy:
    path = Path(os.environ[ACCESS_FILE])
    if not path.is_absolute():
        raise ValueError("project policy needs an absolute path")
    policy = Policy.model_validate(json.loads(path.read_text(encoding="utf-8"),
                                              object_pairs_hook=_unique))
    names = [*policy.admin_groups, *policy.teams, *policy.shared_read_only]
    for projects in policy.teams.values():
        names.extend(projects)
    if any(not name or name.strip() != name or name == "*" for name in names):
        raise ValueError("project policy requires explicit names")
    if set(policy.admin_groups).intersection(policy.teams):
        raise ValueError("a team cannot also administer the deployment")
    return policy


@dataclass(frozen=True)
class Grant:
    person: str
    readable: frozenset[str]
    writable: frozenset[str]
    operator: bool = False

    def allows(self, action: str, project: object) -> bool:
        if not isinstance(project, str) or project not in self.readable:
            return False
        if action in {"product_status", "product_requirements", "product_board",
                      "product_board_columns", "product_conversation", "product_sessions",
                      "product_cases"}:
            return True
        return project in self.writable and action in {
            "card_create", "card_check", "card_comment", "card_edit", "card_move",
            "product_say", "product_stop",
        }


def resolve(subject: Subject) -> Grant | None:
    """Existing area scopes still apply. No matching team means no shared access either."""
    if not subject.known or subject.via != "oidc":
        return None
    policy = load_policy()
    groups = set(subject.groups)
    if groups.intersection(policy.admin_groups):
        return Grant(subject.id, frozenset(), frozenset(), operator=True)
    teams = groups.intersection(policy.teams)
    if not teams:
        return None
    owned = frozenset(name for team in teams for name in policy.teams[team])
    shared = frozenset(policy.shared_read_only)
    return Grant(subject.id, owned | shared, owned - shared)


# Only the current HTTP request sees this value. Background readers and shared
# broadcasts must keep their unfiltered inputs and filter per recipient.
current: ContextVar[Grant | None] = ContextVar("panel_project_access", default=None)


def limited() -> Grant | None:
    grant = current.get()
    return grant if grant and not grant.operator else None


def visible(name: str) -> bool:
    grant = limited()
    return grant is None or name in grant.readable


def rows(items: list[dict], key: str = "project") -> list[dict]:
    grant = limited()
    if grant is None:
        return items
    return [row.copy() for row in items if row.get(key) in grant.readable]
