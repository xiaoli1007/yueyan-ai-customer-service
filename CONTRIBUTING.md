# Contributing

Thanks for improving 悦颜美肌 AI 智能客服.

## Development setup

Requirements: **Python 3.11+** (standard library only) and optionally Node 22+ with Chrome for the browser walkthroughs.

```powershell
git clone https://github.com/xiaoli1007/yueyan-ai-customer-service.git
cd yueyan-ai-customer-service
Copy-Item .env.example .env      # optional; use DEMO_MODE=1 for offline demo
python -m unittest discover -s tests -p "test_*.py" -v
```

For deterministic browser tests:

```powershell
$env:DEMO_MODE = '1'
python server.py
# in a second terminal:
node tests/reco_ui_test.mjs
node tests/douyin_ui_test.mjs
```

The browser scripts create new conversations/test users by default, so they don't depend on the seeded demo IDs.

## What to keep green

- Unit tests: `python -m unittest discover -s tests -p "test_*.py"`
- Syntax: `python -m compileall -q app server.py eval research`
- Optional offline evaluation (requires a working DeepSeek key/credit):
  `python eval/run_eval.py --mode raw --workers 2` etc.; see [eval/results/README.md](eval/results/README.md).
- If you change prompts or knowledge, add a note to `CHANGELOG.md` and rerun the relevant evaluation/regression subset.

## Code style

- Python 3.11+, type hints where practical, no third-party runtime dependencies.
- Keep store/query values parameterized; never interpolate user input into SQL.
- Keep rules/guardrails deterministic and unit-testable; don't put policy decisions only in an LLM prompt.
- Frontend: vanilla JS, no CDN, render user/model content with `textContent` or the existing safe rich renderer.
- Do not commit `.env`, `data/`, API keys, real customer data, or screenshots containing personal information.

## Pull request checklist

- [ ] I ran the unit tests and they pass.
- [ ] I updated docs/README/CHANGELOG if behavior changed.
- [ ] I did not include secrets, real personal data, or `.env`.
- [ ] If this changes a safety/compliance rule, I added a unit test and a negative test.
- [ ] If this changes evaluation labels, I did not tune them only to make a failing model pass; I documented the reason.

## Reporting bugs / proposing features

Use the GitHub issue templates. For security issues, follow [SECURITY.md](SECURITY.md).
