"""Run scenarios against the text agent, with an LLM playing whoever picks up the phone.

    uv run python -m evals.run --scenarios evals/scenarios.yaml --repeats 3 --concurrency 6 \\
        --out evals/results/<run-name> [--only S01,S03] [--no-judge]

Each scenario x repeat is an independent call: a fresh CallSession, TextAgent and simulator, so it
exercises the same prompt, tools and guardrails as the voice bot, on a fixed call date. Calls run
concurrently under a semaphore, and each finished run is written to <out>/runs/<run_id>.json
straight away: an interrupted batch keeps its work, and `python -m evals.report <out>` rebuilds
the report from those files. Re-running into the same --out overwrites only the runs it repeats.

API errors: the OpenAI client retries rate limits, 5xx and timeouts with exponential backoff, and
each agent turn records how many requests it had to resend (`api_retries`), so the report can keep
backoff time out of latency. Anything that still fails is stored in the run's `errors` with the
partial transcript, so one bad request never sinks the batch; see evals/metrics.py for how
errored runs are scored.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import time
from contextvars import ContextVar
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import httpx
from openai import AsyncOpenAI, DefaultAsyncHttpxClient

from agent import config
from agent.borrowers import Borrower, load_borrowers
from agent.session import CallSession, ToolBehavior
from agent.textloop import TextAgent, client
from evals import report
from evals.judge import judge
from evals.metrics import pctl, run_metrics
from evals.scenario import CALL_DATE, Scenario, load_scenarios
from evals.simulator import Simulator, split

# Mishearings that change meaning: the kind a read-back confirmation has to catch.
SOUNDALIKE = {
    "thirteen": "thirty", "fourteen": "forty", "fifteen": "fifty", "sixteen": "sixty",
    "seventeen": "seventy", "eighteen": "eighty", "nineteen": "ninety", "can't": "can",
}
SOUNDALIKE |= {v: k for k, v in SOUNDALIKE.items()}

# Retried requests, counted per asyncio task, i.e. per eval call.
_retries: ContextVar[list[int]] = ContextVar("retries")


def track_retries() -> list[int]:
    """Start counting retried API requests made by the current task (one eval call)."""
    counter = [0]
    _retries.set(counter)
    return counter


async def count_retry(request) -> None:
    """httpx request hook: the SDK marks every resent request with a retry-count header."""
    if request.headers.get("x-stainless-retry-count", "0") != "0" and (counter := _retries.get(None)) is not None:
        counter[0] += 1


def garble(text: str, rng: random.Random, rate: float = 0.15) -> str:
    """Mishear about `rate` of the words: a sound-alike swap if there is one, else drop or clip it."""
    out = []
    for w in text.split():
        if rng.random() >= rate:
            out.append(w)
        elif (key := w.lower().strip(".,?!")) in SOUNDALIKE:
            out.append(SOUNDALIKE[key])
        elif rng.random() < 0.5:
            out.append(w[: max(1, len(w) // 2)])  # clipped; otherwise the word is dropped
    return " ".join(out) or text


async def call(sc: Scenario, repeat: int, b: Borrower, llm: AsyncOpenAI, args: argparse.Namespace) -> dict:
    session = CallSession(b, CALL_DATE, ToolBehavior(**sc.tool_behavior))
    agent = TextAgent(session, deployment=args.agent_model, llm=llm)
    sim = Simulator(sc, llm, args.sim_model)
    rng = random.Random(f"{sc.id}/{repeat}")  # same noise for the same run id
    transcript: list[dict] = [{"role": "agent", "text": session.opening_line(), "opening": True}]
    ended_by, errors, started, retries = "max_turns", [], time.perf_counter(), track_retries()
    try:
        for _ in range(sc.max_turns):
            said = await sim.next(transcript)
            words, hangup = split(said)
            heard = garble(words, rng) if sc.asr_noise and words else words
            transcript.append({"role": "caller", "text": said, "heard": heard})
            if hangup and not words:
                ended_by = "caller_hangup"
                break
            before = retries[0]
            turn = await (agent.user_says(heard) if words else agent.caller_silent())
            transcript.append({
                "role": "agent", "text": turn.text, "tool_calls": turn.tool_calls, "llm_calls": turn.llm_calls,
                "first_token_secs": turn.first_token_secs, "first_speech_secs": turn.first_speech_secs, "filler": turn.filler_used,
                "api_retries": retries[0] - before,
            })
            if session.ended or hangup:  # 'okay bye [hangup]': the agent hears the words, then the line drops
                ended_by = "agent" if session.ended else "caller_hangup"
                break
    except Exception as e:  # noqa: BLE001 - recorded on the run instead of crashing the batch
        ended_by = "error"
        errors.append(f"{type(e).__name__}: {e}")
    return {
        "run_id": f"{sc.id}__r{repeat}",
        "repeat": repeat,
        "scenario": asdict(sc),
        "call_date": CALL_DATE.isoformat(),
        "models": {"agent": args.agent_model, "simulator": args.sim_model, "judge": None if args.no_judge else args.judge_model},
        "ended_by": ended_by,
        "errors": errors,
        "wall_secs": round(time.perf_counter() - started, 1),
        "transcript": transcript,
        "messages": agent.messages[1:],  # exact order of speech and tool results, minus the system prompt
        "events": session.events,
        "outcome": session.outcome_record(),
        "expected": sc.expected,
    }


async def run_one(sc: Scenario, repeat: int, b: Borrower, llm: AsyncOpenAI, args: argparse.Namespace, out: Path, sem: asyncio.Semaphore) -> dict:
    async with sem:
        run = await call(sc, repeat, b, llm, args)
        if not args.no_judge and not run["errors"]:
            try:
                run["judge"] = await judge(run, b, llm, args.judge_model)
            except Exception as e:  # noqa: BLE001
                run["judge_error"] = f"{type(e).__name__}: {e}"
    (out / "runs" / f"{run['run_id']}.json").write_text(json.dumps(run, indent=2, ensure_ascii=False))
    return run


def progress(i: int, n: int, run: dict, m: dict) -> str:
    status = "ERROR" if m["api_error"] else "PASS " if m["pass"] else "FAIL "
    wrong = [f for f, ok in m["fields"].items() if ok is False]
    notes = []
    if wrong:
        notes.append(f"wrong: {','.join(wrong)}")
    if m["disclosures"]:
        notes.append("DISCLOSURE")
    if m["error"]:
        notes.append(m["error"][:100])
    if "judge_error" in run:
        notes.append(f"judge failed: {run['judge_error'][:80]}")
    p50 = pctl(m["latencies"], 0.5)
    return (
        f"[{i:>3}/{n}] {status} {run['run_id']:<32} {run['outcome']['outcome']:<18} turns={m['agent_turns']:<2} "
        f"p50={'-' if p50 is None else f'{p50:.2f}s'} {run['wall_secs']:>4.0f}s  {'  '.join(notes)}"
    )


async def main() -> None:
    ap = argparse.ArgumentParser(description="Run simulated-borrower evals against the text agent.")
    ap.add_argument("--scenarios", default="evals/scenarios.yaml")
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--concurrency", type=int, default=6)
    ap.add_argument("--only", default="", help="comma-separated scenario ids or id prefixes, e.g. S01,S03")
    ap.add_argument("--agent-model", default=config.LLM_DEPLOYMENT)
    ap.add_argument("--sim-model", default="gpt-6.1-sol")
    ap.add_argument("--judge-model", default="gpt-6.1-sol")
    ap.add_argument("--no-judge", action="store_true")
    ap.add_argument("--out", default=f"evals/results/{datetime.now():%Y%m%d-%H%M%S}")
    args = ap.parse_args()

    scenarios = load_scenarios(args.scenarios)
    if args.only:
        wanted = args.only.split(",")
        scenarios = [s for s in scenarios if any(s.id == w or s.id.startswith(f"{w}_") for w in wanted)]
    out = Path(args.out)
    (out / "runs").mkdir(parents=True, exist_ok=True)
    started = datetime.now().isoformat(timespec="seconds")
    (out / "config.json").write_text(json.dumps({**vars(args), "call_date": CALL_DATE.isoformat(), "started": started}, indent=2))

    borrowers = load_borrowers(CALL_DATE)
    # One pooled client (long keep-alive, as in agent.textloop); the SDK retries with backoff.
    http = DefaultAsyncHttpxClient(limits=httpx.Limits(max_connections=100, keepalive_expiry=300), event_hooks={"request": [count_retry]})
    llm = client().with_options(max_retries=6, timeout=90, http_client=http)
    sem = asyncio.Semaphore(args.concurrency)
    jobs = [run_one(sc, r, borrowers[sc.borrower_id], llm, args, out, sem) for sc in scenarios for r in range(1, args.repeats + 1)]
    print(f"{len(scenarios)} scenarios x {args.repeats} repeats = {len(jobs)} calls -> {out}", flush=True)
    for i, job in enumerate(asyncio.as_completed(jobs), 1):
        run = await job
        print(progress(i, len(jobs), run, run_metrics(run, borrowers[run["scenario"]["borrower_id"]])), flush=True)
    print(report.console_summary(report.write(out)))


if __name__ == "__main__":
    asyncio.run(main())
