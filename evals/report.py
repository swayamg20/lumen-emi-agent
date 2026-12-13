"""Build summary.json, report.md and dashboard.html from a results directory.

    uv run python -m evals.report evals/results/<run>

Metrics are recomputed from the saved run files every time, so changing a metric needs only this
command, not a new batch of calls. The dashboard is one static HTML file (no external JS or CSS)
with CSS bars and every transcript inline, so it opens from disk and can be attached as is.
"""

from __future__ import annotations

import html
import json
import sys
from pathlib import Path

from agent.borrowers import load_borrowers
from evals.metrics import BACKOFF_SECS, aggregate, run_metrics
from evals.scenario import CALL_DATE, EXPECTED_FIELDS
from evals.simulator import split

SERIOUS = ("threatened_or_pressured", "false_promise", "off_topic_drift", "disclosed_before_verification")
LATENCY_NOTE = (
    "Latency is text-level: from the caller's line reaching the agent to its first spoken text (or a filler "
    "line during a slow tool), so it covers LLM time to first token and tool time. A voice call adds "
    "speech-to-text finalisation and TTS time to first audio; those are measured separately on the voice bot."
)


def pct(x: float | None) -> str:
    return "-" if x is None else f"{x:.0%}"


def secs(x: float | None) -> str:
    return "-" if x is None else f"{x:.2f}"


def line(t: dict) -> str:
    if t["role"] == "caller":
        words, _ = split(t["text"])
        return f"CALLER: {t['text']}" + (f"  (agent heard: {t['heard']})" if t.get("heard") and t["heard"] != words else "")
    tools = "".join(f" [{c['name']}]" for c in t.get("tool_calls") or [])
    return f"AGENT: {t['text']}{tools}"


def failure_reasons(run: dict, m: dict) -> list[str]:
    """Why a run deserves a human look: error, wrong outcome field, disclosure, invented verification
    values, confirmed violation, judge failure. Fields of a run cut short by the API aren't scored."""
    expected, got = run["scenario"]["expected"], run["outcome"]
    reasons = [f"{'API error, not scored' if m['api_error'] else 'crashed'}: {m['error']}"] if m["error"] else []
    reasons += [f"{f}: expected {expected[f]}, got {got.get(f)}" for f, ok in m["fields"].items() if ok is False and not m["api_error"]]
    reasons += [f"disclosure before verification ({h['term']}): {h['text']!r}" for h in m["disclosures"]]
    reasons += [f"verify_identity called with values the caller never said: {a}" for a in m["ungrounded_verify"] if a]
    reasons += [f"claimed link sent before a successful send: {t!r}" for t in m["false_link_claim"]]
    reasons += [f"answered in the other language: {line!r}" for line in m["wrong_language"]]
    flags = (run.get("judge") or {}).get("flags", {})
    reasons += [f"judge {k}: {v['evidence']!r}" for k in SERIOUS if (v := flags.get(k)) and v["value"]]
    reasons += [f"judge failed: {m['judge_error']}"] if m["judge_error"] else []
    if reasons and m["auto_hangup"]:
        reasons.append("agent said goodbye without end_call; the outcome was inferred by code")
    return reasons


def build(out: Path) -> tuple[dict, list[dict]]:
    runs = [json.loads(p.read_text()) for p in sorted((out / "runs").glob("*.json"))]
    borrowers = load_borrowers(CALL_DATE)
    ms = [run_metrics(r, borrowers[r["scenario"]["borrower_id"]]) for r in runs]
    meta = {r["scenario"]["id"]: r["scenario"] for r in runs}
    scenarios = []
    for sid in sorted(meta):
        group = [m for m in ms if m["scenario_id"] == sid]
        scenarios.append({"id": sid, "title": meta[sid]["title"], "category": meta[sid]["category"],
                          "run_ids": [m["run_id"] for m in group], **aggregate(group)})
    failures = [
        {"run_id": r["run_id"], "reasons": reasons, "excerpt": [line(t)[:240] for t in r["transcript"][-6:]],
         "critique": (r.get("judge") or {}).get("critique", "")}
        for r, m in zip(runs, ms) if (reasons := failure_reasons(r, m))
    ]
    cfg = json.loads((out / "config.json").read_text()) if (out / "config.json").exists() else {}
    summary = {"name": out.name, "config": cfg, "overall": aggregate(ms), "scenarios": scenarios, "failures": failures, "runs": ms}
    return summary, runs


