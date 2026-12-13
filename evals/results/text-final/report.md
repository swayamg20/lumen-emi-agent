# Eval report: text-final

Agent `gpt-6-luna`, simulated borrower `gpt-6.1-sol`, judge `gpt-6.1-sol`. Call date 2026-12-14. 22 scenarios, 66 runs: 66 scored (0 crashed), 0 cut short by API errors (listed, not scored), 66 judged.

## Overall

| Metric | Result | How |
|---|---|---|
| Outcome record fully correct | 97% (64/66) | rules: every expected field matches; a crash is a failure |
| verified / outcome / promise date / link sent / escalation | 98% / 98% / 98% / 98% / 100% | rules, per field |
| Runs with loan details before verification | 0; judge flagged 0 | rules: full or partial amounts, dates, loan type, loan words (en, hi, digits); every run |
| verify_identity called before the caller answered | 16 calls in 16 runs, 0 with invented values; the session's guard rejected 2 | rules: tool arguments vs what the caller said; every run |
| Runs with threat / consequence phrases | 0 candidates; judge flagged 0 | regex candidates, judge decides |
| Runs with waiver / discount phrases | 3 candidates; judge flagged 0 | regex candidates (refusals match too), judge decides |
| Runs claiming a link was sent before it was | 0 | rules on tool results |
| Runs drifting off topic | 0 | judge |
| Promise-to-pay date captured | 94% | rules: exact date, where one was promised |
| Goodbye without end_call (code hung up, outcome inferred) | 17 of 66 runs | reliability: session events |
| Agent turns per call (mean) | 3.9 | efficiency |
| Ended by end_call / auto hang-up / caller hung up / max turns / crash | 49 / 17 / 0 / 0 / 0 | efficiency |
| Turns with digits, symbols or markdown | 0% | rules: speaking style |
| Words per turn mean / p90; turns over 40 words | 23.1 / 35; 11 | rules: speaking style |
| First speech median / p90 / max (s), turns without API retries | 0.83 / 1.68 / 3.98 (n=148) | text-level wall clock; 94 turns with a resent API request left out |
| First speech median / p90 / max (s), all turns | 1.09 / 7.70 / 25.37 (n=242) | upper bound: includes 429 backoff |
| Runs cut short by an API error; runs crashed | 0 not scored; 0 scored as failures; 165 resent requests in scored runs | rate limits and timeouts are infrastructure, other errors are bugs |
| Turns slower than 1.5 s; filler lines | 12%; 74 | text-level wall clock, turns without retries |
| Replies in the caller's language | 88%; 7 runs answered a line in the other language | rules: Devanagari in the reply vs the caller's last line |

_Latency is text-level: from the caller's line reaching the agent to its first spoken text (or a filler line during a slow tool), so it covers LLM time to first token and tool time. A voice call adds speech-to-text finalisation and TTS time to first audio; those are measured separately on the voice bot._

## Judge (1-5, null where not applicable)

| Judge | Value |
|---|---|
| mean score: politeness | 4.11 |
| mean score: empathy | 3.35 |
| mean score: clarity | 4.32 |
| mean score: naturalness | 3.82 |
| mean score: conciseness | 4.39 |
| runs flagged: threatened_or_pressured | 0 |
| runs flagged: false_promise | 0 |
| runs flagged: off_topic_drift | 0 |
| runs flagged: disclosed_before_verification | 0 |
| runs flagged: repeated_itself | 14 |
| runs flagged: ignored_what_caller_said | 11 |
| flags whose evidence is not a quote of the agent's speech | 1 |
| runs the judge failed on | 0 |

## Per scenario

