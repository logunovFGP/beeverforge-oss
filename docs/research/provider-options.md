# Personal coding accounts and browser access

Research snapshot from 18 December 2026 for [BeeverForge revision ecc92099](https://github.com/logunovFGP/beeverforge-oss/tree/ecc920992b3f9b0bcd5a9f4f7d7c701f22265ddc). All four investigations are deferred. This document records findings from source inspection and provider documentation. No live provider experiment has run for these items.

The goal is for an operator to manage tickets in the BeeverForge browser window using their own account. Preserve project permissions and human approval. Stop work when a connection or quota is unavailable. The pilot excludes separate API billing, shared credentials and automatic provider changes.

## Backlog

These are local pilot card numbers. The cards concern BeeverForge itself. Keep them out of the game worker's pickup queue. Any future experiment needs an isolated test project and synthetic tickets.

| Card | Investigation | Decision still needed |
| --- | --- | --- |
| 2 | [Claude Code Channels](#claude-code-channels) | Can an individual subscriber work entirely from the board after local setup? |
| 3 | [Z.ai GLM Coding Plan](#zai-glm-coding-plan) | Which forms of ticket execution are within plan scope? |
| 4 | [MiniMax M Plan](#minimax-m-plan) | Can interactive use stop at the included quota without spending Credits? |
| 5 | [OpenRouter](#openrouter) | Is there a route that meets the existing billing and data handling requirements? |

## What the fork already supports

The [personal account registry](../../beeverforge/personal.py) recognizes Codex and Claude Code. The [personal subscriptions guide](../personal-subscriptions.md) describes browser enrollment for Codex and terminal pairing for Claude Code. The latter uses a [private profile on the BeeverForge host](../../beeverforge/personal_box.py). The [Claude runner](../../beeverforge/adapters/agent/claude_code.py) invokes the CLI in non-interactive mode. Operating an employee's existing workstation session would require a separate execution choice.

The [OpenCode adapter](../../beeverforge/adapters/agent/opencode.py) already passes a model selection to the CLI. That is the first component to evaluate for additional providers. The pilot user's WSL shell did not find an OpenCode executable on its search path. Per-user enrollment, isolation and browser controls for these additional providers remain unverified. The [OpenCode SDK](https://opencode.ai/docs/build/sdk/) and [session API](https://opencode.ai/docs/build/api) offer reusable interfaces for messages and permission decisions. Check compatibility with the CLI version supported by the fork before relying on them.

## Claude Code Channels

**Finding.** [Channels](https://code.claude.com/docs/en/channels) can deliver events to an existing, opted-in local Claude Code session. A reply tool can send questions and results back to the board. The operator must first sign in locally. The workstation must remain available. A channel cannot start Claude on an offline computer.

**Individual plans.** Pro, Max and Ultra support Channels. During the research preview, normal operation requires an approved plugin. Anthropic documents an interactive development path for testing custom channels. Record whether the personal-plan trial works only in that development mode. Managed Team and Enterprise deployments have a separate [administrator approval path](https://code.claude.com/docs/en/channels#enterprise-controls).

**Browser limits.** [Permission relay](https://code.claude.com/docs/en/channels-reference#relay-permission-prompts) covers individual tool requests such as edits and shell commands. Project trust and MCP server consent remain local. The first decision received locally or remotely wins. A preview may hide part of a command or expose sensitive details. Show requests privately and defer ambiguous decisions to the local client. Keep plan acceptance, tool permission and approval to merge separate.

**Reuse.** The [panel adapter](../../beeverforge/adapters/channel/panel.py) already handles messages and confirmations. A proposed local plugin could use the [MCP SDK and channel reference](https://code.claude.com/docs/en/channels-reference) to collect authorized ticket events over an outbound connection. Anthropic's [fakechat example](https://raw.githubusercontent.com/anthropics/claude-plugins-official/main/external_plugins/fakechat/README.md) demonstrates browser messaging. It lacks durable history and access control, and its default port conflicts with the pilot dashboard.

**Future test.** Have the operator initiate a synthetic ticket, receive a clarification, answer it and read the result in one browser thread. Allow a harmless action, deny another, reject a second user's response and verify that reconnecting cannot run work twice. Record every local intervention and distinguish setup from normal ticket work.

**Policy.** Keep sign-in and subscription credentials with the official client. Confirm the agreement covers the planned use before unattended or shared rollout. [Anthropic's conditions](https://code.claude.com/docs/en/legal-and-compliance) address hosting, authentication and routing requests for others. Local execution still sends relevant context to the provider under its [data handling rules](https://code.claude.com/docs/en/data-usage). [Sign in with Claude](https://support.claude.com/en/articles/19079089-use-your-claude-account-to-sign-in-to-other-apps) establishes identity. [Linked API billing](https://support.claude.com/en/articles/18467148-use-your-claude-platform-account-in-a-third-party-app) excludes subscription allowances.

## Z.ai GLM Coding Plan

[Z.ai's OpenCode guide](https://docs.z.ai/devpack/tool/opencode) documents a dedicated Coding Plan provider and individual or team plan keys. The [plan FAQ](https://docs.z.ai/devpack/faq) limits use to supported tools and scenarios and describes a stop at quota exhaustion.

For a future evaluation, establish which operator-initiated and unattended workflows are covered. Verify that each ticket selects its owner's plan and intended GLM model. A revoked credential or exhausted quota must stop the job without fallback to a standard API key.

## MiniMax M Plan

The [MiniMax FAQ](https://platform.minimax.io/docs/m-plan/faq) lists OpenCode, distinguishes M Plan keys from standard pay-as-you-go keys and describes the plan as intended for individual interactive use. The [compatible client guide](https://platform.minimax.io/docs/m-plan/other-tools) describes provider configuration.

Remaining Credits can be used automatically after a plan limit is reached. A future quota-only test should verify that automatic Credit use is disabled and that the job stops when quota runs out. Check unattended use separately. Do not assume that protocol compatibility establishes permission for central automation.

## OpenRouter

[OAuth with PKCE](https://openrouter.ai/docs/guides/overview/auth/oauth) supports browser authorization. The application receives an API key associated with the operator's OpenRouter account. Standard requests use that account's OpenRouter credits. [OpenCode](https://opencode.ai/docs/providers/) supports OpenRouter, whose catalog includes [Z.ai](https://openrouter.ai/z-ai) and [MiniMax](https://openrouter.ai/minimax).

The investigation found no documented transfer of either coding plan's allowance through this route. [Bringing provider keys](https://openrouter.ai/docs/guides/overview/auth/byok) introduces separate routing, fallback and fee considerations. Keep this option disabled under the subscription-only constraint. A future decision should cover key revocation, spend limits, permitted providers, data handling and how to prevent paid fallback.

## Evidence required before rollout

- Confirm the operator, ticket, project, isolated worktree, selected model and billing source for each run. Verify access again after revocation. Never record credentials in a ticket.
- Prevent simultaneous dispatch to a central worker and a local session. Preserve read-only project access at both the board and repository layers.
- Test quota exhaustion, disconnection, duplicate messages and a different user's attempt to answer an approval request. Verify fail-closed behavior without spending paid credits.
- Require independent CI evidence and review. Tie human approval to the reviewed revision and exact build. A local agent's report cannot grant merge or deployment authority.

## Comparable workflows

[Jira Cloud](https://support.atlassian.com/jira-software-cloud/docs/open-a-jira-work-item-in-an-ai-coding-tool/) hands work to a local tool and supports updates via a connector. [Linear](https://linear.app/docs/mcp) offers scoped issue access. [Zed](https://zed.dev/docs/ai/use-an-existing-subscription) and [Conductor](https://www.conductor.build/docs/reference/harnesses/claude-code) illustrate how coding clients handle existing accounts. These examples inform product design. Each organization's agreement still governs its own deployment.
