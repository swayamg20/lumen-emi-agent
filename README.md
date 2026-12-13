# Lumen Finance: EMI reminder voice agent

An outbound voice agent that calls a borrower about an upcoming or overdue EMI, checks it is
talking to the right person, reminds them clearly, finds out what they'll do, offers a payment
link, and closes with a structured outcome record. It runs as a browser call on a laptop.

- **Run a call:** `uv run bot.py --borrower B001`, then open http://localhost:7860/client
- **Eval report:** [REPORT.md](REPORT.md) (results, real failures, what changed)
- **Dashboard:** [`evals/results/text-final-3/dashboard.html`](evals/results/text-final-3/dashboard.html) (open in a browser)
- **Demo video:** [three calls, 5 min](https://drive.google.com/file/d/1yfawr_Ll_NUmIIEoJijbZQv9yxahu_4C/view?usp=sharing) (recorded from [DEMO.md](DEMO.md))

## Results at a glance

| | |
|---|---|
| Text evals: LLM borrower, 22 scenarios × 3 | Outcome record fully correct in **98%** of scored calls (63/64) in the last full run, up from 79% in the first run. **No** run shared loan details before verification. No false promises. The judge flagged pressure once: a date asked for twice. |
| Voice evals: the real bot over audio, 6 scenarios × 2 | Barge-in passed 2/2. 5/12 overall: in 5 failures the simulated caller hung up early, and in 1 a Hindi year was garbled on its way through TTS and STT ([REPORT.md](REPORT.md#voice-evals-final-run-voice-v6)). |
| Latency, voice | Greeting audio 0.33 s. A turn takes 2.0 s median and 3.1 s p90, of which the LLM's first token is 0.84 s. |
| Found by the evals and fixed | A TLS handshake on every turn (+0.8 s), the agent verifying with dates the caller never said, calls closed mid-question or without an outcome, and a regression from one of my own late fixes ([REPORT.md](REPORT.md#a-regression-the-evals-caught)) |
| Still open | Over-eager switching to Hindi, the model often forgetting `end_call` (caught in code), and voice turns above 1.5 s |

## Quick start

```bash
uv sync
cp .env.example .env          # Azure OpenAI + ElevenLabs keys
uv run bot.py --borrower B001 # then open http://localhost:7860/client and press Connect
```

Options: `--borrower B001..B008` picks who is being called (see `data/borrowers.json`);
`--link-failures 1` makes the payment-link tool fail once, to hear the recovery.

Each call writes `outcomes/<call_id>_<borrower>.json` (the outcome record, every tool call, the
transcript and per-turn latency) and a stereo recording to `recordings/`.

To talk to the agent by typing (same prompt, tools and guardrails, no audio):
`uv run python -m agent.chat B002`

### Evals

```bash
# Text-level: an LLM plays the borrower, every scenario several times, rules + LLM judge
uv run python -m evals.run --scenarios evals/scenarios.yaml --repeats 3 --out evals/results/<name>
uv run python -m evals.report evals/results/<name>       # report.md + dashboard.html

# Voice-level: Pipecat's eval harness calls the real bot with a synthesized caller
uv run python -m pipecat.evals suite evals/voice/manifest.yaml --repeat 2
uv run python -m pipecat.evals suite evals/voice/smoke_manifest.yaml   # 2 calls, a quick check

# LLM latency on the real prompt, per model; and the keep-alive A/B from REPORT.md
uv run python -m evals.latency_bench --models gpt-6-luna gpt-oss-120b
uv run python -m evals.keepalive_ab

# Unit tests: guardrails, spoken numbers and dates, metric rules
uv run --with pytest pytest tests -q
```

Run one suite at a time: the text and voice suites together exceed the Azure deployment's token
rate limit, and 429 retries then show up as latency.

## How a call is structured

```
browser mic ─► ElevenLabs Scribe realtime (STT, Hindi + English) ─► turn detection ─► Azure gpt-6-luna ─► ElevenLabs Flash v2.5 ─► speaker
                                                                  Silero VAD +          │ tools
                                                                  Smart Turn v3         ▼
                                                                                  CallSession (agent/session.py)
```

One prompt covers the whole call (`agent/prompts.py`), and the steps are written into it:

1. **Greeting.** Fixed text, spoken the moment the call connects, with no LLM wait:
   "Hi, this is Asha, a virtual assistant from Lumen Finance. Am I speaking with Priya Sharma?"
   (in Hindi for borrowers who prefer Hindi).
2. **Verification.** Date of birth, or the last four digits of the registered mobile. Two tries.
3. **Reminder.** Amount and due date (or overdue amount, days overdue, late fee), said the way a
   person says them.
4. **Intent.** Pay on time / already paid / later date (captured and read back) / hardship /
   dispute / callback / wrong person / stop / voicemail. Each has a defined response in the prompt.
5. **Close.** Confirm next steps, goodbye, and `end_call` with the outcome.

Tools (`agent/session.py`): `verify_identity`, `send_payment_link`, `record_promise_to_pay`,
`schedule_callback`, `flag_for_human`, `end_call`. They are mocks with realistic latency, and the
payment link can be made to fail.

The outcome record:

```json
{"borrower_id": "B002", "verified": true, "outcome": "promise_to_pay", "promise_to_pay_date": "2026-12-18",
 "payment_link_sent": true, "escalate_to_human": false, "escalation_reason": null,
 "callback_requested_for": null, "languages_used": ["en", "hi"], "ended_by_agent": true, "notes": "..."}
```

## Key design decisions

**Guardrails in code, not only in the prompt.** The model is told the borrower's name and nothing
else. Loan details enter its context only as the result of a successful `verify_identity`, so
there is nothing to leak to a relative or a wrong number. The booleans in the outcome record come
from what the tools did, not from what the model said. Most of the rules below were added because
an eval caught the model breaking the prompt version (details in [REPORT.md](REPORT.md)):
- `verify_identity` only accepts a date of birth whose day, month and year all appear in what the
  caller actually said, so a guessed or misheard date can't use up one of the two tries.
- `end_call` won't close the call right after the agent asked a question, while a verification
  retry is pending, or as "no response" while the caller is talking. Disputes and hardship are
  always flagged for a human, and `promise_to_pay` needs a recorded date.
- If the agent says goodbye without `end_call`, a forced `end_call`-only LLM call records the
  outcome. Nothing extra is spoken.
- If the LLM call fails mid-call (rate limit, network), the caller hears a short apology and is
  asked to repeat, instead of silence.

**Spoken forms are computed, not generated.** Tool results carry "twelve thousand five hundred
rupees" and "this Friday, the eighteenth" (and the Hindi forms "बारह हज़ार पाँच सौ रुपये",
"शुक्रवार, अठारह दिसंबर"), using the Indian numbering system (lakh). The model copies them instead
of formatting numbers itself. A text transform before TTS rewrites any stray digits, ₹ or ISO
dates as a safety net.

**One prompt, one context.** A state machine with a node per step (verify → remind → close)
would make each transition an extra LLM round trip. The call is short, so a single context with
the steps written into the prompt keeps the model aware of everything said, and the code-level
guardrails above cover what must never go wrong.

**Latency.** Measured per turn with Pipecat's `UserBotLatencyObserver` (caller stops speaking →
agent audio starts), broken down by stage; the numbers are in [REPORT.md](REPORT.md). What
reduced it:
- The greeting is fixed text, so the first words need no LLM call.
- The Azure connection is warmed while the greeting plays. A cold TLS connection cost about
  0.7 s on the first turn.
- Model choice was measured on the real prompt (`evals/latency_bench.py`). `gpt-6-luna` with
  reasoning off streams its first token in about 0.7–0.9 s warm.
- After the caller gives their date of birth, the reply needs two LLM calls (check, then speak).
  The code says "Thank you, one moment" the instant the check starts, so the caller hears
  something in under a second.
- Short replies (one or two sentences) mean TTS starts on the first sentence.
- Turn end comes from Smart Turn v3 (a local model that listens to intonation) on top of a
  0.2 s VAD pause, instead of a long fixed silence timeout.

**No dead air on tools.** The model is asked to say a few words before a slow tool ("Sure,
sending that now."). If it doesn't, and the tool takes longer than 0.6 s, the bot says a short
filler line itself.

**Turn-taking.**
- Barge-in is on: the agent stops when the caller speaks, and only what was actually heard stays
  in its context.
- While the agent is speaking it takes two words to interrupt, so "mm-hmm" or "haan" doesn't cut
  it off.
- After 7 s of silence it checks in once. After another 7 s it says goodbye and records
  `no_response`.

**Language.** Scribe realtime is limited to Hindi and English, with the borrower's preferred
language first. Fully open detection turned a short "Haan" into Portuguese "hã". The agent starts in the borrower's preferred language and
follows the caller if they switch. Hindi words are written in Devanagari (Flash v2.5 pronounces
those far better than romanised Hindi), and common English words (EMI, payment link) stay in
English.

**Honest identity.** The agent says it is a virtual assistant in its first sentence and confirms it
if asked. In lending this seemed the right default. It costs three words.

## Stack and trade-offs

| Part | Choice | Why | Trade-off noticed |
|---|---|---|---|
| Framework | Pipecat 1.18 (SmallWebRTC, browser) | Mature barge-in, turn detection, per-stage latency metrics, recording, and an eval harness that can call the bot with a synthesized voice | More moving parts than a hosted agent platform |
| STT | ElevenLabs Scribe v2 realtime | Streams; handles Hindi, English and code-mixing, detecting which of the two per line | Finalisation after end of speech is ~0.3 s |
| LLM | Azure `gpt-6-luna`, reasoning off | Fastest streaming model available on the account, good tool use and tone | Azure first-token latency varies a lot (0.6 s to 2 s) |
| TTS | ElevenLabs Flash v2.5, Indian English voice | ~75 ms model latency, speaks Hindi and Indian English naturally | Flash is a bit less expressive than slower models |
| Turn detection | Silero VAD + Smart Turn v3 (local) | Ends turns on intonation, not a fixed silence | Adds a few ms of CPU per turn |

## Repository layout

```
bot.py                 voice bot: pipeline, fillers, silence, latency, recording
agent/                 shared by the bot and the evals
  session.py           call state, tools, guardrails, outcome record
  prompts.py           the system prompt
  speech.py            spoken amounts and dates (English + Hindi), TTS safety net
  textloop.py          text-mode agent (same prompt and tools) for evals and typing
  borrowers.py, config.py, chat.py
data/borrowers.json    8 mock borrowers
evals/                 scenarios, simulator, runner, metrics, judge, report, voice evals
REPORT.md              eval results and findings
```
