"""LLM time-to-first-token on the agent's real prompt, per model.

The LLM is the biggest and most variable part of a turn's latency, so model choice was made on
numbers, not on reputation. Each sample is a real turn from a call (the opening answer, and the
turn after verification, which needs a tool round trip) sent on a warm connection, the way the
bot sends it.

    uv run python -m evals.latency_bench --models gpt-6-luna gpt-oss-120b --samples 15
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import time
from datetime import date
from pathlib import Path

from agent.borrowers import load_borrowers
from agent.session import CallSession, ToolBehavior
from agent.textloop import TextAgent, client

TODAY = date(2026, 12, 14)


def pct(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p * (len(xs) - 1))))]


async def sample(model: str, llm) -> dict:
    b = load_borrowers(TODAY)["B001"]
    s = CallSession(b, TODAY, ToolBehavior(simulate_latency=False))
    a = TextAgent(s, deployment=model, llm=llm)
    t1 = await a.user_says("Yes, speaking.")
    t2 = await a.user_says("It's the fourteenth of March, 1991.")
    return {
        "plain_first_token": t1.first_token_secs,
        "plain_first_speech": t1.first_speech_secs,
        "verify_first_token": t2.first_token_secs,
        "verify_full_reply": t2.first_speech_secs,  # includes the ack: when the caller first hears something
        "verify_llm_calls": t2.llm_calls,
        "verify_text": t2.text,
    }


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="+", default=["gpt-6-luna", "gpt-oss-120b", "gpt-6.1-sol"])
    ap.add_argument("--samples", type=int, default=15)
    ap.add_argument("--out", default="evals/results/latency_bench.json")
    args = ap.parse_args()

    results = {}
    for model in args.models:
        llm = client()
        await sample(model, llm)  # warm the connection; not counted
        rows = []
        for _ in range(args.samples):
            try:
                rows.append(await sample(model, llm))
            except Exception as e:  # keep going; count failures
                rows.append({"error": str(e)})
            await asyncio.sleep(0.2)
        ok = [r for r in rows if "error" not in r]
        summary = {"n": len(ok), "errors": len(rows) - len(ok)}
        for key in ("plain_first_token", "plain_first_speech", "verify_first_token"):
            xs = [r[key] for r in ok if r[key] is not None]
            if xs:
                summary[key] = {"median": round(statistics.median(xs), 3), "p90": round(pct(xs, 0.9), 3), "max": round(max(xs), 3)}
        results[model] = {"summary": summary, "samples": rows}
        print(model, json.dumps(summary))

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"measured_at": time.strftime("%Y-%m-%d %H:%M"), "results": results}, indent=2, ensure_ascii=False))
    print(f"saved {out}")


if __name__ == "__main__":
    asyncio.run(main())
