# Deep Research Worker

Internal-only adapter for `langchain-ai/local-deep-researcher`.

This service is intentionally narrow:

- no published host port,
- no `.env` file,
- no org-control gateway token,
- no human approval token,
- no paid provider keys,
- no repo mount,
- no private runtime mount.

The worker forces SearXNG search and disables full-page fetch. Rendered page extraction stays in `browser-worker`.

Default internal URL: `http://deep-research-worker:8200`.
