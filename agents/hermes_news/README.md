# hermes_news — Hermes-based replacement for news_agent

This container replaces the old self-written `nemoclaw_news_agent`. See
[docs/news-agent-hermes-migration/](../../docs/news-agent-hermes-migration/)
for the full migration plan, feature-parity acceptance criteria, validation
scripts, and SSH runbook.

## Contents

| File | Purpose |
|---|---|
| `Dockerfile` | python:3.12-slim + Hermes install + MCP server + envsubst |
| `requirements.txt` | MCP SDK, httpx, feedparser, python-dotenv |
| `entrypoint.sh` | Templates config + writes `~/.hermes/.env` + starts gateway |
| `config/config.yaml.tpl` | Hermes config (base_url override, max_turns=8, tool_output cap, skill guard, MCP server registration) |
| `mcp_server.py` | The 6 news_agent tools as one MCP stdio server; embeds the cross-agent usage tracker writes for `re_summarize`'s own LLM calls |

## Status: best-guess (Phase 0.3 will fix)

All Hermes-side specifics (install.sh non-interactive behavior, exact YAML keys,
`hermes gateway start` command, model name format) are best-effort from docs
reading — **they have not been run yet**. Expect the first `docker compose build`
+ `up` to surface 1–3 things that need adjustment. The migration plan accounts
for this in Phase 0.3.

## Unresolved (blocking parity)

- **R1**: cannot disable Hermes's 70+ built-in tools, so the LLM may still pick
  `web_search` over our `fetch_fresh_rss`. The MCP tool descriptions push
  hard against this ("Prefer this over web_search/browser for news") but it's
  not guaranteed.
- **R2**: Hermes's own LLM calls (the main agent loop, not `re_summarize`) are
  NOT logged to the shared usage DB. The MCP server only captures usage for
  its own LLM calls. A proxy or log-parser is needed for Hermes itself.
