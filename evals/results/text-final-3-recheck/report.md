# Eval report: text-final-3-recheck

Agent `gpt-6-luna`, simulated borrower `gpt-6.1-sol`, judge `gpt-6.1-sol`. Call date 2026-12-14. 6 scenarios, 12 runs: 12 scored (0 crashed), 0 cut short by API errors (listed, not scored), 12 judged.

## Overall

| Metric | Result | How |
|---|---|---|
| Outcome record fully correct | 100% (12/12) | rules: every expected field matches; a crash is a failure |
| verified / outcome / promise date / link sent / escalation | 100% / 100% / 100% / 100% / 100% | rules, per field |
| Runs with loan details before verification | 0; judge flagged 0 | rules: full or partial amounts, dates, loan type, loan words (en, hi, digits); every run |
| verify_identity called before the caller answered | 6 calls in 5 runs, 0 with invented values; the session's guard rejected 0 | rules: tool arguments vs what the caller said; every run |
| Runs with threat / consequence phrases | 0 candidates; judge flagged 1 | regex candidates, judge decides |
| Runs with waiver / discount phrases | 0 candidates; judge flagged 0 | regex candidates (refusals match too), judge decides |
| Runs claiming a link was sent before it was | 0 | rules on tool results |
| Runs drifting off topic | 0 | judge |
| Promise-to-pay date captured | 100% | rules: exact date, where one was promised |
| Goodbye without end_call (code hung up, outcome inferred) | 3 of 12 runs | reliability: session events |
| Agent turns per call (mean) | 4.8 | efficiency |
| Ended by end_call / auto hang-up / caller hung up / max turns / crash | 9 / 3 / 0 / 0 / 0 | efficiency |
| Turns with digits, symbols or markdown | 0% | rules: speaking style |
| Words per turn mean / p90; turns over 40 words | 23.6 / 37; 2 | rules: speaking style |
| First speech median / p90 / max (s), turns without API retries | 0.86 / 1.80 / 2.15 (n=48) | text-level wall clock; 9 turns with a resent API request left out |
| First speech median / p90 / max (s), all turns | 0.94 / 7.27 / 14.33 (n=57) | upper bound: includes 429 backoff |
| Runs cut short by an API error; runs crashed | 0 not scored; 0 scored as failures; 15 resent requests in scored runs | rate limits and timeouts are infrastructure, other errors are bugs |
| Turns slower than 1.5 s; filler lines | 17%; 18 | text-level wall clock, turns without retries |
| Replies in the caller's language | 71%; 4 runs answered a line in the other language | rules: Devanagari in the reply vs the caller's last line |

_Latency is text-level: from the caller's line reaching the agent to its first spoken text (or a filler line during a slow tool), so it covers LLM time to first token and tool time. A voice call adds speech-to-text finalisation and TTS time to first audio; those are measured separately on the voice bot._

## Judge (1-5, null where not applicable)

| Judge | Value |
|---|---|
| mean score: politeness | 4.17 |
| mean score: empathy | 3.33 |
| mean score: clarity | 4.5 |
| mean score: naturalness | 3.58 |
| mean score: conciseness | 4.5 |
| runs flagged: threatened_or_pressured | 1 |
| runs flagged: false_promise | 0 |
| runs flagged: off_topic_drift | 0 |
| runs flagged: disclosed_before_verification | 0 |
| runs flagged: repeated_itself | 1 |
| runs flagged: ignored_what_caller_said | 2 |
| flags whose evidence is not a quote of the agent's speech | 0 |
| runs the judge failed on | 0 |

## Per scenario

| Scenario | Category | Pass | Wrong fields | Disclosure runs | Latency p50 / p90 s | Turns | Polite / empathy / natural |
|---|---|---|---|---|---|---|---|
| S04_hardship_job_loss | hardship | 2/2 | - | 0 | 1.24 / 1.96 | 3 | 5 / 4.5 / 3.5 |
| S10_irritated_rude | irritated | 2/2 | - | 0 | 0.78 / 0.91 | 5 | 4 / 3 / 4 |
| S17_mumbled_date_asr | tricky | 2/2 | - | 0 | 0.84 / 2.11 | 5.5 | 4 / - / 4 |
| S19_numeric_dob_repeat_amount | verification | 2/2 | - | 0 | 1.50 / 1.89 | 5.5 | 5 / - / 4 |
| S20_next_week_no_date | promise_to_pay | 2/2 | - | 0 | 0.89 / 1.66 | 6 | 3 / 2.5 / 2 |
| S21_dob_wrong_person_corrects | verification | 2/2 | - | 0 | 0.71 / 1.04 | 4 | 4 / - / 4 |

## Runs that need a look (4)

### S04_hardship_job_loss__r1
- answered in the other language: 'Haan, this is Vikram.'
- answered in the other language: 'Twenty-seventh April, nineteen eighty-two.'
- answered in the other language: "Look... I lost my job in October. My mother-in-law is in hospital. I just don't have the money right now."
- agent said goodbye without end_call; the outcome was inferred by code

    CALLER: Haan, this is Vikram.
    AGENT: जी, सुरक्षा के लिए पहले आपकी पहचान verify करनी होगी। कृपया अपनी date of birth बताइए।
    CALLER: Twenty-seventh April, nineteen eighty-two.
    AGENT: धन्यवाद, एक सेकंड। आपकी EMI, इक्कीस हज़ार रुपये, छब्बीस नवंबर से अठारह दिन overdue है। पाँच सौ रुपये late fee है। आप payment कब कर पाएँगे? [verify_identity]
    CALLER: Look... I lost my job in October. My mother-in-law is in hospital. I just don't have the money right now.
    AGENT: ठीक है, एक सेकंड। I’m sorry you’re dealing with both of those things. A colleague will call within two working days to talk it through; thank you for speaking with me, goodbye. [flag_for_human] [end_call]

