# Authentik and team access to the BeeverForge panel

This fork supports an optional project policy for OIDC users. Leaving
`BEEVERFORGE_PROJECT_ACCESS_FILE` unset preserves existing login and authorization behavior.
The local Hexmarch pilot can keep its current login. Use a separate staging panel to test SSO.

## Example policy

Start with [project-access.example.json](project-access.example.json). These group and project
names are examples. Replace them with exact, case-sensitive group names and project identifiers
from the registry. Each assigned team can read Omega. An unassigned person gets no access.

| Authentik group | Team projects | Omega |
| --- | --- | --- |
| `bf-alfa` | a, b, c, d | Read |
| `bf-delta` | e, f, g, h, i, j | Read |
| `bf-bravo` | k, l, m, n, o | Read |
| `bf-charlie` | p, q, r, s, t | Read |
| `bf-operators` | All registered projects | Operator |

* Team members may view their projects, create and check cards, edit, comment and move cards
  between permitted columns. A move into the pickup queue can trigger work. Members may use
  product chat on their projects when that role is enabled.
* On shared projects they may read boards, cards, activity and available product content.
  Creating, changing, moving or commenting on cards and sending or stopping chat turns are denied.
  Shared read-only takes precedence over team ownership, even with multiple memberships.
* Team memberships combine. Only an explicit `admin_groups` match grants operator access.
  Team members cannot merge, approve a release, declare a delivery complete, manage users,
  register projects or change deployment settings. Operator access still respects existing
  area restrictions, project rules and approval gates.
* Project access applies to the panel API, versioned reads, live updates and chat. New routes
  and actions default to denied for teams. Transferable preview links are disabled in this mode.
  The policy does not grant permissions on a Git host, worker, CLI, Temporal or CI system.
  Keep those services private. Independently enforce human approval and branch protection there.
  Use separate credentials and execution boundaries for workers that handle different trust levels.
* Give projects that share a product context repository the same permissions. They share documents
  and conversations. An inconsistent permission level within that product returns HTTP 503 for
  the affected user. Also check that actual tracker boards, storage and repositories are isolated.
  Anything copied into Omega is visible to every assigned team.

## Configure staging

1. In [Authentik's OAuth2/OIDC provider](https://docs.goauthentik.io/add-secure-apps/providers/oauth2/),
   create an application with a dedicated signing key, for example RS256, and an exact redirect URI
   such as `https://board.example.org/auth/callback`. Limit application assignment to the intended
   groups. Use the per-provider issuer. Make sure the signed ID token includes the group names as
   an array of strings. Use an administrator-managed mapping that users cannot edit themselves.
2. Copy the discovery document's `issuer` value exactly, including its trailing slash. For the
   issuer below, discovery uses `/application/o/beeverforge/.well-known/openid-configuration`.
   Both the published issuer and the signed `iss` must match the configuration exactly.
   See [OIDC Discovery](https://openid.net/specs/openid-connect-discovery-1_0.html#ProviderConfig)
   and [ID token validation](https://openid.net/specs/openid-connect-core-1_0.html#IDTokenValidation).
3. Place the edited policy in a deployment-managed file readable by the panel. Keep it and the
   registry outside team workspaces and protect both against changes from workers. Set these
   environment variables together on the panel process, then restart that process.

```sh
BEEVERFORGE_IDENTITY=oidc
BEEVERFORGE_OIDC_ISSUER=https://sso.example.org/application/o/beeverforge/
BEEVERFORGE_OIDC_CLIENT_ID=replace-with-staging-client-id
BEEVERFORGE_OIDC_REDIRECT_URL=https://board.example.org/auth/callback
BEEVERFORGE_OIDC_ID_CLAIM=sub
BEEVERFORGE_OIDC_GROUPS_CLAIM=groups
BEEVERFORGE_PROJECT_ACCESS_FILE=/etc/beeverforge/project-access.json
```

For a confidential client supply `BEEVERFORGE_OIDC_CLIENT_SECRET` through the service's secret
store. The code flow uses PKCE. Use HTTPS for the panel and configure the trusted proxy so the
panel sees the correct scheme. Keep all replicas on the same configuration and policy.

The example uses a stable subject ID. If existing project allowlists use verified email, check
them before changing the ID claim. `BEEVERFORGE_OIDC_GROUPS` translations happen before policy
matching. Unmapped groups keep their original names. Avoid collisions with operator groups
and the built-in `product` and `floor` scopes. See [configuration](configuration.md).

## Verify and troubleshoot

Use separate browser profiles for two teams, a user with both memberships, an unassigned account
and an operator. Start with empty staging boards and disabled pickup. Check both the project list
and a direct link to a different team's board. Check an authorized draft and a refused Omega edit.
Confirm the refusal left the card unchanged. Never share tokens or callback URLs.

* HTTP 401 indicates a missing or invalid credential. Check the issuer, client audience, signing
  key, time and redirect URI. The login callback also validates the state and nonce.
* HTTP 403 indicates the account lacks the required membership, area or action. Check the ID
  token group mapping and the policy's spelling. A group in the userinfo response alone will
  not populate the ID token.
* HTTP 503 can indicate an unreadable or invalid policy, a conflicting product context or an
  unavailable provider. Restore the last good policy atomically and check the panel logs.
  Removing the environment variable disables the project restriction, so keep it set during
  recovery and take the staging panel offline if needed.
* The panel rereads the policy on each request and periodically rechecks live streams.
  Directory membership changes take effect with a new token. Plan for the lifetime of existing
  tokens when removing access.

The regression tests in [test_panel_project_permissions.py](../tests/test_panel_project_permissions.py)
use temporary local boards and signed test identities. Run them with
`pytest -q tests/test_panel_project_permissions.py tests/test_sso_is_a_row_the_core_ships.py`.
A real tenant still needs the staging checks above.
