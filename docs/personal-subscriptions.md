# Personal subscriptions on a local board

Use this opt-in mode for a trusted Linux team with individual OIDC logins. A person links
one subscription at a time. A board ticket uses the connection its creator selected when
opening the card. Other users' settings, project defaults, shared API keys and the deployment's
Claude token pool cannot replace that connection.

## For the person submitting tickets

1. Sign in to the BeeverForge panel with your work identity. Open **My account** beside
   **Sign out**. Choose **Connect Codex** or **Connect Claude Code**.
2. Open the private sign-in terminal your board operator provides. Enter the one-time pairing
   code from your own panel. It expires in ten minutes. Never use a code sent by a colleague.
3. Complete the official CLI's browser sign-in with a subscription you are authorized to use.
   Codex uses the ChatGPT device flow. Claude Code uses its own interactive login. Keep all
   provider codes in the browser or official CLI. Never paste credentials into BeeverForge.
4. Return to **My account** and select **Refresh connection**. A linked account means
   the terminal verified the connection during pairing. The worker checks again before
   each agent call. Sign-in status cannot guarantee available quota or an unexpired session.
5. Open **Board** and create a new card on a project you can write to. Include a description,
   acceptance criteria and test cases. Moving the card into the project's pickup column can
   start subscription use. Planning, coding, review, follow-up passes and retries count toward
   the same provider account. Keep extra usage disabled with the provider if you require a hard
   subscription limit. The integration cannot enforce a provider-side spending limit.
6. Use **Disconnect** to revoke future calls and remove the separate local CLI profile.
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
* Use local trackers and the Linux `worktree` runner. Install bubblewrap at
  `/usr/bin/bwrap` with working unprivileged namespaces and the official CLI for each offered
  provider under `/usr/bin` or `/usr/local/bin`. Its resolved path must stay under `/usr`.
  Make the project's build tools available under `/usr` too. The private process does not
  inherit a developer's PATH, package caches, management sockets or Windows drive mounts.
* Install this source in the service Python environment. With the staging services stopped
  and their configuration loaded, run the following as the service identity.

```sh
python -m beeverforge.personal enable
```

Restart panel and worker together. Do not mix old and new workers on a personal board.
Enabling adds two tables inside the existing local board database and creates
`<board-file>.personal/` with mode 0700 and a sibling `.personal.required` marker. The
marker keeps calls blocked if the profile directory disappears. Treat the database,
directory and marker as a unit when restoring. Never remove either marker to force a
personal ticket through the shared account path. Keep any backups private and encrypted.

Provide each user an authenticated, non-recorded terminal restricted to the following single
command, using a fixed service environment and the installed interpreter's absolute path.

```sh
python -I -m beeverforge.personal login
```

Use an existing restricted terminal or forced-command service. Disable arbitrary shell access,
environment overrides, command arguments, file transfer and port forwarding for that entry point.
Do not give users the service password or a shell as the worker. The user completes sign-in
directly in the vendor binary. A browser-only deployment needs a separate secure terminal
integration. Do not send sign-in material through email, board comments or support logs.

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

Run `pytest -q tests/test_personal_subscriptions.py tests/test_panel_project_permissions.py`
in a disposable Linux environment. The parallel CLI test uses bubblewrap as a non-root user
and simulated responses. For a live rollout, verify both provider sign-ins, account
revocation, usage controls and one harmless test card per provider with consenting test users.
Keep production delivery disabled until your normal review and release checks pass.

* [OpenAI Codex authentication](https://developers.openai.com/codex/auth/)
* [Codex CLI reference](https://developers.openai.com/codex/cli/reference/)
* [Claude Code authentication](https://code.claude.com/docs/en/authentication)
* [Claude Code CLI reference](https://code.claude.com/docs/en/cli-reference)
* [Claude Code commercial, login and credential conditions](https://code.claude.com/docs/en/legal-and-compliance)
* [Account storage and pairing](../beeverforge/personal.py)
* [Linux process isolation and provider checks](../beeverforge/personal_box.py)
* [Regression tests](../tests/test_personal_subscriptions.py)
