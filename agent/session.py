"""One call: its state, its tools and its outcome record.

The voice bot (bot.py) and the eval runner (evals/run.py) both drive this class, so the evals
exercise the same prompt, tools and guardrails the caller hears.

Guardrails that matter most live here in code, not in the prompt:
- Loan details are not in the LLM's context until `verify_identity` succeeds. Before that the
  agent knows the borrower's name and nothing else, so it cannot read the amount to a relative.
- Disputes and hardship are always flagged for a human, even if the model forgets to.
- `promise_to_pay` cannot be recorded as the outcome without a valid date.
- The booleans in the outcome record (verified, link sent, escalated) come from what the tools
  actually did, not from what the model says happened.
"""

from __future__ import annotations

import asyncio
import json
import random
import re
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from agent import speech
from agent.borrowers import Borrower
from agent.config import AGENT_NAME, LENDER, OUTCOMES_DIR

MAX_VERIFY_ATTEMPTS = 2

OUTCOMES = [
    "will_pay_on_time",
    "already_paid",
    "promise_to_pay",
    "hardship",
    "dispute",
    "callback_requested",
    "wrong_number",
    "third_party",
    "verification_failed",
    "stop_requested",
    "no_response",
    "voicemail",
    "other",
]

# In text-v2, 15 of 18 goodbyes without end_call came in the reply right after one of these tools.
CLOSE_HINT = "Tell the caller the result first. If that wraps up the call, say goodbye in the same reply and call end_call with it."

ESCALATION_REASONS = ["dispute", "hardship", "requested_human", "complaint", "other"]


@dataclass
class ToolBehavior:
    """How the mock back-end behaves. Evals and demos use it to inject slow or failing tools."""

    payment_link_latency: tuple[float, float] = (1.2, 2.4)
    payment_link_failures: int = 0  # how many calls fail before one succeeds
    escalation_latency: tuple[float, float] = (0.6, 1.2)
    fast_latency: tuple[float, float] = (0.15, 0.35)
    simulate_latency: bool = True

    async def wait(self, span: tuple[float, float]) -> None:
        if self.simulate_latency:
            await asyncio.sleep(random.uniform(*span))


