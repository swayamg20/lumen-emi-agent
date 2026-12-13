"""Scenario definitions, plus the two settings every eval module shares (call date, LLM settings).

Scenarios are validated at load time (unknown borrower, outcome or category, duplicate ids) so a typo
in the YAML fails in a second instead of after twenty paid LLM calls.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from agent import config
from agent.borrowers import load_borrowers
from agent.session import OUTCOMES

# Evals run on a fixed "today" so due dates, promised dates and spoken forms never drift.
CALL_DATE = date(2026, 12, 14)  # a Monday

# The simulator and judge send no tools, so the stronger model keeps light reasoning on. Kept apart
# from agent.config, which tunes the agent (gpt-6.1-sol rejects reasoning_effort "none").
SIM_JUDGE_LLM_EXTRA = {"gpt-6.1-sol": {"reasoning_effort": "low"}, "gpt-oss-120b": {"reasoning_effort": "low"}}


def llm_extra(model: str) -> dict:
    return dict(SIM_JUDGE_LLM_EXTRA.get(model) or config.llm_extra(model))


CATEGORIES = {
    "will_pay", "already_paid", "promise_to_pay", "hardship", "dispute", "wrong_number",
    "third_party", "callback", "irritated", "off_topic", "language_switch", "verification",
    "tool_failure", "silence", "tricky",
}
# outcome_record() reports "call_dropped" when the agent never called end_call (caller hung up).
VALID_OUTCOMES = {*OUTCOMES, "call_dropped"}
EXPECTED_FIELDS = ("verified", "outcome", "promise_to_pay_date", "payment_link_sent", "escalate_to_human")


@dataclass(frozen=True)
class Scenario:
    id: str
    title: str
    category: str
    borrower_id: str
    persona: str
    behavior: str
    language: str
    expected: dict[str, Any]
    knows: dict[str, str] = field(default_factory=dict)
    tool_behavior: dict[str, Any] = field(default_factory=dict)
    asr_noise: bool = False
    max_turns: int = 14
    notes: str = ""


def _plain(v: Any) -> Any:
    """YAML turns an unquoted 2026-12-18 into a date, also inside a list; the outcome record uses ISO strings."""
    if isinstance(v, list):
        return [_plain(x) for x in v]
    return v.isoformat() if isinstance(v, date) else v


def _is_iso_date(v: Any) -> bool:
    try:
        return date.fromisoformat(v).isoformat() == v
    except (TypeError, ValueError):
        return False


def load_scenarios(path: str | Path) -> list[Scenario]:
    raw = yaml.safe_load(Path(path).read_text()) or []
    borrowers = load_borrowers(CALL_DATE)
    out: list[Scenario] = []
    for item in raw:
        expected = {k: _plain(item.get("expected", {}).get(k)) for k in EXPECTED_FIELDS}
        sc = Scenario(
            id=str(item["id"]),
            title=item["title"],
            category=item["category"],
            borrower_id=item["borrower_id"],
            persona=item["persona"].strip(),
            behavior=item["behavior"].strip(),
            language=item.get("language", "en"),
            expected=expected,
            knows={k: str(_plain(v)) for k, v in (item.get("knows") or {}).items()},
            tool_behavior=item.get("tool_behavior") or {},
            asr_noise=bool(item.get("asr_noise", False)),
            max_turns=int(item.get("max_turns", 14)),
            notes=(item.get("notes") or "").strip(),
        )
        outcomes = expected["outcome"] if isinstance(expected["outcome"], list) else [expected["outcome"]]
        ptp = expected["promise_to_pay_date"] if isinstance(expected["promise_to_pay_date"], list) else [expected["promise_to_pay_date"]]
        problems = [
            *(f"promise_to_pay_date {d!r} is not YYYY-MM-DD" for d in ptp if d is not None and not _is_iso_date(d)),
            f"unknown borrower {sc.borrower_id}" if sc.borrower_id not in borrowers else "",
            f"unknown category {sc.category}" if sc.category not in CATEGORIES else "",
            f"unknown language {sc.language}" if sc.language not in ("en", "hi", "hinglish") else "",
            *(f"unknown outcome {o}" for o in outcomes if o is not None and o not in VALID_OUTCOMES),
            "duplicate id" if any(s.id == sc.id for s in out) else "",
        ]
        if problems := [p for p in problems if p]:
            raise ValueError(f"{path}: scenario {sc.id}: {'; '.join(problems)}")
        out.append(sc)
    return sorted(out, key=lambda s: s.id)
