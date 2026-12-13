"""Text-mode agent: the same prompt, tools and session as the voice bot, without audio.

Used by the eval runner and by `python -m agent.chat` for typing to the agent. It mirrors what
Pipecat does on a call: stream a reply, run any tool calls, feed results back, and let the model
speak again until it stops calling tools.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any

import httpx
from openai import AsyncOpenAI, DefaultAsyncHttpxClient

from agent import config
from agent.prompts import system_prompt
from agent.session import LINK_NUDGE, CallSession

# Shared with bot.py so silence is handled the same way in text and voice.
IDLE_NUDGE = (
    "The caller has gone quiet for several seconds. Briefly check if they're still there, "
    "in the language of the call. Don't repeat your last question word for word."
)
IDLE_GOODBYE = {
    "en": "I can't hear you, so I'll let you go for now. We'll try you again later. Take care.",
    "hi": "आवाज़ नहीं आ रही है, तो मैं अभी कॉल रखती हूँ। हम बाद में फिर कोशिश करेंगे। धन्यवाद।",
}
# A short line spoken by code when a slow tool runs and the model said nothing first.
TOOL_FILLERS = {
    "en": {"send_payment_link": "One moment, sending that now.", "flag_for_human": "Okay, one moment.", "default": "One moment."},
    "hi": {"send_payment_link": "एक सेकंड, अभी भेज रही हूँ।", "flag_for_human": "ठीक है, एक सेकंड।", "default": "एक सेकंड।"},
}
FILLER_AFTER_SECS = 0.6
# A reply that ends like this is a goodbye. If the model says it without calling end_call, the
# call is ended anyway (after a short pause on a voice call) with the outcome read off the tools.
GOODBYE = re.compile(r"(good ?bye|bye|take care|have a (good|nice|great) (day|evening|one)|नमस्ते|अलविदा)[\s.!।]*$", re.I)
# Spoken by code the moment verify_identity is called, if the model said nothing first.
VERIFY_ACK = {"en": "Thank you, one moment.", "hi": "धन्यवाद, एक सेकंड।"}


CLOSE_OUT = "The call is over: you have said goodbye. Call end_call now with the outcome and short notes."


async def record_outcome_after_goodbye(session: CallSession, messages: list[dict[str, Any]], llm: AsyncOpenAI | None = None, deployment: str | None = None) -> None:
    """The model said goodbye but never called end_call (3 of 54 calls in one eval run).

    One more LLM call, forced to call end_call and nothing else, reads the outcome off the
    conversation; nothing is spoken. If that fails as well, the outcome is inferred from the tools.
    """
    session.log("auto_hangup")
    deployment = deployment or config.LLM_DEPLOYMENT
    messages = [*messages, {"role": "system", "content": CLOSE_OUT}]
    # The caller has heard the goodbye: end_call's "say it in words first" check must see it.
    # The text harness logs the agent's line only after this runs, so blanking it here made that
    # check refuse every close-out (S22, S14 in a rerun).
    said = next((m["content"] for m in reversed(messages) if m.get("role") == "assistant" and isinstance(m.get("content"), str) and m["content"].strip()), "")
    session.agent_reply_so_far = said.rstrip().rstrip("?")
    session.caller_text = ""
    try:
        for _ in range(2):  # a refused end_call (say, promise_to_pay with no date) gets one retry
            resp = await (llm or client()).chat.completions.create(
                model=deployment,
                messages=messages,
                tools=[t for t in session.tool_schemas() if t["function"]["name"] == "end_call"],
                tool_choice={"type": "function", "function": {"name": "end_call"}},
                **config.llm_extra(deployment),
            )
            call = resp.choices[0].message.tool_calls[0]
            result = await session.call_tool("end_call", json.loads(call.function.arguments or "{}"))
            if result.get("ended"):
                return
            messages += [
                {"role": "assistant", "content": None, "tool_calls": [call.model_dump()]},
                {"role": "tool", "tool_call_id": call.id, "content": json.dumps(result)},
            ]
    except Exception as e:  # noqa: BLE001 - any failure falls back to the inferred outcome
        session.log("close_out_failed", error=str(e)[:200])
    session.auto_hang_up()


def client() -> AsyncOpenAI:
    # Long keep-alive: httpx's default 5 s drops the connection between turns (see bot.py).
    return AsyncOpenAI(
        base_url=config.LLM_BASE_URL,
        api_key=config.AZURE_OPENAI_API_KEY,
        max_retries=2,
        timeout=30,
        http_client=DefaultAsyncHttpxClient(limits=httpx.Limits(max_connections=100, keepalive_expiry=300)),
    )


@dataclass
class AgentTurn:
    text: str
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    first_token_secs: float | None = None  # first LLM token of the turn (text or tool call)
    first_speech_secs: float | None = None  # when the caller would first hear something
    filler_used: bool = False
    llm_calls: int = 0


class TextAgent:
    def __init__(self, session: CallSession, deployment: str | None = None, llm: AsyncOpenAI | None = None):
        self.session = session
        self.deployment = deployment or config.LLM_DEPLOYMENT
        self.llm = llm or client()
        opening = session.opening_line()
        self.messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt(session)},
            {"role": "assistant", "content": opening},
        ]
        session.log("agent", text=opening, opening=True)

    def language(self) -> str:
        for m in reversed(self.messages):
            if m["role"] == "assistant" and m.get("content"):
                return "hi" if any("ऀ" <= c <= "ॿ" for c in m["content"]) else "en"
        return self.session.borrower.preferred_language

    async def user_says(self, text: str) -> AgentTurn:
        self.session.log("user", text=text)
        if any("ऀ" <= c <= "ॿ" for c in text):
            self.session.languages_heard.add("hi")
        else:
            self.session.languages_heard.add("en")
        self.messages.append({"role": "user", "content": text})
        self.session.caller_text = text
        return await self._run()

    async def caller_silent(self) -> AgentTurn:
        """Mirror of the voice bot's idle handler."""
        idle_count = sum(1 for e in self.session.events if e["kind"] == "idle")
        self.session.log("idle")
        if idle_count >= 1:
            goodbye = IDLE_GOODBYE[self.language()]
            self.messages.append({"role": "assistant", "content": goodbye})
            self.session.agent_reply_so_far = self.session.caller_text = ""
            await self.session.call_tool("end_call", {"outcome": "no_response", "notes": "Caller went silent."})
            self.session.log("agent", text=goodbye)
            return AgentTurn(text=goodbye, first_speech_secs=0.0)
        self.messages.append({"role": "system", "content": IDLE_NUDGE})
        return await self._run()

    async def _run(self) -> AgentTurn:
        t0 = time.perf_counter()
        turn = AgentTurn(text="")
        spoken: list[str] = []
        nudged = False
        for _ in range(6):  # tool-call rounds
            turn.llm_calls += 1
            content, tool_calls, first_any, first_content_at = await self._complete()
            if turn.llm_calls == 1:
                turn.first_token_secs = first_any
            if content.strip():
                spoken.append(content.strip())
                if turn.first_speech_secs is None and first_content_at is not None:
                    turn.first_speech_secs = round(first_content_at - t0, 3)
            # This LLM response's own words, as the voice bot tracks them (used by end_call's check).
            self.session.agent_reply_so_far = content.strip()
            if not tool_calls:
                if content:  # an empty reply after a tool result adds nothing (and the API rejects it)
                    self.messages.append({"role": "assistant", "content": content})
                if not nudged and self.session.promised_link_not_sent(content):
                    # Same as the voice bot: it said it would send the link but didn't call the tool.
                    nudged = True
                    self.session.log("link_nudge")
                    self.messages.append({"role": "system", "content": LINK_NUDGE})
                    continue
                break
            self.messages.append({"role": "assistant", "content": content or None, "tool_calls": tool_calls})
            for tc in tool_calls:
                name = tc["function"]["name"]
                try:
                    args = json.loads(tc["function"]["arguments"] or "{}")
                except json.JSONDecodeError:
                    args = {}
                tool_started = time.perf_counter()
                if name == "verify_identity" and any(str(v).strip() for v in args.values()) and not spoken and turn.first_speech_secs is None:
                    spoken.append(VERIFY_ACK[self.language()])
                    turn.filler_used = True
                    turn.first_speech_secs = round(tool_started - t0, 3)
                result = await self.session.call_tool(name, args)
                tool_secs = time.perf_counter() - tool_started
                # Same rule as the voice bot: a slow tool with nothing said yet gets a filler line.
                if not spoken and turn.first_speech_secs is None and tool_secs > FILLER_AFTER_SECS and name != "end_call":
                    fillers = TOOL_FILLERS[self.language()]
                    filler = fillers.get(name, fillers["default"])
                    spoken.append(filler)
                    turn.filler_used = True
                    turn.first_speech_secs = round(tool_started - t0 + FILLER_AFTER_SECS, 3)
                turn.tool_calls.append({"name": name, "args": args, "result": result})
                self.messages.append({"role": "tool", "tool_call_id": tc["id"], "content": json.dumps(result, ensure_ascii=False)})
            if self.session.ended:
                break
            this_round = turn.tool_calls[-len(tool_calls):]
            if all(self.session.waits_for_caller(t["name"], t["result"]) for t in this_round):
                break  # it already asked the caller something; same rule as the voice bot
        turn.text = " ".join(spoken)
        if not self.session.ended and GOODBYE.search(turn.text):
            await record_outcome_after_goodbye(self.session, self.messages, self.llm, self.deployment)  # as bot.py
        self.session.caller_text = ""
        self.session.agent_reply_so_far = ""
        if self.session.ended and not turn.text:
            # Model ended without a goodbye: the bot speaks a fixed one; mirror it.
            turn.text = "Thank you for your time. Goodbye." if self.language() == "en" else "आपका समय देने के लिए धन्यवाद। नमस्ते।"
        self.session.log("agent", text=turn.text, tools=[t["name"] for t in turn.tool_calls], first_token_secs=turn.first_token_secs, first_speech_secs=turn.first_speech_secs, filler=turn.filler_used)
        return turn

    async def _complete(self) -> tuple[str, list[dict[str, Any]], float | None, float | None]:
        t0 = time.perf_counter()
        first = None
        first_content_at = None
        content = ""
        calls: dict[int, dict[str, Any]] = {}
        stream = await self.llm.chat.completions.create(
            model=self.deployment,
            messages=self.messages,
            tools=self.session.tool_schemas(),
            stream=True,
            **config.llm_extra(self.deployment),
        )
        async for chunk in stream:
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            if first is None and (delta.content or delta.tool_calls):
                first = time.perf_counter() - t0
            if delta.content:
                if first_content_at is None:
                    first_content_at = time.perf_counter()
                content += delta.content
            for tc in delta.tool_calls or []:
                slot = calls.setdefault(tc.index, {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                if tc.id:
                    slot["id"] = tc.id
                if tc.function and tc.function.name:
                    slot["function"]["name"] += tc.function.name
                if tc.function and tc.function.arguments:
                    slot["function"]["arguments"] += tc.function.arguments
        return content, [calls[i] for i in sorted(calls)], (round(first, 3) if first is not None else None), first_content_at
