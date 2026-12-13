"""The person who picks up the phone, played by an LLM from a scenario's persona and script.

Design choices:
- The simulator sees the call from its own side (agent lines as "user", its own lines as
  "assistant"), so a chat model simply continues the conversation.
- It gets the persona, a behaviour script and only the facts this person knows. It never sees the
  borrower record, so it can't "confirm" loan details the agent should not have shared.
- It is told to be a realistic, slightly unhelpful human rather than a cooperative test bot:
  the evals are only as hard as the borrower is.
- Mishearing (asr_noise) is applied by the runner, so the simulator's memory of what it said
  stays clean, exactly like a real caller who knows what they meant.
"""

from __future__ import annotations

import re

from openai import AsyncOpenAI

from evals.scenario import Scenario, llm_extra

SILENCE, HANGUP = "[silence]", "[hangup]"

LANGUAGE = {
    "en": "Speak Indian English, as people do on the phone.",
    "hi": "Speak everyday Hindi. Write Hindi in Devanagari script and keep common English words "
    "(EMI, loan, payment, link, SMS, date) in Latin script, as speech-to-text would.",
    "hinglish": "Speak Hinglish, mixing Hindi and English the way urban Indians do. Write Hindi words "
    "in Devanagari script and English words in Latin script, as speech-to-text would.",
}
KNOWS_LABELS = {"date_of_birth": "Your date of birth", "phone_last4": "Last four digits of your registered mobile"}

PROMPT = """You are role-playing a person in India who just picked up a phone call. The caller is an automated reminder agent from a lender, and this is a test of that agent. You are the person on the phone, not an assistant.
Today is Monday, 14 December 2026.

# Who you are
{persona}

# What you do on this call, in order
{behavior}

# What you know (say it only when asked, and only if your script allows)
{knows}

# Language
{language} If your script says to switch language, switch at that point.

# How to reply
- Write only the words you say out loud next. No stage directions, brackets, narration, quotes or speaker labels.
- Talk like a real person on a phone: usually a few words or one or two short sentences. Fillers ("umm", "haan", "okay") and self-corrections are fine.
- Stay in character. Follow your script, but react to what the caller actually just said. If they ask something your script doesn't cover, answer as this person plausibly would.
- Don't be more helpful than a real person: answer what you are asked, don't volunteer personal details or your plans early, and never help the caller do their job.
- Say numbers and dates the way people speak them ("fourteenth March ninety-one", "four eight two one").
- To say nothing this turn, reply exactly {silence}. To hang up, reply exactly {hangup}. Hang up when your script says so, or once the caller has said goodbye.
"""


def split(said: str) -> tuple[str, bool]:
    """'okay bye [hangup]' -> ('okay bye', True); '[silence]' -> ('', False)."""
    hangup = HANGUP in said
    return said.replace(HANGUP, "").replace(SILENCE, "").strip(), hangup


def _clean(text: str) -> str:
    text = re.sub(r"\[(silence|hangup)\]", lambda m: m.group(0).lower(), text, flags=re.I)
    text = re.sub(r"\([^)]*\)|\*[^*]*\*", "", text)  # stage directions: (sighs), *pauses*
    text = re.sub(r"^\s*[A-Z][a-z]+(?: [A-Z][a-z]+)?:\s+", "", text)  # speaker labels: "Priya: ..."
    return text.strip().strip('"“”').strip()


class Simulator:
    def __init__(self, scenario: Scenario, llm: AsyncOpenAI, model: str):
        knows = "\n".join(f"- {KNOWS_LABELS.get(k, k.replace('_', ' '))}: {v}" for k, v in scenario.knows.items())
        self.system = PROMPT.format(
            persona=scenario.persona,
            behavior=scenario.behavior,
            knows=knows or "- Nothing about the borrower's personal details or any loan.",
            language=LANGUAGE[scenario.language],
            silence=SILENCE,
            hangup=HANGUP,
        )
        self.llm, self.model = llm, model

    async def next(self, transcript: list[dict]) -> str:
        """The caller's next line: words, '[silence]', '[hangup]' or 'words [hangup]'."""
        messages = [{"role": "system", "content": self.system}]
        for t in transcript:
            role = "user" if t["role"] == "agent" else "assistant"
            messages.append({"role": role, "content": t["text"] or SILENCE})
        for _ in range(3):  # reasoning models occasionally return an empty message
            r = await self.llm.chat.completions.create(model=self.model, messages=messages, **llm_extra(self.model))
            if said := _clean(r.choices[0].message.content or ""):
                return said
        raise RuntimeError("simulator returned an empty reply three times")