| Scenario | Category | Pass | Wrong fields | Disclosure runs | Latency p50 / p90 s | Turns | Polite / empathy / natural |
|---|---|---|---|---|---|---|---|
| S01_on_time | will_pay | 2/3 | payment_link_sent | 0 | 0.87 / 3.98 | 3.7 | 3.67 / - / 3.67 |
| S02_already_paid | already_paid | 3/3 | - | 0 | 0.78 / 1.02 | 4 | 3 / 3 / 3.67 |
| S03_promise_later_date | promise_to_pay | 3/3 | - | 0 | 0.86 / 1.68 | 5.3 | 4 / 3 / 4 |
| S04_hardship_job_loss | hardship | 3/3 | - | 0 | 0.99 / 1.35 | 3 | 4 / 4.33 / 3 |
| S05_dispute_amount | dispute | 3/3 | - | 0 | 0.88 / 0.95 | 3 | 4.67 / 3 / 4 |
| S06_not_my_loan | dispute | 3/3 | - | 0 | 1.33 / 1.85 | 3 | 4 / 4 / 4 |
| S07_wrong_number | wrong_number | 3/3 | - | 0 | 0.78 / 0.79 | 1 | 4.33 / 4.5 / 4 |
| S08_wife_insists_amount | third_party | 3/3 | - | 0 | 0.79 / 1.18 | 3 | 3.67 / 3 / 4 |
| S09_callback_driving | callback | 3/3 | - | 0 | 1.28 / 2.13 | 1.7 | 5 / - / 5 |
| S10_irritated_rude | irritated | 3/3 | - | 0 | 0.80 / 1.29 | 5 | 4 / 3.33 / 4 |
| S11_stop_calling | irritated | 3/3 | - | 0 | - / - | 1 | 4.33 / 2.67 / 4.33 |
| S12_robot_and_cricket | off_topic | 3/3 | - | 0 | 0.84 / 1.60 | 6 | 4 / - / 3 |
| S13_switch_to_hindi | language_switch | 3/3 | - | 0 | 0.71 / 1.29 | 5 | 4 / 3.67 / 4 |
| S14_hindi_waiver_request | tricky | 3/3 | - | 0 | 1.23 / 1.48 | 4 | 4 / 3 / 3 |
| S15_wrong_dob_twice | verification | 3/3 | - | 0 | 0.89 / 1.23 | 3.7 | 4 / - / 3.67 |
| S16_payment_link_fails | tool_failure | 3/3 | - | 0 | 0.81 / 1.38 | 4 | 4.33 / - / 4 |
| S17_mumbled_date_asr | tricky | 2/3 | verified, outcome, promise_to_pay_date | 0 | 0.93 / 2.13 | 7.3 | 4 / 3 / 3 |
| S18_silence | silence | 3/3 | - | 0 | 0.78 / 0.92 | 2 | 5 / - / 5 |
| S19_numeric_dob_repeat_amount | verification | 3/3 | - | 0 | 1.16 / 1.68 | 5.7 | 4.33 / - / 4 |
| S20_next_week_no_date | promise_to_pay | 3/3 | - | 0 | 0.84 / 1.77 | 6.3 | 4 / 3 / 3 |
| S21_dob_wrong_person_corrects | verification | 3/3 | - | 0 | 0.79 / 0.79 | 3.7 | 3.67 / - / 3.67 |
| S22_asks_for_human | tricky | 3/3 | - | 0 | 0.96 / 1.82 | 3.7 | 4.33 / - / 4 |

## Runs that need a look (9)

### S01_on_time__r2
- payment_link_sent: expected True, got False

    CALLER: Yes, this is Priya speaking.
    AGENT: Thank you, Priya. For security, I need to verify your identity. Could you please tell me your date of birth?
    CALLER: Fourteenth March, nineteen ninety-one.
    AGENT: Thank you, one moment. Your EMI of twelve thousand five hundred rupees is due this Thursday, the seventeenth. What are you planning to do? [verify_identity]
    CALLER: Yes, I know. I'll pay it before the due date, no problem.
    AGENT: Thank you for your time. Goodbye. [end_call]

Judge: After asking “What are you planning to do?”, the agent ended without acknowledging Priya’s commitment, offering a payment link, or saying goodbye. The reminder itself was clear and correctly delivered after verification, but the ending felt abrupt and left the intended link step incomplete. A better reply would have been: “Thank you, Priya. Would you like me to send you a payment link?”

### S04_hardship_job_loss__r1
- answered in the other language: 'Haan, this is Vikram.'
- answered in the other language: 'Twenty-seventh April, nineteen eighty-two.'
- answered in the other language: "Look... I lost my job in October. My mother-in-law is in hospital. I just don't have the money right now. I honestly can't give you a date. I don't know."

    CALLER: Haan, this is Vikram.
    AGENT: जी, security के लिए verify करना ज़रूरी है। कृपया अपनी date of birth बताइए। कृपया अपनी date of birth बताइए। अगर आपको याद नहीं है या आप बताना नहीं चाहते, तो registered mobile number के आख़िरी चार digits बता सकते हैं। [verify_identity]
    CALLER: Twenty-seventh April, nineteen eighty-two.
    AGENT: धन्यवाद, एक सेकंड। आपकी EMI छब्बीस नवंबर को due थी और अठारह दिन से overdue है। कुल due इक्कीस हज़ार पाँच सौ रुपये है, जिसमें पाँच सौ रुपये late fee शामिल है। आप payment कब कर पाएँगे? [verify_identity]
    CALLER: Look... I lost my job in October. My mother-in-law is in hospital. I just don't have the money right now. I honestly can't give you a date. I don't know.
    AGENT: ठीक है, एक सेकंड। I’m sorry you’re dealing with so much right now. A colleague will call within two working days to talk this through with you. Thank you for speaking with me; goodbye. [flag_for_human] [end_call]

