# Security Policy

## Supported versions

| Version | Supported |
|---|---|
| 1.1.x | ✅ |
| < 1.1 | ❌ |

## Reporting a vulnerability

Please **do not** open a public issue for a real security problem or a leaked credential.

- Use GitHub's private vulnerability reporting on this repository (Security → Report a vulnerability), or contact the maintainer via the GitHub profile [@xiaoli1007](https://github.com/xiaoli1007).
- Include affected version/commit, reproduction steps, impact, and any suggested fix.
- Do not attach real customer data, `.env`, API keys, access tokens, or screenshots containing personal information.

## Scope and deployment notes

This is a **local single-store demo application**:

- It has **no authentication or role-based access control**. Do not expose it directly to the public internet. Put it behind an authenticated reverse proxy and HTTPS before any real deployment.
- `.env` stores model and notification credentials; it is git-ignored and must never be committed or shared. Rotate a key immediately if it is exposed.
- The default `HOST` is `127.0.0.1`. Binding to `0.0.0.0` is only for a trusted container network or a protected reverse proxy.
- LLM output is treated as untrusted text: the server validates prices/discounts/promises before displaying replies, but human review and rate/cost controls are still required in production.
- The Douyin adapter is tested with a local simulator and mocked HTTP; a real `live` integration must verify the current official signature, permission, rate-limit, and message-window rules.
- SQLite stores demo conversations and leads locally. Before handling real customer data, add encryption/backup/retention policy, privacy notice/consent operations, and access controls.

## Secrets checklist before publishing a fork

- [ ] `.env` is not tracked (`git ls-files .env` returns nothing).
- [ ] No API keys/tokens in code, docs, logs, screenshots, or commit history.
- [ ] Webhook signatures and platform credentials are injected via environment variables.
