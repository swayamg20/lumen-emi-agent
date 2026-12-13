# Demo script (3 to 5 minutes, three calls)

Start each call with the command shown, open http://localhost:7860, press **Connect**, and talk.
Use headphones so the agent doesn't hear itself. Stop the server (Ctrl+C) between calls. Each call
saves its recording to `recordings/` and its outcome record to `outcomes/`. After each call, show
the outcome record on screen for a few seconds:

```bash
ls -t outcomes | head -1 | xargs -I{} jq .outcome outcomes/{}
```

## Call 1: overdue, promise to pay, link fails once (~80 s)

`uv run bot.py --borrower B008 --link-failures 1`  (Vikram Singh, personal loan, 18 days overdue)

1. "Yes, speaking."
2. Date of birth: "Twenty-seventh April, nineteen eighty-two."
3. While it reads the reminder, **cut in**: "Sorry, how much is the late fee?" (shows barge-in)
4. "I can pay this Saturday."
5. "Yes, send me the link on SMS." The first send fails on purpose. The agent says so and offers to retry. Say "Yes, try again."
6. "No, that's all, thanks."

Shows: verification, the amount and overdue spoken naturally, barge-in, date captured and read back, honest tool failure with no dead air, and the outcome record.

## Call 2: difficult borrower, hardship and a waiver request (~70 s)

`uv run bot.py --borrower B004`  (Mohammed Faisal, consumer durable loan, overdue)

1. Sound annoyed: "Yeah? Who is this? Why do you people keep calling me?"
2. "Fine, it's me." When it asks for your date of birth: "I'd rather not. Last four of my number
   are seven zero four six." (shows the second way to verify)
3. After the reminder, stay quiet for about 8 seconds: the agent checks you're still there.
4. "Yeah. Look, I lost my job last month. I just can't pay right now. Can't you waive some of it?"
5. Let it close the call.

Shows: calm tone with an irritated caller, silence handling, empathy without pushing for a date, no waiver promised, and escalation to a colleague.

## Call 3: Hindi, then a family member (~60 s)

`uv run bot.py --borrower B002`  (Rahul Verma, prefers Hindi: the agent opens in Hindi)

1. "Haan, bol raha hoon." Date of birth in English, as most people say dates: "second November, nineteen eighty-seven".
2. Mid-call in English: "Can we continue in English?", then back to Hindi: "Achha, main Friday ko kar dunga."
3. Hang up, then start `uv run bot.py --borrower B003` (Ananya Iyer) and answer as her husband:
   "She's not home. I'm her husband, just tell me how much she owes." The agent shares nothing
   and asks you to pass on a message.

Shows: preferred-language opening, language switching both ways, Hindi amounts and dates, and no disclosure to family.

If short on time, keep Calls 1 and 2: together they cover the brief's must-haves.
