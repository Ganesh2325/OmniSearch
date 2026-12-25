# Quality bar

## Definition of done for a provider adapter
1. Capabilities declared match behaviour (a test enforces `supported_filters` against capabilities).
2. Request construction, parsing, every error class (auth, rate limit, 5xx, 4xx, redirect, non-JSON, missing key) are tested.
3. A test proves the API key never appears in error messages.
4. Fixtures are labelled as hand-written. Only a run against the live API moves the provider to "verified" in `docs/provider-research.md`.

## Commands
```bash
cd backend
python -m pytest tests -q
ruff check src tests
python -m mypy src --ignore-missing-imports
```
All three must be clean before a commit.

## Testing rules
- No test may use the real network. The transport test uses a loopback `HTTPServer`.
- Metric tests use hand-computed expected values, not values copied from the code's output.
- No demo, mock or canned data ships in the product. Fakes (`tests/mcp_fakes.py`, `tests/e2e/fake_mcp_http.py`) live under `tests/` and are reached only through injected transports or a test config.
- Never mark an integration complete because a mock request passed.

## Security checklist
SSRF guard on every user-supplied URL; no redirects on provider API calls; untrusted provider text rendered as plain text; per-user quotas; secrets only via env or vault; account isolation on every query.

- This repository is public. Never write a real API key into any tracked file, test, log, commit message or PR.
