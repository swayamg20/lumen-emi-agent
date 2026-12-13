"""Voice-level latency from a voice eval run: caller stops speaking -> agent audio starts.

bot.py logs one LATENCY line per turn from Pipecat's UserBotLatencyObserver, with the time split
into stages (VAD endpointing, STT finalisation, turn detection, LLM, sentence aggregation, TTS).
This reads those lines from every bot log in a run and reports median and p90, overall and per
stage. The greeting (measured from connect, no LLM) is reported separately.

    uv run python -m evals.voice.latency_report evals/results/voice/v3
"""

from __future__ import annotations

import json
import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path

LINE = re.compile(r"LATENCY ([\d.]+)s :: (.*)$")
PART = re.compile(r"([\d.]+)s\s+(.+?)\s+\[")


def pct(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p * (len(xs) - 1))))]


def stats(xs: list[float]) -> dict:
    return {"n": len(xs), "median": round(statistics.median(xs), 3), "p90": round(pct(xs, 0.9), 3), "max": round(max(xs), 3)} if xs else {"n": 0}


def main(run_dir: str) -> dict:
    turns, greetings = [], []
    stages: dict[str, list[float]] = defaultdict(list)
    for log in sorted(Path(run_dir, "logs").glob("*.log")):
        if log.name.endswith((".eval.log", ".harness.log", ".debug.log")):
            continue
        for line in log.read_text(errors="ignore").splitlines():
            m = LINE.search(line)
            if not m:
                continue
            total, rest = float(m.group(1)), m.group(2)
            if "from client connected" in rest:
                if "LLM inference" not in rest:
                    greetings.append(total)
                    continue
                # The observer anchors the first reply after connect to the connect time, so its
                # total includes the greeting and the caller's answer. Keep its stages, not its total.
            else:
                turns.append(total)
            anchored_at_connect = "from client connected" in rest
            for secs, name in PART.findall(rest):
                name = name.strip()
                # In a connect-anchored row, "pipeline" and "first request" include the time spent
                # waiting for the caller to answer the greeting.
                if name != "TOTAL" and not (anchored_at_connect and name in ("pipeline", "first request")):
                    stages[name].append(float(secs))
    report = {
        "turns": stats(turns),
        "greeting_first_audio": stats(greetings),
        "stages": {k: stats(v) for k, v in sorted(stages.items(), key=lambda kv: -statistics.median(kv[1]))},
        "share_over_1_5s": round(sum(t > 1.5 for t in turns) / len(turns), 3) if turns else None,
    }
    out = Path(run_dir, "latency.json")
    out.write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    return report


if __name__ == "__main__":
    main(sys.argv[1])
