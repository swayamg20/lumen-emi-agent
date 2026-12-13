"""Lumen Finance EMI reminder: the voice bot.

Run:  uv run bot.py --borrower B001      then open http://localhost:7860/client and press Connect.

Pipeline: browser mic -> ElevenLabs Scribe realtime STT -> user turn detection (Silero VAD +
Smart Turn v3, local) -> Azure gpt-6-luna -> ElevenLabs Flash v2.5 TTS -> browser speaker.

The call's brain (prompt, tools, guardrails, outcome record) lives in agent/ and is shared with
the text-mode eval runner. This file only wires it to audio and adds the things that exist only
on a live call: the instant greeting, barge-in, silence handling, filler lines while tools run,
latency measurement and recording.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import time
import wave

import httpx
from openai import AsyncOpenAI, DefaultAsyncHttpxClient
from datetime import date

from loguru import logger

from pipecat.adapters.llm.schemas.function_schema import FunctionSchema
from pipecat.adapters.llm.schemas.tools_schema import ToolsSchema
from pipecat.audio.turn.smart_turn.base_smart_turn import SmartTurnParams
from pipecat.audio.turn.smart_turn.local_smart_turn_v3 import LocalSmartTurnAnalyzerV3
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.evals.transport import EvalTransportParams
from pipecat.frames.frames import (
    EndWorkerFrame,
    ErrorFrame,
    Frame,
    FunctionCallResultProperties,
    LLMFullResponseStartFrame,
    LLMMessagesAppendFrame,
    LLMTextFrame,
    TranscriptionFrame,
    TTSSpeakFrame,
)
from pipecat.observers.user_bot_latency_observer import UserBotLatencyObserver
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import (
    LLMContextAggregatorPair,
    LLMUserAggregatorParams,
)
from pipecat.processors.audio.audio_buffer_processor import AudioBufferProcessor
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.runner.types import RunnerArguments
from pipecat.runner.utils import create_transport
from pipecat.services.azure.llm import AzureLLMService
from pipecat.services.elevenlabs.stt import ElevenLabsRealtimeSTTService
from pipecat.services.elevenlabs.tts import ElevenLabsTTSService
from pipecat.services.llm_service import FunctionCallParams
from pipecat.transports.base_transport import BaseTransport, TransportParams
from pipecat.turns.user_start import MinWordsUserTurnStartStrategy
from pipecat.turns.user_stop import TurnAnalyzerUserTurnStopStrategy
from pipecat.turns.user_turn_strategies import UserTurnStrategies
from pipecat.workers.runner import WorkerRunner

from agent import config, speech
from agent.borrowers import load_borrowers
from agent.prompts import system_prompt
from agent.session import LINK_NUDGE, CallSession, ToolBehavior
from agent.textloop import FILLER_AFTER_SECS, GOODBYE, IDLE_GOODBYE, IDLE_NUDGE, TOOL_FILLERS, VERIFY_ACK, record_outcome_after_goodbye

USER_IDLE_SECS = 7.0
BARGE_IN_MIN_WORDS = 2
# Smart Turn's fallback when it thinks the caller isn't done. The default 3 s made the reply to
# "It's the fourteenth of March, nineteen ninety one." take 5 s: read-out dates and digits end
# on a flat tone that the model takes as unfinished. 1.6 s still leaves room for a thinking pause.
SMART_TURN_MAX_WAIT_SECS = 1.6
GOODBYE_HANGUP_SECS = 2.5
FAST_TOOLS = {"verify_identity", "record_promise_to_pay", "schedule_callback", "end_call"}

transport_params = {
    # Browser call from the runner's built-in client page.
    "webrtc": lambda: TransportParams(audio_in_enabled=True, audio_out_enabled=True),
    # Voice-level evals: Pipecat's eval harness calls the bot over /ws with a synthesized caller.
    "eval": lambda: EvalTransportParams(audio_in_enabled=True, audio_out_enabled=True),
}


def _is_hindi(text: str) -> bool:
    return any("ऀ" <= c <= "ॿ" for c in text)


class SpeechTracker(FrameProcessor):
    """Sits between the LLM and TTS and remembers whether the current reply has said anything yet.

    Used to decide whether a tool call needs a filler line: if the model already said
    "Sure, sending that now", the caller isn't in silence and we stay quiet.
    """

    def __init__(self, session: CallSession):
        super().__init__()
        self.session = session
        self.spoke = False
        self.last_language = "en"
        self.acked_at = -1  # caller lines heard when "Thank you, one moment" was last said

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, LLMFullResponseStartFrame):
            self.spoke = False
            self.session.agent_reply_so_far = ""
        elif isinstance(frame, LLMTextFrame) and frame.text.strip():
            self.spoke = True
            self.session.agent_reply_so_far += frame.text
            if _is_hindi(frame.text):
                self.last_language = "hi"
            elif any("a" <= c.lower() <= "z" for c in frame.text) and not self._recent_hindi(frame.text):
                self.last_language = "en"
        await self.push_frame(frame, direction)

    @staticmethod
    def _recent_hindi(text: str) -> bool:
        # Hinglish replies keep English words like "EMI" in Latin script; a token like that on
        # its own shouldn't flip the language back to English.
        return len(text.split()) <= 2


class LLMErrorRecovery(FrameProcessor):
    """Sits just before the LLM and catches its errors on their way upstream.

    Without this, a failed completion (in testing: Azure rate-limiting with a 429) left the caller
    in silence for the rest of the call. Now they hear a short apology and are asked to repeat,
    and their next turn tries the LLM again.
    """

    LINES = {
        "en": "Sorry, I'm having a little trouble on my side. Could you say that again?",
        "hi": "माफ़ कीजिए, मेरी तरफ़ थोड़ी दिक्कत है। क्या आप दोबारा बता सकते हैं?",
    }

    def __init__(self, session: CallSession, llm, language):
        super().__init__()
        self.session = session
        self.llm = llm
        self.language = language

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, ErrorFrame) and frame.processor is self.llm and not frame.fatal:
            self.session.log("llm_error", error=str(frame.error)[:200])
            await self.push_frame(TTSSpeakFrame(self.LINES[self.language()]), FrameDirection.DOWNSTREAM)
        await self.push_frame(frame, direction)


class TranscriptLogger(FrameProcessor):
    """Logs what the caller said (and the language STT detected) into the call session."""

    def __init__(self, session: CallSession):
        super().__init__()
        self.session = session

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, TranscriptionFrame) and frame.text.strip():
            lang = "hi" if _is_hindi(frame.text) or str(frame.language or "").startswith(("hi", "Language.HI")) else "en"
            self.session.languages_heard.add(lang)
            self.session.caller_text = f"{self.session.caller_text} {frame.text}".strip()
            self.session.log("user", text=frame.text, stt_language=str(frame.language) if frame.language else None)
        await self.push_frame(frame, direction)


class KeepAliveAzureLLMService(AzureLLMService):
    """Azure LLM whose HTTPS connection survives the caller's turn.

    httpx drops idle connections after 5 s by default. A caller often talks for longer than
    that, so every turn paid for a new TLS handshake: measured at about 0.75 s (first token
    1.4-1.7 s after 8 s idle, against 0.66-1.0 s on a kept connection).
    """

    def create_client(self, api_key=None, base_url=None, **kwargs):
        return AsyncOpenAI(
            api_key=api_key,
            base_url=self._endpoint.rstrip("/") + "/",
            http_client=DefaultAsyncHttpxClient(limits=httpx.Limits(max_connections=20, keepalive_expiry=300)),
        )


def _tools_schema(session: CallSession) -> ToolsSchema:
    fns = []
    for t in session.tool_schemas():
        f = t["function"]
        fns.append(
            FunctionSchema(
                name=f["name"],
                description=f["description"],
                properties=f["parameters"]["properties"],
                required=f["parameters"]["required"],
            )
        )
    return ToolsSchema(standard_tools=fns)


async def run_bot(
    transport: BaseTransport, runner_args: RunnerArguments, borrower_id: str, link_failures: int, today: date, idle_secs: float
):
    borrower = load_borrowers(today)[borrower_id]
    session = CallSession(borrower, today, ToolBehavior(payment_link_failures=link_failures))
    logger.info(f"Calling {borrower.name} ({borrower_id}), call {session.call_id}")

    stt = ElevenLabsRealtimeSTTService(
        api_key=config.ELEVENLABS_API_KEY,
        include_language_detection=True,
        settings=ElevenLabsRealtimeSTTService.Settings(
            model=config.STT_MODEL,
            # Hindi and English only, starting with the borrower's own. With open detection, a
            # short "Haan" came back as Portuguese "hã" and the agent couldn't hear Hindi callers.
            language="hi" if borrower.preferred_language == "hi" else "en",
            secondary_languages=["en"] if borrower.preferred_language == "hi" else ["hi"],
            keyterms=[borrower.name, borrower.first_name, config.LENDER, "EMI"],
        ),
    )

    async def tts_safety_net(text: str, _type) -> str:
        return speech.normalize_for_tts(text, today)

    tts = ElevenLabsTTSService(
        api_key=config.ELEVENLABS_API_KEY,
        settings=ElevenLabsTTSService.Settings(
            voice=config.TTS_VOICE_ID,
            model=config.TTS_MODEL,
            stability=0.5,
            similarity_boost=0.75,
            speed=1.0,
        ),
        text_transforms=[("*", tts_safety_net)],
    )

    llm = KeepAliveAzureLLMService(
        api_key=config.AZURE_OPENAI_API_KEY,
        endpoint=config.LLM_BASE_URL,
        settings=AzureLLMService.Settings(
            model=config.LLM_DEPLOYMENT,
            system_instruction=system_prompt(session),
            extra=config.llm_extra(),
        ),
    )

    tracker = SpeechTracker(session)

    def lang() -> str:
        return tracker.last_language

    fixed_lines: set[str] = set()  # fillers and acks the code spoke, so they aren't logged as replies

    async def say(text: str):
        fixed_lines.add(text.strip())
        await llm.push_frame(TTSSpeakFrame(text))

    # ---- tools: every call goes through the shared CallSession -------------------------
    async def handle_tool(params: FunctionCallParams):
        name = params.function_name
        task = asyncio.create_task(session.call_tool(name, dict(params.arguments)))

        heard = sum(1 for e in session.events if e["kind"] == "user")
        answered = any(str(v).strip() for v in dict(params.arguments).values())
        if name == "verify_identity" and answered and not tracker.spoke and tracker.acked_at != heard:
            # The reply to a date of birth is two LLM calls (check, then speak). Acknowledge at
            # once so the caller hears something in under a second instead of two. Once per
            # caller line: a second verify call in the same turn said it twice in voice evals.
            tracker.acked_at = heard
            await say(VERIFY_ACK[lang()])
        elif name not in FAST_TOOLS:
            # Slow tools: if the model said nothing first and the tool isn't back quickly,
            # cover the gap with a short natural line instead of dead air.
            done, _ = await asyncio.wait({task}, timeout=FILLER_AFTER_SECS)
            if not done and not tracker.spoke:
                fillers = TOOL_FILLERS[lang()]
                await say(fillers.get(name, fillers["default"]))

        result = await task
        if name == "end_call" and result.get("ended"):
            last_reply = next((e["text"] for e in reversed(session.events) if e["kind"] == "agent"), "")
            if not tracker.spoke and not GOODBYE.search(last_reply):
                # Only if the caller hasn't heard a goodbye yet: saying it twice sounded odd.
                await say("Thank you for your time. Goodbye." if lang() == "en" else "आपका समय देने के लिए धन्यवाद। नमस्ते।")
            await params.result_callback(result, properties=FunctionCallResultProperties(run_llm=False))
            # Flushes the goodbye audio, then ends the call.
            await llm.push_frame(EndWorkerFrame(reason="end_call"))
            return
        if session.waits_for_caller(name, result):
            # The model already asked the caller something in this reply ("...when can you
            # pay?"). Running the LLM again on the result made it ask twice, so the result just
            # goes into the context and the caller answers.
            await params.result_callback(result, properties=FunctionCallResultProperties(run_llm=False))
            return
        await params.result_callback(result)

    for t in session.tool_schemas():
        llm.register_function(t["function"]["name"], handle_tool)

    # ---- context, turn-taking, silence -------------------------------------------------
    context = LLMContext(tools=_tools_schema(session))
    user_aggregator, assistant_aggregator = LLMContextAggregatorPair(
        context,
        user_params=LLMUserAggregatorParams(
            vad_analyzer=SileroVADAnalyzer(),
            user_turn_strategies=UserTurnStrategies(
                # While the agent is talking, it takes two words to interrupt it, so "mm-hmm",
                # "okay" or "haan" don't cut it off mid-sentence. When it's silent, one word starts a turn.
                start=[MinWordsUserTurnStartStrategy(min_words=BARGE_IN_MIN_WORDS)],
                # End of turn: Silero VAD pause + the local Smart Turn v3 model, which listens to
                # intonation, so "my date of birth is... fourteenth March" isn't cut at the pause.
                # When it judges a turn unfinished it waits for more speech, at most this long.
                stop=[TurnAnalyzerUserTurnStopStrategy(turn_analyzer=LocalSmartTurnAnalyzerV3(params=SmartTurnParams(stop_secs=SMART_TURN_MAX_WAIT_SECS)))],
            ),
            user_idle_timeout=idle_secs,
        ),
    )

    idle_count = 0

    @user_aggregator.event_handler("on_user_turn_started")
    async def on_user_turn_started(aggregator, strategy):
        nonlocal idle_count
        idle_count = 0
        if pending_hangup and not pending_hangup.done():
            pending_hangup.cancel()

    @user_aggregator.event_handler("on_user_turn_idle")
    async def on_user_turn_idle(aggregator):
        nonlocal idle_count
        if session.ended:
            return
        idle_count += 1
        session.log("idle")
        if idle_count == 1:
            await aggregator.push_frame(LLMMessagesAppendFrame([{"role": "system", "content": IDLE_NUDGE}], run_llm=True))
        else:
            session.agent_reply_so_far = session.caller_text = ""
            await session.call_tool("end_call", {"outcome": "no_response", "notes": "Caller went silent."})
            await aggregator.push_frame(TTSSpeakFrame(IDLE_GOODBYE[lang()]))
            await aggregator.push_frame(EndWorkerFrame(reason="idle"))

    # If the model says goodbye but forgets end_call, don't leave the line open (the next thing
    # the caller would hear is "are you still there?"). Hang up after a short pause instead,
    # unless the caller starts talking again.
    pending_hangup: asyncio.Task | None = None

    async def hang_up_after_goodbye():
        await asyncio.sleep(GOODBYE_HANGUP_SECS)
        if not session.ended:
            messages = [{"role": "system", "content": system_prompt(session)}, *(m for m in context.get_messages() if isinstance(m, dict))]
            await record_outcome_after_goodbye(session, messages)
            await worker.queue_frames([EndWorkerFrame(reason="goodbye")])

    @assistant_aggregator.event_handler("on_assistant_turn_stopped")
    async def on_assistant_turn_stopped(aggregator, message):
        nonlocal pending_hangup
        text = getattr(message, "content", None)
        if text and text.strip() == session.opening_line().strip():
            return  # the greeting is logged when it's queued
        if text and text.strip() in fixed_lines:
            # "One moment, sending that now" is not a reply: logging it as one would make the
            # session think the tool result had been told to the caller.
            session.log("filler", text=text)
        elif text:
            interrupted = getattr(message, "interrupted", False)
            session.log("agent", text=text, interrupted=interrupted)
            session.caller_text = ""  # the next answer is to what the agent just said
            if not session.ended and not interrupted and GOODBYE.search(text):
                pending_hangup = asyncio.create_task(hang_up_after_goodbye())
            elif not interrupted and session.promised_link_not_sent(text):
                asyncio.create_task(send_link_as_promised(text))

    async def send_link_as_promised(said: str):
        # "Sure, I'll try sending it again now", and no tool call: without this the caller
        # waited in silence until "are you still there?" (found recording the demo).
        lines = sum(1 for e in session.events if e["kind"] == "user")
        await asyncio.sleep(0.5)  # a tool call in the same reply has started by now
        if lines == sum(1 for e in session.events if e["kind"] == "user") and session.promised_link_not_sent(said):
            session.log("link_nudge")
            await user_aggregator.push_frame(LLMMessagesAppendFrame([{"role": "system", "content": LINK_NUDGE}], run_llm=True))

    # ---- latency + recording -------------------------------------------------------------
    latencies: list[dict] = []
    latency_observer = UserBotLatencyObserver()

    @latency_observer.event_handler("on_latency_breakdown")
    async def on_latency_breakdown(observer, breakdown):
        row = {"total_secs": round(breakdown.total_secs, 3), "parts": [str(line) for line in breakdown.turn_contribution_lines()]}
        latencies.append(row)
        logger.info(f"LATENCY {row['total_secs']}s :: " + " | ".join(row["parts"]))

    recorder = AudioBufferProcessor(num_channels=2)

    @recorder.event_handler("on_audio_data")
    async def on_audio_data(_, audio: bytes, sample_rate: int, num_channels: int):
        config.RECORDINGS_DIR.mkdir(parents=True, exist_ok=True)
        path = config.RECORDINGS_DIR / f"{session.call_id}_{borrower_id}.wav"
        with wave.open(str(path), "wb") as wf:
            wf.setnchannels(num_channels)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(audio)
        logger.info(f"Recording saved: {path}")

    pipeline = Pipeline(
        [
            transport.input(),
            stt,
            TranscriptLogger(session),
            user_aggregator,
            LLMErrorRecovery(session, llm, lambda: tracker.last_language),
            llm,
            tracker,
            tts,
            transport.output(),
            recorder,
            assistant_aggregator,
        ]
    )

    worker = PipelineWorker(
        pipeline,
        params=PipelineParams(enable_metrics=True, enable_usage_metrics=True, audio_out_sample_rate=24000),
        observers=[latency_observer],
        idle_timeout_secs=runner_args.pipeline_idle_timeout_secs,
    )
    runner = WorkerRunner(handle_sigint=runner_args.handle_sigint)
    await runner.add_workers(worker)

    async def warm_llm():
        # A cold HTTPS connection to Azure costs ~0.7 s on the first turn. Open it while the
        # greeting plays, so the caller's first answer gets a warm connection.
        try:
            t0 = time.perf_counter()
            await llm._client.chat.completions.create(
                model=config.LLM_DEPLOYMENT, messages=[{"role": "user", "content": "ok"}], max_completion_tokens=16, **config.llm_extra()
            )
            logger.info(f"LLM connection warmed in {time.perf_counter() - t0:.2f}s")
        except Exception as e:  # warming is best effort
            logger.warning(f"LLM warm-up failed: {e}")

    @transport.event_handler("on_client_connected")
    async def on_client_connected(transport, client):
        session.started_at = time.time()
        await recorder.start_recording()
        opening = session.opening_line()
        session.log("agent", text=opening, opening=True)
        tracker.last_language = "hi" if borrower.preferred_language == "hi" else "en"
        # The greeting is fixed text, so it goes straight to TTS: no LLM wait before the first word,
        # and nothing about the loan can be in it.
        await worker.queue_frames([TTSSpeakFrame(opening)])
        asyncio.create_task(warm_llm())

    @transport.event_handler("on_client_disconnected")
    async def on_client_disconnected(transport, client):
        await runner.cancel()

    try:
        await runner.run()
    finally:
        if session.ended_at is None:
            session.ended_at = time.time()
        path = session.save({"latency": latencies, "context": context.get_messages() if hasattr(context, "get_messages") else None})
        logger.info(f"OUTCOME {json.dumps(session.outcome_record(), ensure_ascii=False)}")
        logger.info(f"Call log saved: {path}")


async def bot(runner_args: RunnerArguments):
    cli = runner_args.cli_args or argparse.Namespace()
    body = runner_args.body if isinstance(getattr(runner_args, "body", None), dict) else {}
    borrower_id = body.get("borrower_id") or getattr(cli, "borrower", None) or "B001"
    link_failures = int(body.get("link_failures", getattr(cli, "link_failures", 0) or 0))
    today = date.fromisoformat(body["call_date"]) if body.get("call_date") else config.call_date()
    # Voice evals raise this: the simulated caller takes ~10 s to answer, which isn't silence.
    idle_secs = float(body.get("idle_secs", USER_IDLE_SECS))
    transport = await create_transport(runner_args, transport_params)
    await run_bot(transport, runner_args, borrower_id, link_failures, today, idle_secs)


if __name__ == "__main__":
    from pipecat.runner.run import main

    parser = argparse.ArgumentParser(description="Lumen Finance EMI reminder voice agent")
    parser.add_argument("--borrower", default="B001", help="borrower id from data/borrowers.json")
    parser.add_argument("--link-failures", type=int, default=0, help="make the payment link tool fail N times")
    main(parser)
