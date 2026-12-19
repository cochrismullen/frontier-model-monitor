# Frontier Model Monitor

Track the pace of frontier AI. This tool polls the public APIs of ten major model
providers, detects when models are added or retired, runs a small automated test
suite against the models you choose, and alerts you to changes and regressions.
It runs daily on GitHub Actions and commits its own history back to the repo.

**Providers:** OpenAI, Anthropic, Google Gemini, xAI, Mistral, DeepSeek, Cohere,
Meta Llama, Alibaba Qwen, Moonshot Kimi.

## Features

- **Release detection**: diffs each provider's model list against the last snapshot and reports new and removed models.
- **Capability probes**: a fixed suite (arithmetic, exact instruction-following, a reasoning trap, strict JSON output) with automatic grading. Logs pass rate, latency and token usage per run to `data/probe_log.jsonl`, so you build a time series.
- **Regression alerts**: notifies Slack and/or email when a model appears, disappears, or passes fewer probes than on its previous run.
- **Fault tolerant**: one provider failing never stops the others, and its previous snapshot is kept so a transient outage doesn't show up as "all models removed".
- **Zero dependencies**: Python standard library only (pytest for development).

## Quick start

```bash
git clone https://github.com/<you>/frontier-model-monitor && cd frontier-model-monitor
cp .env.example .env          # add keys for the providers you have; others are skipped
python3 frontier_monitor.py   # first run saves a baseline to data/
```

Then pick the models to benchmark:

```bash
python3 frontier_monitor.py --probe   # first time: creates data/probe_models.json
# edit data/probe_models.json: one model id per provider (copy ids from data/report.md)
python3 frontier_monitor.py --probe   # runs the suite and logs results
```

Flags: `--probe` run the benchmark suite, `--no-alert` skip Slack/email.

## Automation (GitHub Actions)

1. Push the repo to GitHub.
2. Add your keys under **Settings > Secrets and variables > Actions** using the names in `.env.example` (add `SLACK_WEBHOOK_URL` for alerts).
3. Commit your filled-in `data/probe_models.json`.
4. The *Daily model monitor* workflow runs every day at 14:00 UTC (or run it manually from the Actions tab) and commits updated files in `data/`, so the git history is a changelog of the model landscape.

## Dashboard

`build_dashboard.py` turns `data/` into a static page at `docs/index.html`: headline counts,
a feed of detected issues (regressions, provider errors, model additions/removals) with
whether an alert was dispatched, per-model probe trends, and the model inventory. The daily
workflow rebuilds and commits it. To publish: **Settings > Pages > Deploy from a branch >
`main` / `/docs`**.

## Adding your own probes

Each probe is a prompt plus a check function in `PROBES`:

```python
("capital", "Capital of Australia? One word.", lambda t: "canberra" in t.lower()),
```

Prefer checks that are objectively gradable. The starter suite is deliberately small and easy, so it detects outages and regressions rather than ranking models.

## Design notes

- **Stateless polling plus git as the database.** Snapshots are plain JSON in `data/`, so history, diffs and blame come for free.
- **One adapter function per API shape.** Most providers are OpenAI-compatible; Anthropic, Gemini and Cohere have their own request/response handling in `ask()`.
- **Probes are opt-in** because they spend tokens (a few hundred per model per run).

## Limitations

- Model-list endpoints show *availability*, not quality; probes are a coarse health check, not a leaderboard.
- Model ids are provider-defined strings, and some providers list dated snapshots and aliases separately, which can make alerts noisy.
- Endpoint paths for the smaller providers (Llama, Qwen, Kimi) follow their public docs but can change; failures appear in the report's Errors section.

## Development

```bash
pip install -r requirements-dev.txt
pytest -q
```

Tests mock the network layer and cover diffing, response parsing, probe grading, `.env` loading, an end-to-end run, and failure isolation.

## Roadmap

- Harder, domain-specific probe packs (coding, long-context retrieval, tool use)
- Static dashboard of probe history published with GitHub Pages
- Per-provider cost tracking

## License

MIT
