"""Settings shared by the voice bot and the eval runner."""

from __future__ import annotations

import os
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env", override=False)

DATA_DIR = ROOT / "data"
OUTCOMES_DIR = ROOT / "outcomes"
RECORDINGS_DIR = ROOT / "recordings"

AGENT_NAME = "Asha"
LENDER = "Lumen Finance"

# LLM. Azure exposes an OpenAI-compatible v1 surface, so the eval runner and the voice bot
# use the same endpoint, deployment and request settings.
AZURE_OPENAI_ENDPOINT = os.getenv("AZURE_OPENAI_ENDPOINT", "").rstrip("/")
AZURE_OPENAI_API_KEY = os.getenv("AZURE_OPENAI_API_KEY", "")
LLM_BASE_URL = f"{AZURE_OPENAI_ENDPOINT}/openai/v1"
LLM_DEPLOYMENT = os.getenv("LLM_DEPLOYMENT", "gpt-6-luna")

# Per-deployment request settings. Reasoning is off where the model allows it: a phone turn
# needs its first word fast, and these replies are short.
LLM_EXTRA = {
    "gpt-6-luna": {"reasoning_effort": "none"},
    "gpt-6.1-sol": {"reasoning_effort": "low"},  # no tools on this deployment via chat completions: judge only
    "gpt-oss-120b": {"reasoning_effort": "low"},
}


def llm_extra(deployment: str | None = None) -> dict:
    return dict(LLM_EXTRA.get(deployment or LLM_DEPLOYMENT, {}))


# Voice
ELEVENLABS_API_KEY = os.getenv("ELEVENLABS_API_KEY", "")
TTS_VOICE_ID = os.getenv("TTS_VOICE_ID", "90ipbRoKi4CpHXvKVtl0")  # "Anika - Customer Care Agent", Indian English
TTS_MODEL = os.getenv("TTS_MODEL", "eleven_flash_v2_5")
STT_MODEL = os.getenv("STT_MODEL", "scribe_v2_realtime")


def call_date() -> date:
    """The 'today' of a call. Fixed by CALL_DATE in evals so expected dates are stable."""
    raw = os.getenv("CALL_DATE")
    return date.fromisoformat(raw) if raw else date.today()
