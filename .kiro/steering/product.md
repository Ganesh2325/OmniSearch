# OmniSearch product rules

OmniSearch is a unified search workspace. The user picks a search provider in the composer the way they pick a model in an AI chat app, and the provider's real results render inside our app.

## Non-negotiables
- The provider selector controls which backend adapter runs. It is never decorative.
- Show provider-returned titles, URLs, snippets and ranks unmodified. Never rewrite a listing with an LLM. Any AI summary is labelled "AI-generated" and shown next to the original results.
- Search is the product. AI is optional (recommendations, research mode, summaries). Do not add an AI answer to every search.
- Never show a fake "Connected" status. `available` requires a saved key and a passing connection test. Providers with no legitimate API show their real status: `integration_restricted`, `partner_integration_required`, `limited_capability`, `coming_soon`.
- OmniSearch itself never scrapes a provider's public results page. The owner approved SerpApi (a third party that collects results) for Google, Bing, Yahoo, DuckDuckGo and Brave. Never bypass authentication, paywalls or anti-bot controls.
- Show only the filters a provider supports (`ProviderInfo.supported_filters`).
- Analytics must come from stored measurements. No demo or sample data is shown anywhere. Keep relevance, accuracy, cost and speed as separate dimensions. Distinguish live operational data from benchmark data.
- Manual provider choice always overrides recommendations. Recommendations never auto-execute.
- Disclose that queries are sent to the selected external provider.

## Provider status of record
See `docs/provider-research.md`. Update it whenever an integration's verification state changes.

- The screen never shows API keys, connector or protocol details (MCP, tool names, hosts, raw server messages). Errors are plain sentences; details go to the server log.
- Comparison layouts must stay aligned with any number of engines.
