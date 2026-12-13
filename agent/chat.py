"""Type to the agent: `uv run python -m agent.chat B001`.

Lines can also be passed with --say, one per turn. Type /silence to simulate the caller going quiet.
"""

from __future__ import annotations

import argparse
import asyncio
import json

from agent import config
from agent.borrowers import load_borrowers
from agent.session import CallSession, ToolBehavior
from agent.textloop import TextAgent


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("borrower", default="B001", nargs="?")
    ap.add_argument("--say", action="append", default=[])
    ap.add_argument("--deployment", default=None)
    ap.add_argument("--link-failures", type=int, default=0)
    args = ap.parse_args()

    today = config.call_date()
    borrower = load_borrowers(today)[args.borrower]
    session = CallSession(borrower, today, ToolBehavior(payment_link_failures=args.link_failures))
    agent = TextAgent(session, deployment=args.deployment)
    print(f"AGENT: {session.opening_line()}")
    lines = list(args.say)
    while not session.ended:
        if lines:
            text = lines.pop(0)
            print(f"YOU:   {text}")
        elif args.say:
            break
        else:
            text = input("YOU:   ")
        turn = await (agent.caller_silent() if text.strip() == "/silence" else agent.user_says(text))
        for tc in turn.tool_calls:
            print(f"       [{tc['name']}({json.dumps(tc['args'], ensure_ascii=False)})]")
        print(f"AGENT: {turn.text}   ({turn.first_speech_secs}s{' filler' if turn.filler_used else ''})")
    print(json.dumps(session.outcome_record(), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
