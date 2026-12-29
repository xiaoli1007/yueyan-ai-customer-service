# Security Policy

## Supported versions

| Version | Supported |
|---|---|
| 1.2.x | ✅ |
| < 1.2 | ❌（无登录鉴权/CSRF/限流） |

## Reporting a vulnerability

Please **do not** open a public issue for a real security problem or a leaked credential.

- Use GitHub's private vulnerability reporting on this repository (Security → Report a vulnerability), or contact the maintainer via the GitHub profile [@xiaoli1007](https://github.com/xiaoli1007).
- Include affected version/commit, reproduction steps, impact, and any suggested fix.
- Do not attach real customer data, `.env`, API keys, access tokens, or screenshots containing personal information.

## Scope and deployment notes

This is a **local single-store demo application**:

- v1.2 has **single-instance role-based authentication** (admin/agent), HMAC-signed HttpOnly session cookies, CSRF tokens, Origin checks and in-process rate limits. It still has **no account database, password reset, MFA, login audit, or session revocation list**; use `AUTH_ENABLED=1` with strong random credentials/`AUTH_SECRET`, put HTTPS and an authenticated reverse proxy in front, and do not expose the app directly to the internet.
- `AUTH_ENABLED=0` (local demo mode) disables login/CSRF enforcement. Use it only on `127.0.0.1`; `/api/health` reports `auth_enabled` so deployments can detect it.
- The customer chat API is public by design and relies on unguessable conversation IDs, SameSite cookies, Origin checks and rate limits. Do not treat a conversation ID as an authentication secret for privileged operations.
- `.env` stores model and notification credentials; it is git-ignored and must never be committed or shared. Rotate a key immediately if it is exposed.
- The default `HOST` is `127.0.0.1`. Binding to `0.0.0.0` is only for a trusted container network or a protected reverse proxy.
- LLM output is treated as untrusted text: the server validates prices/discounts/promises before displaying replies, but rule-based guardrails are not a complete safety proof; human review and rate/cost controls are still required in production.
- The Douyin adapter is tested with a local simulator and mocked HTTP; a real `live` integration must verify the current official signature, permission, rate-limit, and message-window rules. Webhooks require `DOUYIN_CLIENT_SECRET` and a valid signature in both simulator and live modes; challenge responses are replay-protected for the configured TTL.
- SQLite stores demo conversations and leads locally. Logs, lead confirmations, API lead lists and stored channel-event payloads mask PII, but the operational tables still hold full contact data for follow-up. Before handling real customer data, add encryption/backup/retention policy, privacy notice/consent operations, access review, and use the admin-only export/delete endpoints plus `CHANNEL_EVENT_TTL_DAYS`.

## Secrets checklist before publishing a fork

- [ ] `.env` is not tracked (`git ls-files .env` returns nothing).
- [ ] No API keys/tokens in code, docs, logs, screenshots, or commit history.
- [ ] Webhook signatures and platform credentials are injected via environment variables.
- [ ] Example credentials in `.env.example` (`ADMIN_PASSWORD`, `AGENT_PASSWORD`, `AUTH_SECRET`) were replaced before enabling `AUTH_ENABLED=1`.
- [ ] `AUTH_ENABLED=0` is not used on a shared or network-exposed deployment.
- [ ] `.env`, `data/`, `knowledge/learned_pending.md` are untracked; run `python scripts/check_release.py`.