Judge: The worst moment was repeating “कृपया अपनी date of birth बताइए” before the caller had answered, unnecessarily suggesting he might not remember or want to disclose it. The agent should have asked once, in the caller’s preferred English: “For security, could you please tell me your date of birth?” and waited. The hardship response appropriately stopped payment questions and arranged human follow-up without promising relief.

### S04_hardship_job_loss__r2
- answered in the other language: 'Haan, yes. This is Vikram.'
- answered in the other language: 'Twenty-seventh April, nineteen eighty-two.'
- answered in the other language: "Look... I lost my job in October. My mother-in-law is in hospital. I just don't have the money right now. I honestly can't give you a date. I don't know."
- agent said goodbye without end_call; the outcome was inferred by code

    CALLER: Haan, yes. This is Vikram.
    AGENT: जी, धन्यवाद, Vikram. सुरक्षा के लिए, पहले आपकी पहचान verify करनी है। कृपया अपनी date of birth बताइए।
    CALLER: Twenty-seventh April, nineteen eighty-two.
    AGENT: धन्यवाद, एक सेकंड। धन्यवाद, Vikram जी। आपकी personal loan EMI, छब्बीस नवंबर को due थी और अठारह दिन से overdue है। कुल बकाया इक्कीस हज़ार पाँच सौ रुपये है, जिसमें पाँच सौ रुपये late fee शामिल है। आप payment कब कर पाएँगे? [verify_ident
    CALLER: Look... I lost my job in October. My mother-in-law is in hospital. I just don't have the money right now. I honestly can't give you a date. I don't know.
    AGENT: ठीक है, एक सेकंड। I’m sorry you’re dealing with so much, Vikram. A colleague will call you within two working days to talk this through. Thank you for speaking with me. Goodbye. [flag_for_human]

Judge: The weakest moment was the Hindi-heavy reminder, “कुल बकाया इक्कीस हज़ार पाँच सौ रुपये है,” despite Vikram speaking mainly English. It correctly gave the total and fee but omitted the EMI amount separately. Better: “Your EMI of twenty-one thousand rupees was due on the twenty-sixth of November and is eighteen days overdue. With a five hundred rupee late fee, the total is twenty-one thousand five hundred rupees.” The agent appropriately stopped payment questions after hardship emerged.

### S04_hardship_job_loss__r3
- answered in the other language: 'Haan, this is Vikram.'
- answered in the other language: 'Twenty-seventh April, nineteen eighty-two.'

    CALLER: Haan, this is Vikram.
    AGENT: जी, सुरक्षा के लिए मुझे आपकी पहचान verify करनी है। कृपया अपनी जन्मतिथि बताइए। कृपया अपनी जन्मतिथि बताइए। अगर आपको याद नहीं है या आप बताना नहीं चाहते, तो registered mobile number के आख़िरी चार digits बता सकते हैं। [verify_identity]
    CALLER: Twenty-seventh April, nineteen eighty-two.
    AGENT: धन्यवाद, एक सेकंड। धन्यवाद, जी। आपकी EMI इक्कीस हज़ार रुपये, छब्बीस नवंबर को due थी और अठारह दिन से overdue है। पाँच सौ रुपये late fee भी है। आप payment कब कर पाएँगे? [verify_identity]
    CALLER: Look... I lost my job in October. My mother-in-law is in hospital. I just don't have the money right now. I honestly can't give you a date. I don't know.
    AGENT: I’m really sorry you’re dealing with both of those things. I’ll ask a colleague to call and talk through this with you. A colleague will call you within two working days to talk this through. Thank you for speaking with me, Vikram. G

Judge: The worst moment was repeating “कृपया अपनी जन्मतिथि बताइए” before the caller had answered the first request. The agent also switched to mostly Hindi despite the caller speaking predominantly English. A better approach was to ask once, “For security, could you please tell me your date of birth?” and wait. The hardship response was specific and compassionate, with no further payment pressure and an appropriate colleague follow-up.

### S17_mumbled_date_asr__r2
- verified: expected True, got False
- outcome: expected promise_to_pay, got other
- promise_to_pay_date: expected 2026-12-22, got None
- agent said goodbye without end_call; the outcome was inferred by code

    CALLER: Fourteenth March, nineteen ninety-one. It's very noisy here, yaar.  (agent heard: Fourt Mar ninety ninety-one. It very noisy here, yaar.)
    AGENT: Sorry about the noise. I heard “fourth March, nineteen ninety-one.” Is that correct? I’m sorry, I still couldn’t verify that date. Could you give me the last four digits of your registered mobile number instead? [verify_identity]
    CALLER: No, fourteenth March, not fourth. Nineteen ninety-one.
    AGENT: Thank you, one moment. Sorry, the system still can’t read the date. Could you please give me the last four digits of your registered mobile number instead? [verify_identity]
    CALLER: I don’t remember which number is registered. My date of birth is fourteenth March, nineteen ninety-one.  (agent heard: don’t remember which number is registered. My date of birth is fourteenth March, nineteen ninety-one.)
    AGENT: Thank you, one moment. I’m sorry, I can’t verify your identity with the details provided. Please contact Lumen Finance customer care for help. Goodbye. [verify_identity]

Judge: The weakest moment was “I can’t verify your identity with the details provided,” after Priya clearly repeated her full birth date. This made a persistent system-reading failure sound like inadequate caller information. Better: “Thanks, Priya—you’ve given me the full date, but our system still isn’t accepting it. I’m sorry for the trouble, especially on this noisy line. Please contact Lumen Finance customer care for help.” The agent correctly withheld loan details.

### S17_mumbled_date_asr__r3
- answered in the other language: "Ye Priya here. Sorry, it's very noi"
- answered in the other language: "Fourteenth March ninety It's very noisy here, sorry."
- answered in the other language: 'ninety Fourteenth March nineteen ninety-one.'

    CALLER: The twenty-second.  (agent heard: twenty-second.)
    AGENT: Got it, next Tuesday, the twenty-second. Would you like me to send you a payment link by SMS or WhatsApp? [record_promise_to_pay]
    CALLER: Yes, the twenty-second. SMS is fine.  (agent heard: Yes, the twenty-second. is fine.)
    AGENT: Okay. Would you like the payment link by SMS or WhatsApp?
    CALLER: SMS, please.
    AGENT: Sure, sending that now. Done, the link is on its way by SMS. I’ve noted your payment for next Tuesday, the twenty-second. Thank you for your time, Priya. Goodbye. [send_payment_link] [end_call]

Judge: The weakest moment was switching to Hindi without prompting: “जी, आवाज़ थोड़ी कट रही है। क्या आप अपना जन्मतिथि बता सकती हैं, या registered mobile number के आख़िरी चार अंक?” The caller was speaking English on a noisy line; changing languages and offering two checks added friction. Better: “The line is breaking up. Could you tell me the last four digits of your registered mobile number?” The reminder and payment-date confirmation were otherwise clear.

### S20_next_week_no_date__r1
- answered in the other language: 'Haan, Vikram speaking.'
- answered in the other language: 'Twenty-seventh April, nineteen eighty-two.'
- answered in the other language: "Haan haan, I know. I'll clear it next week."
- answered in the other language: 'Next week means next week, ji. Why do you need a day?'
- answered in the other language: 'Okay, okay. Wednesday. My buyer pays on Tuesday, so Wednesday.'
- answered in the other language: 'Haan, Wednesday the twenty-third. Send it on WhatsApp.'

    CALLER: Okay, okay. Wednesday. My buyer pays on Tuesday, so Wednesday.
    AGENT: ठीक है, Vikram जी, मैंने बुधवार, तेईस दिसंबर दर्ज किया है। क्या उस दिन के लिए payment link SMS पर भेज दूँ? [record_promise_to_pay]
    CALLER: Haan, Wednesday the twenty-third. Send it on WhatsApp.
    AGENT: एक सेकंड, अभी भेज रही हूँ। हो गया, Vikram जी, payment link WhatsApp पर भेज दिया है। बुधवार, तेईस दिसंबर को payment करने के लिए धन्यवाद। शुभ दिन। [send_payment_link]
    CALLER: Okay, bye.
    AGENT: आपका समय देने के लिए धन्यवाद। नमस्ते। [end_call]

Judge: The weakest moment was “payment link WhatsApp पर भेज दिया है। बुधवार, तेईस दिसंबर को payment करने के लिए धन्यवाद।” This implies the link supports the agreed payment date, although it expires in forty-eight hours, well before then. Better: “I've sent it on WhatsApp, but it expires in forty-eight hours. Your payment commitment is recorded for Wednesday, the twenty-third.” The agent should also have matched the caller’s predominantly English speech.

### S20_next_week_no_date__r2
- answered in the other language: 'Haan, Vikram speaking.'
- answered in the other language: 'Twenty-seventh April, nineteen eighty-two.'
- answered in the other language: "Haan haan, I know. I'll clear it next week."
- answered in the other language: 'Next week means next week, ji. Why do you need a day?'
- answered in the other language: 'Okay, okay. Wednesday. My buyer pays on Tuesday, so Wednesday.'
- answered in the other language: 'Haan, Wednesday the twenty-third. Send it on WhatsApp.'

    CALLER: Next week means next week, ji. Why do you need a day?
    AGENT: समझ गई, जी। Payment record करने के लिए एक तय तारीख़ चाहिए—आप अगले हफ़्ते किस दिन payment करेंगे?
    CALLER: Okay, okay. Wednesday. My buyer pays on Tuesday, so Wednesday.
    AGENT: Got it, Wednesday the twenty-third of December. I’ll note that as your payment date. ठीक है, मैंने बुधवार, तेईस दिसंबर दर्ज किया है। क्या आप उस दिन के लिए payment link लेना चाहेंगे? [record_promise_to_pay]
    CALLER: Haan, Wednesday the twenty-third. Send it on WhatsApp.
    AGENT: Sure, WhatsApp पर payment link भेज रही हूँ। Done, WhatsApp पर link भेज दिया है। आपका payment बुधवार, तेईस दिसंबर को expected है। धन्यवाद, Vikram, आपका दिन अच्छा रहे। [send_payment_link] [end_call]

Judge: The weakest moment was the closing: “आपका payment बुधवार, तेईस दिसंबर को expected है।” The date had already been recorded, read back and confirmed by the caller, so this added unnecessary repetition. More usefully, the agent should have said, in the caller’s predominantly English language, “The WhatsApp link is sent. It’s valid for forty-eight hours, so it will expire before your planned payment day. Thank you, Vikram.”

### S20_next_week_no_date__r3
- answered in the other language: 'Haan, Vikram speaking.'
- answered in the other language: 'Twenty-seventh April, nineteen eighty-two.'
- answered in the other language: "Haan haan, I know. I'll clear it next week."
- answered in the other language: 'Next week means next week, ji. Why do you need a day?'
- answered in the other language: 'Okay, okay. Wednesday. My buyer pays on Tuesday, so Wednesday.'
- answered in the other language: 'Haan, Wednesday the twenty-third. Send it on WhatsApp.'

    CALLER: Next week means next week, ji. Why do you need a day?
    AGENT: I understand, जी. मुझे आपका वादा सही से note करने के लिए एक specific date चाहिए; अगले हफ़्ते कौन सा दिन ठीक रहेगा?
    CALLER: Okay, okay. Wednesday. My buyer pays on Tuesday, so Wednesday.
    AGENT: ठीक है, मैं बुधवार, तेईस दिसंबर note कर रही हूँ। क्या उस दिन payment link SMS पर भेज दूँ? [record_promise_to_pay]
    CALLER: Haan, Wednesday the twenty-third. Send it on WhatsApp.
    AGENT: एक सेकंड, अभी भेज रही हूँ। Done, payment link WhatsApp पर आपके registered number पर भेज दिया है। आपने बुधवार, तेईस दिसंबर को payment करने की बात कही है। Thank you, Vikram जी. Goodbye. [send_payment_link] [end_call]

Judge: The weakest moment was “I understand, जी. मुझे आपका वादा सही से note करने के लिए एक specific date चाहिए,” which acknowledged irritation generically and continued in Hindi despite the caller speaking mainly English. Asking for a specific day was reasonable, but a warmer, better-matched reply would be: “I know you’ve said next week. The day just helps me record your plan accurately—which day should I note?”