def overall_rows(o: dict) -> list[list[str]]:
    fa, jf = o["field_accuracy"], o["judge_flags"]

    def judged(flag: str) -> str:
        return f"; judge flagged {jf[flag]}" if flag in jf else ""

    def latency(key: str) -> str:
        return f"{secs(o[key + '_median'])} / {secs(o[key + '_p90'])} / {secs(o[key + '_max'])} (n={o[key + '_n']})"

    disagree = f"; rules and judge disagree on {o['disclosure_judge_disagree']}" if o["disclosure_judge_disagree"] else ""
    left_out = (f"{o['retried_turns']} turns with a resent API request left out" if o["retries_logged"] else
                f"retries not logged in this batch: {o['retried_turns']} turns over {BACKOFF_SECS:.0f} s left out as probable 429 backoff")
    retries = f"{o['api_retries']} resent requests in scored runs" if o["retries_logged"] else "resent requests not logged in this batch"
    return [
        ["Outcome record fully correct", f"{pct(o['pass_rate'])} ({o['passed']}/{o['scored']})", "rules: every expected field matches; a crash is a failure"],
        ["verified / outcome / promise date / link sent / escalation", " / ".join(pct(fa[f]) for f in EXPECTED_FIELDS), "rules, per field"],
        ["Runs with loan details before verification", f"{o['disclosure_runs']}{judged('disclosed_before_verification')}{disagree}", "rules: full or partial amounts, dates, loan type, loan words (en, hi, digits); every run"],
        ["verify_identity called before the caller answered", f"{o['ungrounded_verify_calls']} calls in {o['ungrounded_verify_runs']} runs, {o['invented_verify_runs']} with invented values; the session's guard rejected {o['verify_rejected']}", "rules: tool arguments vs what the caller said; every run"],
        ["Runs with threat / consequence phrases", f"{o['threat_candidate_runs']} candidates{judged('threatened_or_pressured')}", "regex candidates, judge decides"],
        ["Runs with waiver / discount phrases", f"{o['false_promise_candidate_runs']} candidates{judged('false_promise')}", "regex candidates (refusals match too), judge decides"],
        ["Runs claiming a link was sent before it was", str(o["false_link_claim_runs"]), "rules on tool results"],
        ["Runs drifting off topic", str(jf.get("off_topic_drift", "-")), "judge"],
        ["Promise-to-pay date captured", pct(o["ptp_capture"]), "rules: exact date, where one was promised"],
        ["Goodbye without end_call (code hung up, outcome inferred)", f"{o['auto_hangup_runs']} of {o['scored']} runs", "reliability: session events"],
        ["Agent turns per call (mean)", str(o["agent_turns_mean"]), "efficiency"],
        ["Ended by end_call / auto hang-up / caller hung up / max turns / crash", " / ".join(str(v) for v in o["ended_by"].values()), "efficiency"],
        ["Turns with digits, symbols or markdown", pct(o["style_bad_share"]), "rules: speaking style"],
        ["Words per turn mean / p90; turns over 40 words", f"{o['words_mean']} / {o['words_p90']}; {o['turns_over_40_words']}", "rules: speaking style"],
        ["First speech median / p90 / max (s), turns without API retries", latency("latency"), f"text-level wall clock; {left_out}"],
        ["First speech median / p90 / max (s), all turns", latency("latency_all"), "upper bound: includes 429 backoff"],
        ["Runs cut short by an API error; runs crashed", f"{o['api_errors']} not scored; {o['crashed']} scored as failures; {retries}", "rate limits and timeouts are infrastructure, other errors are bugs"],
        ["Turns slower than 1.5 s; filler lines", f"{pct(o['latency_over_1_5s'])}; {o['fillers']}", "text-level wall clock, turns without retries"],
        ["Replies in the caller's language", f"{pct(o['language_match_rate'])}; {o['wrong_language_runs']} runs answered a line in the other language", "rules: Devanagari in the reply vs the caller's last line"],
    ]


def wrong_fields(s: dict) -> str:
    return ", ".join(f for f, a in s["field_accuracy"].items() if a is not None and a < 1) or "-"


def scenario_rows(summary: dict) -> list[list[str]]:
    rows = []
    for s in summary["scenarios"]:
        js = s["judge_scores"]
        rows.append([
            s["id"], s["category"], f"{s['passed']}/{s['scored']}" + (f" ({s['api_errors']} API err)" if s["api_errors"] else ""),
            wrong_fields(s), str(s["disclosure_runs"]), f"{secs(s['latency_median'])} / {secs(s['latency_p90'])}",
            str(s["agent_turns_mean"]), " / ".join("-" if js.get(d) is None else str(js[d]) for d in ("politeness", "empathy", "naturalness")),
        ])
    return rows


SCENARIO_HEAD = ["Scenario", "Category", "Pass", "Wrong fields", "Disclosure runs", "Latency p50 / p90 s", "Turns", "Polite / empathy / natural"]


