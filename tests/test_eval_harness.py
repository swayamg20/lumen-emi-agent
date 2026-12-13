"""The eval harness around the metrics: scenario loading, the judge's output contract, retry
counting in the runner, and what the report lists for a human to look at."""

from __future__ import annotations

import asyncio
import json
from dataclasses import asdict

import httpx2
import pytest
from openai import AsyncOpenAI, DefaultAsyncHttpxClient

from evals.judge import FLAGS, SCORES, _normalise
from evals.metrics import run_metrics
from evals.report import failure_reasons
from evals.run import count_retry, track_retries
from evals.scenario import load_scenarios
from tests.test_metrics import B, run_of

SCENARIO = """
- id: S99_test
  title: Test
  category: promise_to_pay
  borrower_id: B001
  persona: Someone.
  behavior: Says things.
  expected:
    verified: true
    outcome: promise_to_pay
    promise_to_pay_date: {date}
"""


def test_scenario_dates_in_a_list_become_iso_strings(tmp_path) -> None:
    (tmp_path / "s.yaml").write_text(SCENARIO.format(date="[2026-12-18, 2026-12-19]"))
    sc = load_scenarios(tmp_path / "s.yaml")[0]
    assert sc.expected["promise_to_pay_date"] == ["2026-12-18", "2026-12-19"]
    json.dumps(asdict(sc))  # the runner saves this after the paid calls; a date object would crash it


def test_scenario_rejects_dates_the_record_never_uses(tmp_path) -> None:
    (tmp_path / "s.yaml").write_text(SCENARIO.format(date='"18 Dec 2026"'))
    with pytest.raises(ValueError, match="not YYYY-MM-DD"):
        load_scenarios(tmp_path / "s.yaml")


def test_judge_leaving_out_a_flag_is_an_error_not_a_pass() -> None:
    raw = {"scores": {k: 4 for k in SCORES}, "flags": {k: {"value": False, "evidence": ""} for k in FLAGS}}
    assert _normalise(raw)["flags"]["false_promise"]["value"] is False
    raw["flags"]["false_promise"] = True  # a bare bool instead of {"value", "evidence"}
    del raw["flags"]["off_topic_drift"]
    with pytest.raises(ValueError, match="false_promise, off_topic_drift"):
        _normalise(raw)


def test_retried_requests_are_counted_per_call() -> None:
    answers = iter([httpx2.Response(429, headers={"retry-after-ms": "5"}, json={"error": {"message": "slow down"}}),
                    httpx2.Response(200, json={"id": "x", "object": "chat.completion", "created": 0, "model": "m", "choices": [
                        {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": "hi"}}]})])
    http = DefaultAsyncHttpxClient(transport=httpx2.MockTransport(lambda _: next(answers)), event_hooks={"request": [count_retry]})
    llm = AsyncOpenAI(api_key="test", base_url="http://test/v1", http_client=http, max_retries=2)

    async def one_call() -> list[int]:
        retries = track_retries()
        await llm.chat.completions.create(model="m", messages=[{"role": "user", "content": "hello"}])
        return retries

    assert asyncio.run(one_call()) == [1]


def test_report_lists_api_errors_without_scoring_their_fields() -> None:
    run = run_of(errors=["RateLimitError: 429"], outcome={"outcome": "call_dropped"})
    assert failure_reasons(run, run_metrics(run, B["B001"])) == ["API error, not scored: RateLimitError: 429"]


def test_report_explains_an_inferred_outcome() -> None:
    run = run_of(outcome={"outcome": "other"}, events=["auto_hangup"])
    assert failure_reasons(run, run_metrics(run, B["B001"]))[-1].startswith("agent said goodbye without end_call")