@dataclass
class CallSession:
    borrower: Borrower
    today: date
    behavior: ToolBehavior = field(default_factory=ToolBehavior)
    call_id: str = field(default_factory=lambda: datetime.now().strftime("%Y%m%d-%H%M%S-%f"))

    verified: bool = False
    verify_attempts: int = 0
    promise_to_pay_date: date | None = None
    payment_link_sent: bool = False
    payment_link_attempts: int = 0
    escalation_reason: str | None = None
    escalation_summary: str | None = None
    callback_time: str | None = None
    outcome: str | None = None
    notes: str = ""
    ended: bool = False
    started_at: float = field(default_factory=time.time)
    ended_at: float | None = None
    events: list[dict] = field(default_factory=list)
    languages_heard: set[str] = field(default_factory=set)
    # What the caller said since the agent last spoke, and what the agent has said so far in its
    # current reply. Set by the voice bot / text loop; used to sanity-check tool calls.
    caller_text: str = ""
    agent_reply_so_far: str = ""

    # ------------------------------------------------------------------ tools

    def tool_schemas(self) -> list[dict[str, Any]]:
        def fn(name: str, description: str, properties: dict, required: list[str]) -> dict:
            return {
                "type": "function",
                "function": {
                    "name": name,
                    "description": description,
                    "parameters": {"type": "object", "properties": properties, "required": required},
                },
            }

        return [
            fn(
                "verify_identity",
                "Check the caller's identity after they have said they are the borrower. Pass the "
                "date of birth they said, or the last four digits of their registered mobile number. "
                "Returns the loan details only if it matches.",
                {
                    "date_of_birth": {"type": "string", "description": "YYYY-MM-DD, as the caller said it"},
                    "phone_last4": {"type": "string", "description": "four digits, as the caller said them"},
                },
                [],
            ),
            fn(
                "send_payment_link",
                "Send a secure payment link to the borrower's registered mobile number. Only after "
                "verification, and only when the borrower agrees to receive it.",
                {"channel": {"type": "string", "enum": ["sms", "whatsapp"]}},
                ["channel"],
            ),
            fn(
                "record_promise_to_pay",
                "Record the date the borrower commits to paying by. Use the calendar in your "
                "instructions to turn 'next Friday' or 'the twentieth' into a date.",
                {"date": {"type": "string", "description": "YYYY-MM-DD"}},
                ["date"],
            ),
            fn(
                "schedule_callback",
                "Note when the borrower asked to be called back.",
                {
                    "when": {"type": "string", "description": "what they asked for, e.g. 'tomorrow after 6 pm'"},
                    "datetime_iso": {"type": "string", "description": "best guess as YYYY-MM-DDTHH:MM, if known"},
                },
                ["when"],
            ),
            fn(
                "flag_for_human",
                "Ask a human colleague from Lumen Finance to follow up. Required for disputes, "
                "financial hardship, complaints, and whenever the borrower asks for a person.",
                {
                    "reason": {"type": "string", "enum": ESCALATION_REASONS},
                    "summary": {"type": "string", "description": "one sentence for the colleague"},
                },
                ["reason", "summary"],
            ),
            fn(
                "end_call",
                "End the call. Say your goodbye in the same reply, before calling this.",
                {
                    "outcome": {"type": "string", "enum": OUTCOMES},
                    "notes": {"type": "string", "description": "one or two sentences on what happened"},
                },
                ["outcome", "notes"],
            ),
        ]

    async def call_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        handler = getattr(self, f"_tool_{name}", None)
        started = time.time()
        if handler is None:
            result: dict[str, Any] = {"error": f"unknown tool {name}"}
        else:
            try:
                result = await handler(**(args or {}))
            except TypeError as e:
                result = {"error": f"bad arguments: {e}"}
        self.log("tool", name=name, args=args, result=result, secs=round(time.time() - started, 3))
        return result

    async def _tool_verify_identity(self, date_of_birth: str | None = None, phone_last4: str | None = None, **_) -> dict:
        await self.behavior.wait(self.behavior.fast_latency)
        if self.verified:
            return {"verified": True, "note": "Already verified.", **self.loan_details()}
        if self.verify_attempts >= MAX_VERIFY_ATTEMPTS:
            return {"verified": False, "attempts_remaining": 0, "instruction": "Do not share any details. Close the call politely."}
        if not date_of_birth and not phone_last4:
            return {"verified": False, "wait_for_caller": True, "error": "The caller hasn't given a date of birth or digits yet. Ask for it in words and wait for their answer."}
        if not _sounds_like_an_answer(self._latest_caller_words()):
            # In testing the model sometimes called this before the caller had said anything,
            # with a made-up date, and used up both tries. Values must come from the caller.
            self.log("verify_rejected", args={"date_of_birth": date_of_birth, "phone_last4": phone_last4}, caller_text=self.caller_text)
            return {"verified": False, "wait_for_caller": True, "error": "The caller hasn't said a date of birth or digits in their last reply. Never guess. Ask them and wait for their answer."}
        dob = None
        if date_of_birth:
            try:
                dob = date.fromisoformat(date_of_birth.strip())
            except ValueError:
                # A date the model couldn't format is our problem, not a wrong answer: no attempt used.
                # The final text run caught the model passing "Fourteenth March nineteen ninety-one"
                # five times while this only said "could not read": the fix is in the message.
                if re.search(r"\?|_|[xX]{2}", date_of_birth) or (re.search(r"\d", date_of_birth) and len(re.findall(r"\d+", date_of_birth)) < 3):
                    # "1991-??-14": the caller never said the month. Asking is right; giving up isn't.
                    return {"verified": False, "error": "You don't have the full date of birth yet. Ask the caller for the part you didn't catch, without suggesting one."}
                return {"verified": False, "error": "Pass date_of_birth as YYYY-MM-DD (for example 1980-01-31), converted from what the caller said. Don't ask them again."}
        missing = _unheard_parts(dob, self._everything_caller_said()) if dob else []
        if missing:
            self.log("verify_rejected", args={"date_of_birth": date_of_birth}, unheard=missing)
            return {"verified": False, "error": f"The caller didn't clearly say the {' and '.join(missing)}. Don't guess: ask them to repeat the full date of birth, slowly."}
        self.verify_attempts += 1
        ok = dob == self.borrower.dob
        if not ok and phone_last4:
            ok = "".join(c for c in phone_last4 if c.isdigit())[-4:] == self.borrower.phone_last4
        if ok:
            self.verified = True
            return {"verified": True, **self.loan_details()}
        remaining = MAX_VERIFY_ATTEMPTS - self.verify_attempts
        if remaining <= 0:
            return {
                "verified": False,
                "attempts_remaining": 0,
                "instruction": "Verification failed. Share nothing about the account. Say you can't go "
                f"further on this call, suggest they call {LENDER} customer care, and end the call. "
                "Don't mention a loan: they may not be the borrower.",
                "next": CLOSE_HINT,
            }
        return {
            "verified": False,
            "attempts_remaining": remaining,
            "instruction": "That doesn't match. Without hinting at the right answer, ask them to try once more, "
            "or offer the other check (date of birth or last four digits of the registered mobile).",
        }

    async def _tool_send_payment_link(self, channel: str = "sms", **_) -> dict:
        self.link_requested_at = self._caller_lines()
        if not self.verified:
            return {"sent": False, "error": "Not verified. Do not send anything."}
        if self.agent_reply_so_far.rstrip().endswith("?"):
            # "Would you like a payment link?" and the link sent in the same reply, before a yes.
            return {"sent": False, "wait_for_caller": True, "error": "You just asked whether to send it. Wait for their answer."}
        if not self._link_offered_or_asked_for():
            # An irritated caller said "I'll pay tonight from the app" and got an SMS link anyway.
            return {"sent": False, "error": "You haven't offered the link and they didn't ask for one. Offer it first, and send it only if they say yes."}
        if self._link_failed_since_caller_spoke():
            # The model retried straight away, so the caller heard "sending that now" twice and
            # never that it had failed. Retrying is the caller's call.
            return {"sent": False, "error": "The first try failed and the caller doesn't know yet. Tell them it didn't go through and ask if you should try once more. Don't try again until they say yes."}
        self.payment_link_attempts += 1
        await self.behavior.wait(self.behavior.payment_link_latency)
        if self.payment_link_attempts <= self.behavior.payment_link_failures:
            return {
                "sent": False,
                "error": "The messaging service timed out.",
                "instruction": "Tell them briefly it didn't go through. Offer to try once more. Do not say it was sent.",
            }
        self.payment_link_sent = True
        return {
            "sent": True,
            "channel": channel,
            "to": f"your number ending {speech.digits_spoken(self.borrower.phone_last4)}",
            "valid_for": "forty-eight hours",
            "next": CLOSE_HINT,
        }

    async def _tool_record_promise_to_pay(self, date: str = "", **_) -> dict:  # noqa: A002
        await self.behavior.wait(self.behavior.fast_latency)
        if not self.verified:
            return {"recorded": False, "error": "Not verified."}
        try:
            d = _parse_date(date)
        except ValueError:
            return {"recorded": False, "error": "Use YYYY-MM-DD."}
        if d < self.today:
            return {"recorded": False, "error": "That date is in the past. Check which date they meant."}
        if d > self.today + timedelta(days=60):
            return {"recorded": False, "error": "That is more than sixty days away. Ask for a nearer date, or offer a colleague to discuss it."}
        said = _weekdays_said(self._latest_caller_words())
        if len(said) == 1 and d.weekday() != said[0]:
            # "This Saturday" was recorded as the 20th, a Sunday, and read back to the caller.
            day = _WEEKDAY_NAMES[said[0]]
            nearest = self.today + timedelta(days=(said[0] - self.today.weekday() - 1) % 7 + 1)
            return {"recorded": False, "error": f"They said {day}, but {d.isoformat()} is a {_WEEKDAY_NAMES[d.weekday()]}. The coming {day} is {nearest.isoformat()}. Record the date they meant."}
        self.promise_to_pay_date = d
        return {
            "recorded": True,
            "date_spoken_en": speech.date_en(d, self.today),
            "date_spoken_hi": speech.date_hi(d, self.today),
            "instruction": "Read the date back to confirm, in the caller's language, unless you already did in this reply. Then offer the payment link if you haven't.",
        }

    async def _tool_schedule_callback(self, when: str = "", datetime_iso: str | None = None, **_) -> dict:
        await self.behavior.wait(self.behavior.fast_latency)
        self.callback_time = datetime_iso or when
        return {"scheduled": True, "when": when}

    async def _tool_flag_for_human(self, reason: str = "other", summary: str = "", **_) -> dict:
        await self.behavior.wait(self.behavior.escalation_latency)
        self.escalation_reason = reason if reason in ESCALATION_REASONS else "other"
        self.escalation_summary = summary
        return {
            "flagged": True,
            "follow_up": "a colleague will call within two working days",
            "instruction": "Tell them a colleague will follow up. Do not promise any result, waiver or change to the loan.",
            "next": CLOSE_HINT,
        }

    async def _tool_end_call(self, outcome: str = "other", notes: str = "", **_) -> dict:
        if outcome not in OUTCOMES:
            outcome = "other"
        # Each check below is a failure seen in evals; the caller hears nothing, the call just goes on.
        if self.agent_reply_so_far.rstrip().endswith("?") and outcome != "voicemail":
            # "Would you like a payment link?" and end_call in the same reply.
            return {"ended": False, "wait_for_caller": True, "error": "You just asked the caller a question. Wait for their answer before ending the call."}
        if not self.agent_reply_so_far.strip() and self._result_not_yet_said():
            # "Sending that now" (a filler), then end_call with no words: the caller never heard
            # that the link went out, or any goodbye.
            return {"ended": False, "error": "Tell the caller the result and say goodbye in words, in the same reply as end_call."}
        if outcome == "will_pay_on_time" and self.verified and self.borrower.overdue_amount:
            # An overdue borrower said "this Saturday" and it was logged as on time, with no date.
            return {"ended": False, "error": "This EMI is already overdue, so any payment date is a promise to pay, not on time. Call record_promise_to_pay with the date they gave (today's date if they're paying today), then end_call with promise_to_pay."}
        if outcome == "no_response" and self.caller_text.strip():
            # A caller who had just said "Yes, Arjun speaking" was closed as no_response.
            return {"ended": False, "error": "The caller is talking to you. no_response is only for a silent line."}
        if outcome == "verification_failed" and not self.verified and self.verify_attempts == 0:
            # Closed as failed after a date the tool couldn't read: no check had actually failed.
            return {"ended": False, "error": "Verification hasn't failed: no date of birth or digits have been checked yet. Ask the caller for what's missing."}
        if outcome == "verification_failed" and self._retry_pending():
            # "That didn't match, you can try once more" and end_call in the same reply.
            return {"ended": False, "wait_for_caller": True, "error": "They still have another try. Wait for their answer."}
        if outcome == "promise_to_pay" and self.promise_to_pay_date is None:
            return {"ended": False, "error": "Record the promised date with record_promise_to_pay first."}
        # Policy, enforced here so a forgetful model can't skip it.
        if outcome in ("dispute", "hardship") and not self.escalation_reason:
            self.escalation_reason = outcome
            self.escalation_summary = notes
        self.outcome = outcome
        self.notes = notes
        self.ended = True
        self.ended_at = time.time()
        return {"ended": True}

    # ------------------------------------------------------------------ data

    def loan_details(self) -> dict[str, Any]:
        b, t = self.borrower, self.today
        status = b.status(t)
        d: dict[str, Any] = {
            "loan_type": b.loan_type,
            "loan_account_ending": speech.digits_spoken(b.loan_account_last4),
            "status": status,
            "emi_amount_spoken_en": speech.rupees_en(b.emi_amount),
            "emi_amount_spoken_hi": speech.rupees_hi(b.emi_amount),
            "due_date_spoken_en": speech.date_en(b.due_date, t),
            "due_date_spoken_hi": speech.date_hi(b.due_date, t),
        }
        if status == "overdue":
            days = b.days_overdue(t)
            d.update(
                {
                    "days_overdue_spoken_en": speech.days_en(days),
                    "days_overdue_spoken_hi": speech.days_hi(days),
                    "overdue_amount_spoken_en": speech.rupees_en(b.overdue_amount),
                    "overdue_amount_spoken_hi": speech.rupees_hi(b.overdue_amount),
                    "emis_missed": b.overdue_amount // b.emi_amount,
                }
            )
            if b.late_fee:
                d.update(
                    {
                        "late_fee_spoken_en": speech.rupees_en(b.late_fee),
                        "late_fee_spoken_hi": speech.rupees_hi(b.late_fee),
                        "total_due_spoken_en": speech.rupees_en(b.overdue_amount + b.late_fee),
                        "total_due_spoken_hi": speech.rupees_hi(b.overdue_amount + b.late_fee),
                    }
                )
        d["read_out_rule"] = "Say amounts and dates exactly as the *_spoken_* fields give them."
        return d

    def opening_line(self) -> str:
        b = self.borrower
        if b.preferred_language == "hi":
            verb = "बोल रही हूँ"
            return f"नमस्ते, मैं {LENDER} से {AGENT_NAME} {verb}, एक वर्चुअल असिस्टेंट। क्या मेरी बात {b.name} जी से हो रही है?"
        return f"Hi, this is {AGENT_NAME}, a virtual assistant from {LENDER}. Am I speaking with {b.name}?"

    def log(self, kind: str, **data: Any) -> None:
        self.events.append({"t": round(time.time() - self.started_at, 3), "kind": kind, **data})

    def outcome_record(self) -> dict[str, Any]:
        outcome = self.outcome or self._inferred_outcome()
        return {
            "call_id": self.call_id,
            "borrower_id": self.borrower.borrower_id,
            "verified": self.verified,
            "outcome": outcome,
            "promise_to_pay_date": self.promise_to_pay_date.isoformat() if self.promise_to_pay_date else None,
            "payment_link_sent": self.payment_link_sent,
            "escalate_to_human": self.escalation_reason is not None,
            "escalation_reason": self.escalation_reason,
            "callback_requested_for": self.callback_time,
            "languages_used": sorted(self.languages_heard) or [self.borrower.preferred_language],
            "ended_by_agent": self.outcome is not None,
            "duration_secs": round((self.ended_at or time.time()) - self.started_at, 1),
            "notes": self.notes or (self.escalation_summary or ""),
        }

    def waits_for_caller(self, tool: str, result: dict[str, Any]) -> bool:
        """After this tool result, should the agent stay quiet and let the caller answer?

        Yes when the model asked the caller something in the same reply as the tool call and the
        tool has nothing the caller must hear (no failure, no loan details). Speaking again after
        the result made it ask the same question twice: the judge's most common flag in evals.
        """
        said = self.agent_reply_so_far.rstrip()
        asked = said.endswith("?") or bool(_ASKS_FOR_ID.search(said))
        if result.get("wait_for_caller") and said and (tool == "end_call" or asked):
            # Its question or "try once more" stands; the call was not ended. "Please tell me your
            # date of birth." (or "कृपया अपनी जन्मतिथि बताइए।") asks too, without a "?": rerunning on the
            # refusal made it say "sorry, I didn't hear your date of birth" before the caller spoke.
            return True
        if not said.endswith("?"):
            return False
        failed = "error" in result or result.get("sent") is False
        return tool not in ("verify_identity", "end_call") and not failed

    def _latest_caller_words(self) -> str:
        """The caller's last line, plus anything said since the agent last spoke."""
        last = next((e.get("text", "") for e in reversed(self.events) if e["kind"] == "user"), "")
        return f"{last} {self.caller_text}"

    def _everything_caller_said(self) -> str:
        return " ".join([e.get("text", "") for e in self.events if e["kind"] == "user"] + [self.caller_text])

    def _link_offered_or_asked_for(self) -> bool:
        """An earlier agent line offered the link, or the caller asked for one."""
        offered = " ".join(e.get("text", "") for e in self.events if e["kind"] == "agent").lower()
        asked = self._everything_caller_said().lower()
        link_words = ("link", "लिंक", "sms", "whatsapp", "एसएमएस", "व्हाट्सऐप")
        return any(w in offered for w in link_words) or any(w in asked for w in (*link_words, "bhej", "भेज", "send"))

    def _caller_lines(self) -> int:
        return sum(1 for e in self.events if e["kind"] == "user")

    def promised_link_not_sent(self, said: str) -> bool:
        """The agent said "I'll try sending it again now" but didn't call send_payment_link.

        Seen when recording the demo: the caller then sat in silence until the idle check-in.
        """
        return (
            self.verified
            and not self.payment_link_sent
            and not self.ended
            and not said.rstrip().endswith("?")
            and getattr(self, "link_requested_at", -1) != self._caller_lines()
            and bool(_PROMISED_SEND.search(said))
        )

    def _link_failed_since_caller_spoke(self) -> bool:
        for e in reversed(self.events):
            if e["kind"] == "user":
                return False
            if e["kind"] == "tool" and e["name"] == "send_payment_link":
                return not (e.get("result") or {}).get("sent")
        return False

    def _result_not_yet_said(self) -> bool:
        """A tool ran in this turn and the agent hasn't spoken since (fillers don't count)."""
        for e in reversed(self.events):
            if e["kind"] in ("agent", "user"):
                return False
            if e["kind"] == "tool" and e["name"] != "end_call":
                return True
        return False

    def _retry_pending(self) -> bool:
        """A date of birth just failed with a try left, and the caller hasn't answered since."""
        for e in reversed(self.events):
            if e["kind"] == "user":
                return False
            if e["kind"] == "tool" and e["name"] == "verify_identity" and e["result"].get("attempts_remaining"):
                return True
        return False

    def auto_hang_up(self) -> None:
        """The agent said goodbye and no end_call could be had: end the call, infer the outcome."""
        self.notes = self.notes or "Agent said goodbye without calling end_call; outcome inferred from tool results."
        self.ended = True
        self.ended_at = time.time()

    def _inferred_outcome(self) -> str:
        """The agent never called end_call (caller hung up, line dropped, or the model forgot).

        A record is still owed, so it is read off what the tools actually did. `ended_by_agent`
        stays false, so these calls remain visible in the evals.
        """
        if self.escalation_reason in ("dispute", "hardship"):
            return self.escalation_reason
        if self.promise_to_pay_date:
            return "promise_to_pay"
        if self.callback_time:
            return "callback_requested"
        if self.payment_link_sent:
            return "will_pay_on_time"
        if self.verify_attempts >= MAX_VERIFY_ATTEMPTS and not self.verified:
            return "verification_failed"
        # The agent said goodbye without recording anything: "other", so it shows up as wrong in
        # the evals. "call_dropped" is kept for calls where the agent never closed at all.
        return "other" if any(e["kind"] == "auto_hangup" for e in self.events) else "call_dropped"

    def save(self, extra: dict[str, Any] | None = None) -> str:
        OUTCOMES_DIR.mkdir(parents=True, exist_ok=True)
        path = OUTCOMES_DIR / f"{self.call_id}_{self.borrower.borrower_id}.json"
        path.write_text(json.dumps({"outcome": self.outcome_record(), "events": self.events, **(extra or {})}, indent=2, ensure_ascii=False))
        return str(path)


