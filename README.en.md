# Yueyan AI Customer Service (v1.3)

An open-source, local-first AI customer-service workbench for a small beauty salon. It combines a grounded product/pricing knowledge base, an LLM reply layer, deterministic guardrails, a scenario-based recommendation engine, human handoff and a lead/CSAT dashboard. A Douyin private-message adapter is included with a local simulator; no third-party runtime dependencies are required.

> **Demo data only.** The brand, services, prices, staff, schedules and conversations are synthetic. This is not a production-ready multi-tenant SaaS.

## Highlights

- **Five local pages**: customer chat, login, Douyin simulator, agent workbench, dashboard.
- **Role-based access (v1.3)**: admin/agent login, server-revocable sessions, PBKDF2 password hashes, login/logout audit logs, HMAC-signed HttpOnly session cookie, CSRF token, Origin checks, sliding-window rate limits, `/api/health`, and a Docker `HEALTHCHECK`.
- **Grounded Q&A**: BM25 over a curated Chinese knowledge base (15 services, 32 FAQs, promotions, booking, schedule, channel rules) plus an LLM that is instructed to answer only from retrieved facts.
- **Guardrails after generation**: price whitelist from structured project fields only, discount/free/promise checks with clause-scoped negation, PII masking (phone spaces/hyphens, WeChat/vx/V信 aliases), hard-trigger handoff, two-strike unresolved handoff.
- **Recommendation engine**: 13 need scenarios + generic guidance, with recent-turn context, negation handling, structured recommendation cards, deterministic fallback when the model fails.
- **Reliability**: LLM timeout/retry/circuit breaker, token usage/cost accounting, history/context token budgets, per-conversation version check so a takeover during generation suppresses stale AI replies.
- **Douyin channel**: official-WEBHOOK-style signature/challenge/event handling (signature required even in simulator), challenge replay protection, dedupe, async retries, session mapping, outbox, structured outbound sanitizer (links/QR/WeChat/vx prompts), 1000-character sentence-boundary truncation, local simulator, and a `live` send path covered by mocked HTTP tests.
- **Privacy operations**: lead confirmation/API/log/channel-event masking, TTL cleanup, admin data export, and per-conversation deletion. The optional AI usage endpoint is admin-only.
- **Human-in-the-loop**: take over, reply, release, close, AI master switch, suggested replies, guarded pending-knowledge capture, optional WeCom/PushPlus/ServerChan notifications with retries and honest delivery status.
- **Evaluation**: 120-case development set across five baselines (raw model, generic polite support, KB+guardrails, KB without guardrails, full system), repeated-run variance, token/cost metrics, last-turn scoring, and a frozen 24-case holdout with a SHA-256 manifest (C group measured 22/24). High scores are rule-saturation signals, not real-world quality claims.
- **Research kit**: protocols, stimuli, blank forms and analysis scripts for 3 expert reviews and 5–8 usability sessions. The included `simulated_*` files are explicitly AI dry-runs, not human evidence.

## Quick start

Requires Python 3.11+ only.

```powershell
git clone https://github.com/xiaoli1007/yueyan-ai-customer-service.git
cd yueyan-ai-customer-service
Copy-Item .env.example .env
# Local single-user demo: set AUTH_ENABLED=0 in .env and keep HOST=127.0.0.1.
# Shared/public deployment: keep AUTH_ENABLED=1 and replace every placeholder password + AUTH_SECRET.
python server.py
```

Open <http://127.0.0.1:8000/>. When authentication is enabled, `/agent`, `/dashboard` and `/douyin-sim` redirect to `/login`. To populate a reproducible 5-conversation demo (offline, no API key needed), stop the server and run:

```powershell
python scripts/seed_demo.py --reset
python server.py
```

Without a DeepSeek API key, use `python server.py --demo`. With `AUTH_ENABLED=0`, do not publish the port beyond loopback. With `AUTH_ENABLED=1`, use HTTPS in front and strong random credentials.

## Tests and evaluation

```powershell
python -m unittest discover -s tests -p "test_*.py" -v
python scripts/check_release.py
python scripts/check_eval_assets.py
python eval/verify_holdout.py
```

- **81 unit/security tests pass**: 41 core business flows + 40 security/reliability regressions.
- Browser walkthroughs (Node 22+, Chrome, running server): `node tests/reco_ui_test.mjs`, `node tests/douyin_ui_test.mjs`.
- Offline evaluation and reproducibility: see [eval/report.md](eval/report.md) and [eval/results/README.md](eval/results/README.md).
- GitHub Actions runs tests on Python 3.11/3.12, release/eval asset checks, JavaScript syntax checks, a Docker build, and a container `/api/health` smoke test.

## Documentation

- [Full README (Chinese)](README.md)
- [Requirements baseline](docs/requirements.md)
- [Architecture, API, guardrails, ADRs](docs/architecture.md)
- [Demo script for a salon owner](docs/demo-script.md)
- [Portfolio case study](docs/portfolio/case-study.md)
- [Human research kit](research/README.md)

## Security and limits

v1.3 adds **single-instance role-based authentication**: two roles (admin/agent), server-revocable sessions (logout and credential change invalidate them), PBKDF2 password hashes, login/logout audit logs, CSRF, Origin checks and rate limits. It still has no self-service account management, password reset, MFA, login-failure lockout, or cross-instance shared sessions/limits. Keep `AUTH_ENABLED=1`, replace the example credentials and `AUTH_SECRET`, and put HTTPS in front before any shared deployment. The customer chat API is intentionally public and relies on 128-bit random conversation IDs, SameSite/Origin checks and rate limiting, and returns masked lead contact. `.env` is git-ignored; never commit keys. Real Douyin live integration, real booking locks/payments, real-time scheduling, multi-tenant billing and a completed human study remain out of scope. See [SECURITY.md](SECURITY.md).

## License

MIT. See [LICENSE](LICENSE).
