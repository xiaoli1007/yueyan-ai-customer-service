# Yueyan AI Customer Service (v1.1)

An open-source, local-first AI customer-service workbench for a small beauty salon. It combines a grounded product/pricing knowledge base, an LLM reply layer, deterministic guardrails, a scenario-based recommendation engine, human handoff and a lead/CSAT dashboard. A Douyin private-message adapter is included with a local simulator; no third-party runtime dependencies are required.

> **Demo data only.** The brand, services, prices, staff, schedules and conversations are synthetic. This is not a production-ready multi-tenant SaaS.

## Highlights

- **Four local pages**: customer chat, Douyin simulator, agent workbench, dashboard.
- **Grounded Q&A**: BM25 over a curated Chinese knowledge base (15 services, 32 FAQs, promotions, booking, schedule, channel rules) plus an LLM that is instructed to answer only from retrieved facts.
- **Guardrails after generation**: price whitelist, discount whitelist, promise/medical-claim checks, PII masking, hard-trigger handoff for complaints/medical cases, two-strike unresolved handoff.
- **Recommendation engine**: 13 need scenarios + generic guidance, with negation handling, structured recommendation cards, deterministic fallback when the model fails.
- **Douyin channel**: official-WEBHOOK-style signature/challenge/event handling, dedupe, session mapping, outbox, text-only outbound sanitizer, local simulator, and a `live` send path covered by mocked HTTP tests.
- **Human-in-the-loop**: take over, reply, release, close, AI master switch, suggested replies, pending knowledge capture, optional WeCom/PushPlus/ServerChan notifications.
- **Evaluation**: 120-case offline set; A (raw model), B (KB + guardrails, recommendation off), C (full system); automatic assertions and report. C=100% is a rule-saturation signal, not a real-world quality claim.
- **Research kit**: protocols, stimuli, blank forms and analysis scripts for 3 expert reviews and 5–8 usability sessions. The included `simulated_*` files are explicitly AI dry-runs, not human evidence.

## Quick start

Requires Python 3.11+ only.

```powershell
git clone https://github.com/xiaoli1007/yueyan-ai-customer-service.git
cd yueyan-ai-customer-service
Copy-Item .env.example .env
python server.py
```

Open <http://127.0.0.1:8000/>. To populate a reproducible 5-conversation demo (offline, no API key needed), stop the server and run:

```powershell
python scripts/seed_demo.py --reset
python server.py
```

Without a DeepSeek API key, use `python server.py --demo`.

## Tests

```powershell
python -m unittest discover -s tests -p "test_*.py" -v
```

- **41 unit tests pass**.
- Browser walkthroughs (Node 22+, Chrome, running server): `node tests/reco_ui_test.mjs`, `node tests/douyin_ui_test.mjs`.
- Offline evaluation and reproducibility: see [eval/report.md](eval/report.md) and [eval/results/README.md](eval/results/README.md).
- GitHub Actions runs the unit tests on Python 3.11/3.12.

## Documentation

- [Full README (Chinese)](README.md)
- [Requirements baseline](docs/requirements.md)
- [Architecture, API, guardrails, ADRs](docs/architecture.md)
- [Demo script for a salon owner](docs/demo-script.md)
- [Portfolio case study](docs/portfolio/case-study.md)
- [Human research kit](research/README.md)

## Security and limits

This project has **no authentication** and is intended for local demos. Do not expose it directly to the public internet. `.env` is git-ignored; never commit keys. Real Douyin live integration, real booking locks/payments, real-time scheduling and production privacy operations are out of scope for v1.1. See [SECURITY.md](SECURITY.md).

## License

MIT. See [LICENSE](LICENSE).