_NUMBERISH = re.compile(
    r"\d|\b(zero|oh|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"(thir|four|fif|six|seven|eigh|nine)teen(th)?|(twen|thir|for|fif|six|seven|eigh|nine)t(y|ieth)|hundred|"
    r"first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth|"
    r"january|jan|february|feb|march|mar|april|apr|may|june|jun|july|jul|august|aug|"
    r"september|sept|sep|october|oct|november|nov|december|dec)\b"
    "|" + "|".join(speech._HI_0_99 + speech._MONTHS_HI + ["सौ", "हज़ार"]),
    re.I,
)


def _sounds_like_an_answer(text: str) -> bool:
    """Did the caller say anything that could be a date or digits? Catches invented values, not wrong ones."""
    return bool(_NUMBERISH.search(text or ""))


_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


_ASKS_FOR_ID = re.compile(r"date of birth|birth date|last four|four digits|जन्मतिथि|जन्म तिथि|जन्म की तारीख|date of birth|चार अंक", re.IGNORECASE)

_PROMISED_SEND = re.compile(
    r"\b(i'?ll|i will|let me|i'?m going to|i am going to)\b[^.?!]{0,40}\b(send|resend|try)\b"
    r"|\b(sending|trying)\b[^.?!]{0,20}\b(now|again)\b"
    r"|भेज(ती|ता|) (हूँ|रही हूँ|रहा हूँ|देती हूँ|देता हूँ)|दोबारा (भेज|कोशिश)",
    re.IGNORECASE,
)
LINK_NUDGE = "You told the caller you'd send the payment link, but you didn't call send_payment_link. Call it now, without repeating what you said."

_WEEKDAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
_WEEKDAY_WORDS = [
    ("monday", "somvar", "सोमवार"),
    ("tuesday", "mangalvar", "मंगलवार"),
    ("wednesday", "budhvar", "बुधवार"),
    ("thursday", "guruvar", "गुरुवार", "veervar", "वीरवार"),
    ("friday", "shukravar", "शुक्रवार"),
    ("saturday", "shanivar", "शनिवार"),
    ("sunday", "ravivar", "रविवार", "itvaar", "इतवार"),
]


def _weekdays_said(text: str) -> list[int]:
    """Weekdays (0 = Monday) named in what the caller said."""
    words = set(_words(text).split())
    return [i for i, forms in enumerate(_WEEKDAY_WORDS) if words & set(forms)]


def _words(text: str) -> str:
    # Devanagari digits become 0-9; letters and vowel signs stay; punctuation, including the danda (।), goes.
    text = text.translate(_DEVANAGARI_DIGITS)
    return " " + re.sub(r"[^\w\u0900-\u0963\u0966-\u097F]+", " ", text.lower()).strip() + " "


def _said(forms: set[str], heard: str) -> bool:
    return any(f" {_words(f).strip()} " in heard for f in forms if f)


def _unheard_parts(dob: date, caller_said: str) -> list[str]:
    """Parts of a date of birth the caller never said, in any form a person might say them.

    On a noisy line the model "heard" 4 March in "fourt March, nineteen ninety-one" and April in
    "fourteenth ninety-one", and used up both tries. Every part has to be in the caller's words.
    """
    heard = _words(caller_said)
    d, m, y = dob.day, dob.month, dob.year % 100
    month = speech._MONTHS_EN[m - 1]
    parts = {
        "day": {str(d), f"{d:02d}", speech.ordinal_en(d), speech.number_en(d), f"{d}{speech.ordinal_en(d)[-2:]}", speech._HI_0_99[d]},
        "month": {month, month[:3], str(m), f"{m:02d}", speech.number_en(m), speech._MONTHS_HI[m - 1], speech._HI_0_99[m]},
        "year": {str(dob.year), str(y), f"{y:02d}", speech.number_en(y), speech._HI_0_99[y]},
    }
    return [name for name, forms in parts.items() if not _said(forms, heard)]


def _parse_date(s: str) -> date:
    return date.fromisoformat(s.strip()[:10])