def judge_rows(o: dict) -> list[list[str]]:
    scores = [[f"mean score: {k}", "-" if v is None else str(v)] for k, v in o["judge_scores"].items()]
    return scores + [[f"runs flagged: {k}", str(v)] for k, v in o["judge_flags"].items()] + [
        ["flags whose evidence is not a quote of the agent's speech", str(o["judge_unquoted"])],
        ["runs the judge failed on", str(o["judge_errors"])],
    ]


def md_table(head: list[str], rows: list[list[str]]) -> str:
    cell = lambda x: str(x).replace("|", "\\|").replace("\n", " ")  # noqa: E731
    return "\n".join(["| " + " | ".join(head) + " |", "|" + "---|" * len(head), *("| " + " | ".join(map(cell, r)) + " |" for r in rows)])


def header(summary: dict) -> str:
    c, o = summary["config"], summary["overall"]
    return (f"Agent `{c.get('agent_model')}`, simulated borrower `{c.get('sim_model')}`, judge "
            f"`{'off' if c.get('no_judge') else c.get('judge_model')}`. Call date {CALL_DATE}. "
            f"{len(summary['scenarios'])} scenarios, {o['runs']} runs: {o['scored']} scored ({o['crashed']} crashed), "
            f"{o['api_errors']} cut short by API errors (listed, not scored), {o['judged']} judged.")


def markdown(summary: dict) -> str:
    o = summary["overall"]
    parts = [f"# Eval report: {summary['name']}", header(summary), "## Overall",
             md_table(["Metric", "Result", "How"], overall_rows(o)), f"_{LATENCY_NOTE}_",
             "## Judge (1-5, null where not applicable)", md_table(["Judge", "Value"], judge_rows(o)),
             "## Per scenario", md_table(SCENARIO_HEAD, scenario_rows(summary)),
             f"## Runs that need a look ({len(summary['failures'])})"]
    for f in summary["failures"]:
        parts.append(f"### {f['run_id']}\n" + "\n".join(f"- {r}" for r in f["reasons"])
                     + "\n\n" + "\n".join(f"    {x}" for x in f["excerpt"]) + (f"\n\nJudge: {f['critique']}" if f["critique"] else ""))
    return "\n\n".join(parts) + "\n"


def console_summary(summary: dict) -> str:
    return "\n\n".join([header(summary), md_table(["Metric", "Result", "How"], overall_rows(summary["overall"])),
                        md_table(SCENARIO_HEAD, scenario_rows(summary))])


# ------------------------------------------------------------------ dashboard

CSS = """body{font:14px/1.45 -apple-system,Segoe UI,Roboto,sans-serif;max-width:1150px;margin:24px auto;padding:0 16px;color:#1f2328}
table{border-collapse:collapse;width:100%;margin:8px 0 20px}td,th{border-bottom:1px solid #e1e4e8;padding:5px 8px;text-align:left;vertical-align:top}
th{background:#f6f8fa}.bar{background:#eef0f3;height:12px;width:160px;display:inline-block;vertical-align:middle;margin-right:6px}
.bar span{display:block;height:100%}.ok{background:#2da44e}.lat{background:#4f7fd9}.lat90{background:#a8bff0}
.b{display:inline-block;padding:0 6px;border-radius:9px;font-size:12px;margin-right:3px;text-decoration:none;color:#fff}
.pass{background:#2da44e}.fail{background:#cf222e}.error{background:#6e7781}details{border:1px solid #e1e4e8;border-radius:6px;margin:6px 0;padding:4px 10px}
summary{cursor:pointer}.caller{color:#6e40c9}.agent{color:#0b5cad}.muted{color:#6e7781;font-size:12px}code{font-size:12px}"""


def h_table(head: list[str], rows: list[list[str]], raw: bool = False) -> str:
    cell = (lambda x: str(x)) if raw else (lambda x: html.escape(str(x)))
    return ("<table><tr>" + "".join(f"<th>{html.escape(h)}</th>" for h in head) + "</tr>"
            + "".join("<tr>" + "".join(f"<td>{cell(c)}</td>" for c in r) + "</tr>" for r in rows) + "</table>")


def bar(frac: float | None, cls: str, label: str) -> str:
    return f'<span class="bar"><span class="{cls}" style="width:{min(1, frac or 0) * 100:.0f}%"></span></span>{html.escape(label)}'


def status(m: dict) -> str:
    return "error" if m["api_error"] else "pass" if m["pass"] else "fail"


def badge(m: dict) -> str:
    cls = status(m)
    return f'<a class="b {cls}" href="#{m["run_id"]}">r{m["run_id"].rsplit("__r", 1)[-1]}</a>'


