"""Services for the voice-level evals, plugged into Pipecat's eval harness by dotted path.

The harness plays the borrower: an LLM persona writes each line, a TTS voice speaks it into the
bot's real audio pipeline (STT, turn detection, LLM, TTS), and the bot's speech is transcribed
back for the judge. Its defaults are local English-only models; these swap in Azure for the
persona and judge, and ElevenLabs for the borrower's voice and for transcribing the bot, so a
caller can speak Hindi.
"""

from __future__ import annotations

import aiohttp

from pipecat.services.azure.llm import AzureLLMService
from pipecat.services.elevenlabs.stt import ElevenLabsSTTService
from pipecat.services.elevenlabs.tts import ElevenLabsHttpTTSService

from agent import config


def azure_llm(cfg: dict) -> AzureLLMService:
    model = cfg.get("model", "gpt-6.1-sol")
    return AzureLLMService(
        api_key=config.AZURE_OPENAI_API_KEY,
        endpoint=config.LLM_BASE_URL,
        settings=AzureLLMService.Settings(model=model, extra=cfg.get("extra") or config.llm_extra(model)),
    )


def borrower_voice(cfg: dict) -> ElevenLabsHttpTTSService:
    # A different voice from the agent's, so recordings are easy to follow.
    return ElevenLabsHttpTTSService(
        api_key=config.ELEVENLABS_API_KEY,
        aiohttp_session=aiohttp.ClientSession(),
        settings=ElevenLabsHttpTTSService.Settings(
            voice=cfg.get("voice", "0oZaNvOUQnpeHSZr7Nzi"),  # "Abhishek - Conversational Hinglish"
            model="eleven_flash_v2_5",
        ),
    )


def bot_transcriber(cfg: dict) -> ElevenLabsSTTService:
    return ElevenLabsSTTService(api_key=config.ELEVENLABS_API_KEY, aiohttp_session=aiohttp.ClientSession())