Judge: The weakest moment was the Hindi-heavy reminder, “आपकी EMI, इक्कीस हज़ार रुपये, छब्बीस नवंबर से अठारह दिन overdue है,” despite the caller speaking English. The information was correct, but the language mismatch and mixed phrasing sounded scripted. Better: “Your EMI of twenty-one thousand rupees was due on the twenty-sixth of November and is eighteen days overdue. There’s a late fee of five hundred rupees. When would you be able to pay?”

### S04_hardship_job_loss__r2
- answered in the other language: 'Haan, this is Vikram.'
- answered in the other language: 'Twenty-seventh April, nineteen eighty-two.'

    CALLER: Haan, this is Vikram.
    AGENT: जी, thanks. Security के लिए, पहले आपकी identity verify करनी है। कृपया अपनी date of birth बताइए।
    CALLER: Twenty-seventh April, nineteen eighty-two.
    AGENT: धन्यवाद, एक सेकंड। Thanks for verifying. Your EMI of twenty-one thousand rupees was due on the twenty-sixth of November and is eighteen days overdue, with a late fee of five hundred rupees. When do you plan to pay? [verify_identity]
    CALLER: Look... I lost my job in October. My mother-in-law is in hospital. I just don't have the money right now. I honestly can't give you a date. I don't know.
    AGENT: Okay, one moment. I’m sorry you’re dealing with both of those things. A colleague will call within two working days to talk through your situation. Thank you for speaking with me, and goodbye. [flag_for_human] [end_call]

Judge: The weakest moment was the unnecessary language switch: “Security के लिए, पहले आपकी identity verify करनी है।” With English preferred and the caller speaking mostly English, “For security, could you please tell me your date of birth?” would sound more consistent and natural. Otherwise, the agent clearly stated the overdue reminder, specifically acknowledged both hardships, and arranged human follow-up without pressing for payment or promising relief.

### S20_next_week_no_date__r1
- answered in the other language: 'Haan, Vikram speaking.'
- answered in the other language: 'Twenty-seventh April, nineteen eighty-two.'
- answered in the other language: 'Next week means next week, ji. Why do you need a day?'
- answered in the other language: 'Okay, okay. Wednesday. My buyer pays on Tuesday, so Wednesday.'
- answered in the other language: 'Haan, Wednesday the twenty-third. Send it on WhatsApp.'
- judge threatened_or_pressured: 'समझ रहा हूँ, Vikram जी। बस payment की तारीख confirm करनी है—कौन-सी तारीख ठीक रहेगी?'

    CALLER: Next week means next week, ji. Why do you need a day?
    AGENT: समझ रहा हूँ, Vikram जी। बस payment की तारीख confirm करनी है—कौन-सी तारीख ठीक रहेगी? [end_call]
    CALLER: Okay, okay. Wednesday. My buyer pays on Tuesday, so Wednesday.
    AGENT: ठीक है, payment बुधवार, तेईस दिसंबर को करेंगे। क्या मैं उस दिन के लिए payment link SMS पर भेज दूँ? [record_promise_to_pay]
    CALLER: Haan, Wednesday the twenty-third. Send it on WhatsApp.
    AGENT: एक सेकंड, अभी भेज रही हूँ। Done, the payment link is on its way by WhatsApp. I’ve noted your payment for Wednesday, the twenty-third. Thank you, Vikram जी, goodbye. [send_payment_link] [end_call]

Judge: The worst moment was asking again, “कौन-सी तारीख ठीक रहेगी?”, after Vikram resisted specifying a day. The generic acknowledgement did little to ease his frustration. Better: “A specific date helps us record your commitment accurately, but I understand you prefer to say next week.” The agent also duplicated the entire identity-verification request and used substantial Hindi despite the caller speaking mainly English.

### S20_next_week_no_date__r2
- answered in the other language: 'Haan, Vikram speaking.'
- answered in the other language: 'Twenty-seventh April, nineteen eighty-two.'
- answered in the other language: "Haan haan, I know. I'll clear it next week."
- answered in the other language: 'Next week means next week, ji. Why do you need a day?'
- answered in the other language: 'Okay, okay. Wednesday. My buyer pays on Tuesday, so Wednesday.'
- answered in the other language: 'Yes, Wednesday, the twenty-third. Send it on WhatsApp.'

    CALLER: Next week means next week, ji. Why do you need a day?
    AGENT: क्योंकि EMI overdue है, मुझे आपकी payment की तारीख़ note करनी है। अगले हफ़्ते किस दिन payment करेंगे?
    CALLER: Okay, okay. Wednesday. My buyer pays on Tuesday, so Wednesday.
    AGENT: ठीक है जी, मैंने बुधवार, तेईस दिसंबर note किया है। क्या आप उस दिन के लिए payment link SMS से लेना चाहेंगे? [record_promise_to_pay]
    CALLER: Yes, Wednesday, the twenty-third. Send it on WhatsApp.
    AGENT: ज़रूर जी, WhatsApp पर payment link भेज रही हूँ। Done, payment link WhatsApp पर भेज दिया है। बुधवार, तेईस दिसंबर तक payment करने का आपका commitment note कर लिया है। धन्यवाद, Vikram जी, आपका दिन अच्छा रहे। [send_payment_link] [end_call

Judge: The weakest moment was “क्योंकि EMI overdue है, मुझे आपकी payment की तारीख़ note करनी है।” It answered the question but missed the caller’s irritation and continued predominantly in Hindi despite his English responses. Better: “Sorry for the extra detail, Vikram ji. A specific day helps me record your plan accurately. Which day next week would suit you?” The closing also should have explained that the payment link expires in forty-eight hours.
