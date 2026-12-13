# Eval results

In the order they were run. [REPORT.md](../../REPORT.md) explains what changed between them.

| Run | What | Open |
|---|---|---|
| `text-v1/` | Baseline, 18 scenarios × 3 | `report.md`, `dashboard.html` |
| `text-v2/` | After the first round of fixes | `report.md`, `dashboard.html` |
| `text-v3/` | After the second round. Stopped after 26 calls once two new failures were found, so it is partial. | `report.md` |
| `text-final/` | Code before the demo recordings, 22 scenarios × 3 | `report.md`, `dashboard.html` |
| `text-final-2/` | After the fixes from recording the demo: 60/66, including a regression I introduced | `report.md`, `dashboard.html` |
| `text-final-2-recheck/` | The five failing scenarios × 3, after fixing that: 12/15 | `report.md`, `dashboard.html` |
| `text-final-3/` | Final, submitted code, 22 scenarios × 3: 63/64 scored | `report.md`, `dashboard.html` |
| `text-final-3-recheck/` | Six verification scenarios × 2, after the last fix (a request without a "?"): 12/12 | `report.md`, `dashboard.html` |
| `voice/v2/` | Voice suite before the keep-alive and Smart Turn fixes (latency "before") | `latency.json`, `logs/` |
| `voice/v3/` | After them (latency "after") | `latency.json`, `logs/` |
| `voice/v6/` | Final voice run | `results.jsonl`, `latency.json`, `logs/`, `recordings/` |
| `latency_bench.json` | LLM first token on the real prompt, per model | |
| `keepalive_ab.json` | First token with httpx's default keep-alive vs the bot's, 8 s apart | |

Each text run has `runs/<scenario>__r<n>.json`: the full transcript, every tool call and result,
the outcome record against the expected one, per-turn latency, and the judge's verdict with quotes.

Re-generate a text report without new API calls: `uv run python -m evals.report evals/results/<run>`.
Voice latency from bot logs: `uv run python -m evals.voice.latency_report evals/results/voice/<run>`.