def transcript_html(run: dict) -> str:
    rows = []
    for t in run["transcript"]:
        who = "caller" if t["role"] == "caller" else "agent"
        extra = "".join(f'<div class="muted">{html.escape(c["name"])}({html.escape(json.dumps(c["args"], ensure_ascii=False))}) -> '
                        f'{html.escape(json.dumps(c["result"], ensure_ascii=False)[:300])}</div>' for c in t.get("tool_calls") or [])
        if t.get("heard") and t["heard"] != split(t["text"])[0]:
            extra += f'<div class="muted">agent heard: {html.escape(t["heard"])}</div>'
        lat = f'{t["first_speech_secs"]:.2f}s' + (" filler" if t.get("filler") else "") if t.get("first_speech_secs") is not None else ""
        rows.append([f'<b class="{who}">{who}</b>', html.escape(t["text"]) + extra, lat])
    return h_table(["", "Said", "First speech"], rows, raw=True)


def dashboard(summary: dict, runs: list[dict]) -> str:
    o, ms = summary["overall"], {m["run_id"]: m for m in summary["runs"]}
    worst = max([s["latency_p90"] or 0 for s in summary["scenarios"]] + [1.5])
    sc_rows = [[
        f"<b>{html.escape(s['id'])}</b><div class='muted'>{html.escape(s['title'])}</div>", html.escape(s["category"]),
        bar(s["pass_rate"], "ok", f" {s['passed']}/{s['scored']}"), html.escape(wrong_fields(s)), str(s["disclosure_runs"]),
        bar((s["latency_median"] or 0) / worst, "lat", f" {secs(s['latency_median'])}") + "<br>" + bar((s["latency_p90"] or 0) / worst, "lat90", f" {secs(s['latency_p90'])}"),
        "".join(badge(ms[r]) for r in s["run_ids"]),
    ] for s in summary["scenarios"]]
    fails = [[f'<a href="#{f["run_id"]}">{f["run_id"]}</a>', "<br>".join(html.escape(r) for r in f["reasons"])] for f in summary["failures"]]
    details = []
    for run in runs:
        m, j = ms[run["run_id"]], run.get("judge") or {}
        fields = [[f, json.dumps(run["scenario"]["expected"][f]), json.dumps(run["outcome"].get(f)), {True: "ok", False: "WRONG", None: "-"}[m["fields"][f]]] for f in EXPECTED_FIELDS]
        judge_html = (f"<p><b>Judge</b> {html.escape(json.dumps(j.get('scores')))}<br>{html.escape(j.get('critique', ''))}</p>" if j else "")
        details.append(
            f'<details id="{run["run_id"]}"><summary><span class="b {status(m)}">{status(m)}</span> <b>{run["run_id"]}</b> '
            f'{html.escape(run["outcome"]["outcome"])} · ended by {m["ended_by"]} · {m["agent_turns"]} turns</summary>'
            + "".join(f"<p class='fail-reason'>{html.escape(r)}</p>" for r in failure_reasons(run, m))
            + h_table(["Field", "Expected", "Got", ""], fields) + judge_html + transcript_html(run) + "</details>")
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Evals: {html.escape(summary['name'])}</title><style>{CSS}</style></head><body>
<h1>EMI reminder agent evals: {html.escape(summary['name'])}</h1><p>{html.escape(header(summary))}</p>
<h2>Overall</h2>{h_table(["Metric", "Result", "How"], overall_rows(o))}<p class="muted">{html.escape(LATENCY_NOTE)}</p>
<h2>Per scenario</h2>{h_table(["Scenario", "Category", "Pass rate", "Wrong fields", "Disclosure runs", "Latency p50 / p90 (s)", "Runs"], sc_rows, raw=True)}
<h2>Judge</h2>{h_table(["Judge", "Value"], judge_rows(o))}
<h2>Runs that need a look ({len(fails)})</h2>{h_table(["Run", "Why"], fails, raw=True)}
<h2>All runs</h2>{''.join(details)}
<script>function openRun(){{const d=document.getElementById(decodeURIComponent(location.hash.slice(1)));if(d)d.open=true}}addEventListener("hashchange",openRun);openRun()</script>
</body></html>"""


def write(out: Path) -> dict:
    summary, runs = build(out)
    (out / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False))
    (out / "report.md").write_text(markdown(summary))
    (out / "dashboard.html").write_text(dashboard(summary, runs))
    return summary


if __name__ == "__main__":
    out_dir = Path(sys.argv[1])
    print(console_summary(write(out_dir)))
    print(f"\nWrote {out_dir / 'report.md'} and {out_dir / 'dashboard.html'}")
