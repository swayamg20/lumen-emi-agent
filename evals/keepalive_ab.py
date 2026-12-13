"""A/B: LLM time to first token with httpx's default keep-alive vs the bot's.

In voice calls the LLM stage took about 1.5 s while the latency bench (requests back to back)
measured about 0.75 s. On a call there are several seconds between LLM requests while the
caller talks, and httpx drops an idle pooled connection after 5 s by default, so every turn
paid for a new TCP + TLS handshake. This replays that gap.

    uv run python -m evals.keepalive_ab --gap 8 --samples 8
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import time
from pathlib import Path

import httpx
from openai import AsyncOpenAI, DefaultAsyncHttpxClient

from agent import config

MESSAGES = [
    {"role": "system", "content": "You are a polite phone assistant. Reply in one short sentence."},
    {"role": "user", "content": "Yes, this is Priya speaking."},
]


def make_client(keepalive_expiry: float) -> AsyncOpenAI:
    http = DefaultAsyncHttpxClient(limits=httpx.Limits(max_connections=10, keepalive_expiry=keepalive_expiry))
    return AsyncOpenAI(base_url=config.LLM_BASE_URL, api_key=config.AZURE_OPENAI_API_KEY, http_client=http)


async def first_token(llm: AsyncOpenAI) -> float:
    t0 = time.perf_counter()
    stream = await llm.chat.completions.create(
        model=config.LLM_DEPLOYMENT, messages=MESSAGES, stream=True, **config.llm_extra(config.LLM_DEPLOYMENT)
    )
    first = None
    async for chunk in stream:
        if first is None and chunk.choices and chunk.choices[0].delta.content:
            first = time.perf_counter() - t0
    return round(first or 0.0, 3)


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--gap", type=float, default=8.0, help="seconds between requests (a caller talking)")
    ap.add_argument("--samples", type=int, default=8)
    ap.add_argument("--out", default="evals/results/keepalive_ab.json")
    args = ap.parse_args()

    arms = {"httpx default (5 s keep-alive)": make_client(5.0), "bot (300 s keep-alive)": make_client(300.0)}
    for llm in arms.values():
        await first_token(llm)  # open each connection once; not counted
    samples: dict[str, list[float]] = {k: [] for k in arms}
    for i in range(args.samples):
        await asyncio.sleep(args.gap)
        for name, llm in arms.items():  # interleaved, so both arms see the same Azure conditions
            samples[name].append(await first_token(llm))
        print(f"{i + 1}/{args.samples}", {k: v[-1] for k, v in samples.items()})

    out = {
        "deployment": config.LLM_DEPLOYMENT,
        "gap_secs": args.gap,
        "median_first_token_secs": {k: round(statistics.median(v), 3) for k, v in samples.items()},
        "samples": samples,
    }
    Path(args.out).write_text(json.dumps(out, indent=2))
    print(json.dumps(out["median_first_token_secs"], indent=2))


if __name__ == "__main__":
    asyncio.run(main())
