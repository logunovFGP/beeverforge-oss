# Personal subscriptions on a local board

Use this opt-in mode for a trusted Linux team with individual OIDC logins. A person links
one subscription at a time. A board ticket uses the connection its creator selected when
opening the card. Other users' settings, project defaults, shared API keys and the deployment's
Claude token pool cannot replace that connection.

The [provider research backlog](research/provider-options.md) covers the proposed
local Claude Code workflow, Z.ai, MiniMax and OpenRouter. These options are deferred.

## For the person submitting tickets

### Connect Codex in your browser

1. Sign in to the panel with your own work identity. Select **My account → Connect Codex**.
2. Copy the one-time code. Select **Open ChatGPT**. Check that the address is
   `https://auth.openai.com/codex/device` and enter the code there. Never enter a code
   someone else sent you. Approve with the ChatGPT account you intend to use for tickets.
3. Keep the panel dialog open. It changes to **Codex linked** automatically once the
   official SDK confirms approval and the worker's CLI verifies the saved login.
   The panel never asks for a password, API key, OAuth token or browser cookie.

If you cannot authorize, check **Settings → Security** in ChatGPT. Your workspace
administrator may need to enable [device code login](https://developers.openai.com/codex/auth/).
Cancel the pending sign-in before starting over. An expired or denied request never links
the profile. You can also use **Other options → Pair Codex in a terminal** if available.

### Connect Claude Code

[Anthropic's rules](https://code.claude.com/docs/en/legal-and-compliance) restrict
third-party Claude.ai login. **Claude Code · terminal required** starts the existing
pairing flow. Enter the board's pairing code in your private sign-in terminal within
ten minutes. Complete the official Claude Code login there, then select **Refresh connection**
on the board. Use only a subscription you are authorized to use.

### Use the linked subscription

1. Open **Board** and create a new card on a project you can write to. Include a description,
   acceptance criteria and test cases. Moving the card into the project's pickup column can
   start subscription use. Planning, coding, review, follow-up passes and retries count toward
   the same provider account. Keep extra usage disabled with the provider if you require a hard
   subscription limit. The integration cannot enforce a provider-side spending limit.
2. Use **Disconnect** to revoke future calls and remove the separate local CLI profile.
   A call already running can finish. Switching providers requires disconnecting first.
   To use a new connection, open a new ticket. A relink cannot silently restart an older job.
   This action does not cancel your subscription or sign you out on your personal device.

## For the operator

Start with a **separate staging board**. The default single-user panel keeps its login and
deployment credentials. This change does not enroll current users or bind historical tickets.

* Set up [individual OIDC and project permissions](project-access.md). Set
  `BEEVERFORGE_IDENTITY=oidc` and an absolute `BEEVERFORGE_BOARD_DB` on the panel, worker
  and login command. Use the same trusted local filesystem and non-root service identity.
  Keep the board, profile directory and service configuration outside all project checkouts.
  Use HTTPS outside loopback. Keep the project policy and human merge gates in force.
  Run a single panel process. Device challenges exist only in its memory, are tied to
  the initiating identity and attempt, and expire within ten minutes. Up to eight may run
  at once. Exclude account requests and responses from proxy recording and analytics.
* Use local trackers and the Linux `worktree` runner. Install bubblewrap at
  `/usr/bin/bwrap` with working unprivileged namespaces and the official CLI for each offered
  provider under `/usr/bin` or `/usr/local/bin`. Its resolved path must stay under `/usr`.
  Make the project's build tools available under `/usr` too. The private process does not
  inherit a developer's PATH, package caches, management sockets or Windows drive mounts.
* Install this source in the service Python environment. With the staging services stopped
  and their configuration loaded, run the following as the service identity.

```sh
uv pip install --python "$(command -v python)" -r requirements-codex-browser.txt
python -m beeverforge.personal enable
```

The optional [SDK requirements](../requirements-codex-browser.txt) install the official
OpenAI Python SDK. The panel uses its device-code login and cancellation methods over
standard input and output. It launches the same isolated system Codex CLI as ticket jobs.
No additional listening port, callback proxy, API key or OpenRouter account is required.
The tested SDK and Linux CLI versions are both 0.178.0. Login requires outbound
connectivity from the host to OpenAI. If setup fails, verify the CLI installation,
SDK version, bubblewrap support, HTTPS and the identity provider configuration.

Restart panel and worker together. Do not mix old and new workers on a personal board.
Enabling adds two tables inside the existing local board database and creates
`<board-file>.personal/` with mode 0700 and a sibling `.personal.required` marker. The
marker keeps calls blocked if the profile directory disappears. Treat the database,
directory and marker as a unit when restoring. Never remove either marker to force a
personal ticket through the shared account path. Keep any backups private and encrypted.

For Claude Code or optional Codex terminal pairing, provide an authenticated terminal
with recording disabled. Restrict it to the command below, using a fixed service
environment and the installed interpreter's absolute path.

```sh
python -I -m beeverforge.personal login
```

Use an existing restricted terminal or forced-command service. Disable arbitrary shell access,
environment overrides, command arguments, file transfer and port forwarding for that entry point.
Do not give users the service password or a shell as the worker. The user completes sign-in
directly in the vendor binary. Do not send sign-in material by email or through board comments.

## Scope and safeguards

* The key is derived from the verified OIDC issuer and subject. Display names, email, actor
  labels, ticket text and requester fields cannot pick the payer. The pairing digest is
  single-use. A new code cancels the previous attempt. Disconnect also cancels a pending login.
* The local tracker writes card and connection binding in one transaction. A split inherits
  its parent's exact connection. A different user cannot edit, move or comment through the
  ordinary personal card actions. Keep privileged operators and repositories trusted.
* The worker resolves the binding again on each attempt. Missing, replaced and disconnected
  connections block new agent calls. An expired provider login or unavailable CLI can require
  manual intervention. Look at the card's hold or provider error before starting a new one.
* The CLI stores its own credentials in a dedicated Linux home. Only a matching agent call
  mounts that home. Ordinary setup and validation commands receive a clean environment without
  a personal profile. The CLI and its own child tools can see the active user's home.
  The Linux operator has filesystem access. Network access remains available. This is for
  trusted internal projects, with no guarantee of isolation against hostile repositories,
  malicious agents or a compromised host. Restrict egress and protect internal endpoints.
* Imported cards, legacy cards and requests outside a bound ticket cannot borrow a personal
  subscription. Standalone product chat and background AI work are unavailable in this mode.
  Remote boxes and external trackers are outside this implementation. Identity-provider
  deprovisioning does not cancel existing jobs. Drain jobs and disconnect accounts before
  removing access. Stop the worker if immediate interruption is needed.
* Before making this available to a team, check provider agreements and the organization's
  data policy. The integration runs the unmodified vendor programs. It provides no API-key
  entry, token import, shared proxy, paid fallback or automated plan upgrade.

## Verification and references

Run these checks in a disposable Linux environment.

```sh
pytest -q tests/test_browser_subscriptions.py tests/test_personal_subscriptions.py tests/test_panel_project_permissions.py
```

The parallel CLI test uses bubblewrap as a non-root user and simulated responses.
For a live rollout, verify both provider sign-ins, account
revocation, usage controls and one harmless test card per provider with consenting test users.
Keep production delivery disabled until your normal review and release checks pass.

* [OpenAI Codex authentication](https://developers.openai.com/codex/auth/)
* [Official Python SDK](https://pypi.org/project/openai-codex/0.178.0/)
* [Device challenge and cancellation protocol](https://developers.openai.com/codex/app-server/)
* [Browser sign-in implementation](../beeverforge/api/device_login.py)
* [Browser enrollment tests](../tests/test_browser_subscriptions.py)
* [Codex CLI reference](https://developers.openai.com/codex/cli/reference/)
* [Claude Code authentication](https://code.claude.com/docs/en/authentication)
* [Claude Code CLI reference](https://code.claude.com/docs/en/cli-reference)
* [Claude Code commercial, login and credential conditions](https://code.claude.com/docs/en/legal-and-compliance)
* [Account storage and pairing](../beeverforge/personal.py)
* [Linux process isolation and provider checks](../beeverforge/personal_box.py)
* [Regression tests](../tests/test_personal_subscriptions.py)
