# Technology decisions

## Target stack (from the brief)
Next.js App Router + TypeScript + Tailwind + shadcn/ui + TanStack Query + Recharts; FastAPI + Pydantic + HTTPX; PostgreSQL + SQLAlchemy + Alembic; Redis for cache and job coordination; SSE for partial results.

## What exists today
`backend/` is a standard-library-only Python 3.11 core (`omnisearch` package): adapters, registry, executor, comparison, pricing, benchmark metrics, routing, SSRF guard, CLI. It has no third-party runtime dependencies on purpose, so it is testable anywhere. The FastAPI, database and frontend layers are specified in `.kiro/specs/unified-search-workspace/tasks.md` and **not yet built**.

## Rules
- The core must not import FastAPI, SQLAlchemy, Redis or any web framework. The API layer depends on the core, never the reverse.
- HTTP goes through the `Transport` protocol. `UrllibTransport` is the stdlib implementation; an httpx transport may replace it without touching adapters.
- Prices are data in `backend/config/pricing.json`. Never put a price or FX rate in code.
- Credentials: `Credential` wraps secrets, never logged, never in responses. Encryption at rest needs a vetted library (`cryptography`/KMS); do not write homegrown crypto.
- Python: ruff (`E,F,I,B,UP`), mypy clean, pytest. Frontend: strict TypeScript, ESLint, Vitest, Playwright.
- Do not add dependencies without a concrete need.

## MCP integration
- Search for Exa, Parallel and Firecrawl runs through their hosted MCP servers (`omnisearch.mcp`), not their REST APIs. Brave and Tavily still use their REST APIs.
- Only remote HTTPS servers pinned in `backend/config/mcp_servers.json` are contacted. The official MCP registry is used to find and verify servers (`omnisearch.cli mcp search|verify|pin`); it never decides at request time where a key is sent. Local stdio/package servers are not supported because they run third-party code.
- Tool arguments are built from the server's own declared `inputSchema`; tool output is parsed tolerantly, and unreadable output is an error that keeps the raw text, never an empty success.
- Keys are never placed in a URL. They are sent in the configured header.
