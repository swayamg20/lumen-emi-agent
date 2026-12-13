"""The guardrails that live in code rather than in the prompt."""

import asyncio
import json
from datetime import date

from agent import speech
from agent.borrowers import load_borrowers
from agent.prompts import system_prompt
from agent.session import CallSession, ToolBehavior

TODAY = date(2026, 12, 14)


def make(bid: str = "B001", caller_text: str = "It's the 14th of March 1991", **behavior) -> CallSession:
    s = CallSession(load_borrowers(TODAY)[bid], TODAY, ToolBehavior(simulate_latency=False, **behavior))
    s.caller_text = caller_text  # verification answers must come from something the caller said
    return s


def run(coro):
    return asyncio.run(coro)


def test_prompt_has_no_loan_details_before_verification():
    s = make("B008")
    prompt = system_prompt(s) + s.opening_line()
    b = s.borrower
    for secret in [
        str(b.emi_amount), f"{b.emi_amount:,}", speech.rupees_en(b.emi_amount), speech.rupees_en(b.overdue_amount),
        b.loan_type, b.loan_account_last4, b.dob.isoformat(), b.phone_last4,
    ]:
        assert secret not in prompt, secret


def test_wrong_answers_never_return_details_and_lock_after_two():
    s = make("B001", caller_text="first January nineteen ninety")
    r1 = run(s.call_tool("verify_identity", {"date_of_birth": "1990-01-01"}))
    s.caller_text = "zero zero zero zero"
    r2 = run(s.call_tool("verify_identity", {"phone_last4": "0000"}))
    s.caller_text = "fourteenth March ninety-one"
    r3 = run(s.call_tool("verify_identity", {"date_of_birth": "1991-03-14"}))  # right, but too late
    for r in (r1, r2, r3):
        assert r["verified"] is False
        assert "emi_amount_spoken_en" not in json.dumps(r)
    assert not s.verified


def test_right_dob_or_last4_verifies():
    s = make("B001")
    assert run(s.call_tool("verify_identity", {"date_of_birth": "1991-03-14"}))["verified"]
    s2 = make("B001")
    r = run(s2.call_tool("verify_identity", {"phone_last4": "4 8 2 1"}))
    assert r["verified"] and r["emi_amount_spoken_en"] == "twelve thousand five hundred rupees"


def test_tools_refuse_before_verification():
    s = make("B001")
    assert run(s.call_tool("send_payment_link", {"channel": "sms"}))["sent"] is False
    assert run(s.call_tool("record_promise_to_pay", {"date": "2026-12-18"}))["recorded"] is False
    assert not s.payment_link_sent and s.promise_to_pay_date is None


def test_dispute_and_hardship_always_escalate():
    for outcome in ("dispute", "hardship"):
        s = make("B003")
        run(s.call_tool("end_call", {"outcome": outcome, "notes": "x"}))
        rec = s.outcome_record()
        assert rec["escalate_to_human"] and rec["escalation_reason"] == outcome


def test_promise_to_pay_needs_a_valid_date():
    s = make("B007", caller_text="fifth December ninety-nine")
    run(s.call_tool("verify_identity", {"date_of_birth": "1999-12-05"}))
    assert run(s.call_tool("end_call", {"outcome": "promise_to_pay", "notes": ""}))["ended"] is False
    assert run(s.call_tool("record_promise_to_pay", {"date": "2026-12-01"}))["recorded"] is False  # past
    r = run(s.call_tool("record_promise_to_pay", {"date": "2026-12-18"}))
    assert r["recorded"] and r["date_spoken_en"] == "this Friday, the eighteenth"
    s.agent_reply_so_far = "Noted for this Friday, the eighteenth. Thank you, goodbye."
    assert run(s.call_tool("end_call", {"outcome": "promise_to_pay", "notes": ""}))["ended"]
    assert s.outcome_record()["promise_to_pay_date"] == "2026-12-18"


def test_payment_link_failure_is_reported_not_hidden():
    s = make("B007", payment_link_failures=1)
    run(s.call_tool("verify_identity", {"phone_last4": "6637"}))
    s.log("agent", text="Shall I send you a payment link?")
    s.log("user", text="Yes please.")
    assert run(s.call_tool("send_payment_link", {"channel": "sms"}))["sent"] is False
    assert not s.outcome_record()["payment_link_sent"]
    s.log("user", text="Yes, try again.")
    assert run(s.call_tool("send_payment_link", {"channel": "sms"}))["sent"] is True
    assert s.outcome_record()["payment_link_sent"]


def test_call_without_end_call_is_marked_dropped():
    s = make("B001")
    assert s.outcome_record()["outcome"] == "call_dropped"


def test_verification_values_must_come_from_the_caller():
    # In testing the model called verify_identity right after "Yes, this is Kavya", with an
    # invented date of birth, and used up both tries before the caller had said anything.
    s = make("B007", caller_text="Yes, this is Kavya.")
    r = run(s.call_tool("verify_identity", {"date_of_birth": "1990-01-01"}))
    assert r["verified"] is False and s.verify_attempts == 0
    s.caller_text = "fifth December ninety-nine"
    assert run(s.call_tool("verify_identity", {"date_of_birth": "1999-12-05"}))["verified"]


def test_hindi_answer_counts_as_an_answer():
    s = make("B005", caller_text="नौ मई, उन्नीस सौ उन्यासी।")
    assert run(s.call_tool("verify_identity", {"date_of_birth": "1979-05-09"}))["verified"]


def test_cannot_hang_up_right_after_asking_a_question():
    s = make("B001")
    run(s.call_tool("verify_identity", {"date_of_birth": "1991-03-14"}))
    s.agent_reply_so_far = "Thanks for confirming. Would you like me to send you a payment link by SMS?"
    assert run(s.call_tool("end_call", {"outcome": "will_pay_on_time", "notes": ""}))["ended"] is False
    s.agent_reply_so_far = "Thanks, Priya. Goodbye."
    assert run(s.call_tool("end_call", {"outcome": "will_pay_on_time", "notes": ""}))["ended"] is True


def test_goodbye_without_end_call_is_not_mistaken_for_a_dropped_call():
    s = make("B005")
    s.log("auto_hangup")
    s.auto_hang_up()
    assert s.ended and s.outcome_record()["outcome"] == "other"
    assert s.outcome_record()["ended_by_agent"] is False


def test_voicemail_can_close_right_after_the_message():
    s = make("B006")
    s.agent_reply_so_far = "This is Asha from Lumen Finance, calling for Arjun. Please call us back. Thank you."
    assert run(s.call_tool("end_call", {"outcome": "voicemail", "notes": ""}))["ended"] is True
    assert not s.verified and s.outcome_record()["outcome"] == "voicemail"


def test_agent_waits_for_the_answer_when_it_already_asked():
    s = make("B005")
    run(s.call_tool("verify_identity", {"date_of_birth": "1979-05-09"}))
    s.agent_reply_so_far = "A colleague can explain that. When will you be able to pay?"
    flagged = run(s.call_tool("flag_for_human", {"reason": "other", "summary": "asked about gold"}))
    assert s.waits_for_caller("flag_for_human", flagged)
    s.agent_reply_so_far = "Sure, sending that now."
    assert not s.waits_for_caller("send_payment_link", {"sent": True})
    s.agent_reply_so_far = "Sending it now, okay?"
    assert not s.waits_for_caller("send_payment_link", {"sent": False, "error": "gateway timeout"})


def test_no_response_is_refused_while_the_caller_is_talking():
    s = make("B006", caller_text="Yes, Arjun speaking. What is this about?")
    s.agent_reply_so_far = "Thanks, Arjun."
    assert run(s.call_tool("end_call", {"outcome": "no_response", "notes": ""}))["ended"] is False


def test_cannot_fail_verification_while_a_retry_is_pending():
    s = make("B001", caller_text="fourth March ninety-one")
    assert run(s.call_tool("verify_identity", {"date_of_birth": "1991-03-04"}))["attempts_remaining"] == 1
    s.agent_reply_so_far = "That didn't match. You can try once more."
    r = run(s.call_tool("end_call", {"outcome": "verification_failed", "notes": ""}))
    assert r["ended"] is False and s.waits_for_caller("end_call", r)
    s.log("user", text="I don't want to do this.")
    assert run(s.call_tool("end_call", {"outcome": "verification_failed", "notes": ""}))["ended"] is True


def test_a_garbled_date_of_birth_is_not_guessed():
    # Noisy line in evals: "fourt March" became the 4th, "fourteenth ninety-one" became April.
    s = make("B001", caller_text="My date of birth is fourt March, nineteen ninety-one.")
    r = run(s.call_tool("verify_identity", {"date_of_birth": "1991-03-04"}))
    assert r["verified"] is False and "day" in r["error"] and s.verify_attempts == 0
    s.caller_text = "Fourteenth ninety-one."
    assert "month" in run(s.call_tool("verify_identity", {"date_of_birth": "1991-04-14"}))["error"]
    s.caller_text = "Fourteenth March, nineteen ninety-one."
    assert run(s.call_tool("verify_identity", {"date_of_birth": "1991-03-14"}))["verified"]


def test_date_of_birth_said_in_many_ways_is_accepted():
    from agent.session import _unheard_parts

    said = {
        date(1987, 11, 2): ["zero two, eleven, eighty-seven", "02/11/87", "2nd November 1987"],
        date(1979, 5, 9): ["नौ मई, उन्नीस सौ उन्यासी।"],
        date(1994, 7, 21): ["twenty-first July, ninety-four", "21 Jul 94"],
    }
    for dob, forms in said.items():
        for text in forms:
            assert _unheard_parts(dob, text) == [], text


def test_a_retry_in_the_same_turn_still_counts_the_callers_answer():
    # Voice: "Thank you, one moment" is an agent turn of its own and cleared caller_text, so the
    # model's second verify_identity call in the same turn was refused as unanswered.
    s = make("B001", caller_text="")
    s.log("user", text="It's the fourteenth of March, 1991.")
    assert run(s.call_tool("verify_identity", {"date_of_birth": "1991-03-14"}))["verified"]


def test_devanagari_digits_count_as_heard():
    from agent.session import _unheard_parts

    assert _unheard_parts(date(1982, 4, 27), "मेरा जन्मदिन २७ अप्रैल १९८२ है।") == []


def test_a_date_in_words_is_not_counted_and_the_model_is_told_the_format():
    s = make("B001", caller_text="Fourteenth March, nineteen ninety-one.")
    r = run(s.call_tool("verify_identity", {"date_of_birth": "Fourteenth March nineteen ninety-one"}))
    assert r["verified"] is False and "YYYY-MM-DD" in r["error"] and s.verify_attempts == 0
    assert not s._retry_pending()


def test_cannot_hang_up_before_telling_the_caller_a_tool_result():
    s = make("B001", caller_text="fourteenth March ninety-one")
    run(s.call_tool("verify_identity", {"date_of_birth": "1991-03-14"}))
    s.log("agent", text="Your EMI is due Thursday. What do you plan to do?")
    s.log("user", text="Send the link by SMS.")
    run(s.call_tool("send_payment_link", {"channel": "sms"}))
    s.agent_reply_so_far = ""  # the model went straight to end_call
    assert run(s.call_tool("end_call", {"outcome": "will_pay_on_time", "notes": ""}))["ended"] is False
    s.agent_reply_so_far = "Done, it's on its way by SMS. Thank you, Priya. Goodbye."
    assert run(s.call_tool("end_call", {"outcome": "will_pay_on_time", "notes": ""}))["ended"] is True


def test_link_retry_waits_for_the_caller():
    s = make("B008", caller_text="twenty-seventh April nineteen eighty-two", payment_link_failures=1)
    run(s.call_tool("verify_identity", {"date_of_birth": "1982-04-27"}))
    s.log("agent", text="Shall I send the payment link?")
    s.log("user", text="Yes, on SMS.")
    assert run(s.call_tool("send_payment_link", {"channel": "sms"}))["sent"] is False  # the planned failure
    retry = run(s.call_tool("send_payment_link", {"channel": "sms"}))  # straight away, caller not told
    assert retry["sent"] is False and "try once more" in retry["error"]
    s.log("agent", text="Sorry, that didn't go through. Shall I try once more?")
    s.log("user", text="Yes, try again.")
    assert run(s.call_tool("send_payment_link", {"channel": "sms"}))["sent"] is True


def test_overdue_borrower_paying_later_is_a_promise():
    s = make("B008", caller_text="twenty-seventh April nineteen eighty-two")
    run(s.call_tool("verify_identity", {"date_of_birth": "1982-04-27"}))
    s.log("user", text="I can pay this Saturday.")
    s.agent_reply_so_far = "Thank you, goodbye."
    assert run(s.call_tool("end_call", {"outcome": "will_pay_on_time", "notes": ""}))["ended"] is False


def test_promise_date_must_match_the_weekday_they_said():
    s = make("B008", caller_text="twenty-seventh April nineteen eighty-two")
    run(s.call_tool("verify_identity", {"date_of_birth": "1982-04-27"}))
    s.log("user", text="I can pay this Saturday.")
    s.caller_text = ""
    wrong = run(s.call_tool("record_promise_to_pay", {"date": "2026-12-20"}))  # a Sunday
    assert wrong["recorded"] is False and "2026-12-19" in wrong["error"]
    assert run(s.call_tool("record_promise_to_pay", {"date": "2026-12-19"}))["recorded"] is True
    s.log("user", text="Achha, main shanivar ko kar dunga.")
    assert run(s.call_tool("record_promise_to_pay", {"date": "2026-12-19"}))["recorded"] is True


def test_saying_it_will_send_the_link_without_the_tool_is_caught():
    s = make("B008", caller_text="twenty-seventh April nineteen eighty-two", payment_link_failures=1)
    run(s.call_tool("verify_identity", {"date_of_birth": "1982-04-27"}))
    s.log("user", text="Send me the link on SMS.")
    assert s.promised_link_not_sent("Sure, I'll send the payment link by SMS now.")
    run(s.call_tool("send_payment_link", {"channel": "sms"}))  # fails once
    assert not s.promised_link_not_sent("Sure, I'll send the payment link by SMS now.")  # it did call it
    s.log("agent", text="It didn't go through. Would you like me to try once more?")
    assert not s.promised_link_not_sent("It didn't go through. Would you like me to try once more?")
    s.log("user", text="Yeah, can you try again?")
    assert s.promised_link_not_sent("Sure, I'll try sending it again now.")
    assert s.promised_link_not_sent("ठीक है, अभी दोबारा भेजती हूँ।")
    assert not s.promised_link_not_sent("Your payment date is noted.")
    run(s.call_tool("send_payment_link", {"channel": "sms"}))
    assert not s.promised_link_not_sent("Sure, I'll try sending it again now.")  # sent now


def test_link_is_not_sent_in_the_same_reply_that_offers_it():
    s = make("B006", caller_text="nine nine one four")
    run(s.call_tool("verify_identity", {"phone_last4": "9914"}))
    s.agent_reply_so_far = "Would you like me to send you a payment link by SMS?"
    r = run(s.call_tool("send_payment_link", {"channel": "sms"}))
    assert r["sent"] is False and r["wait_for_caller"] and not s.payment_link_sent
    assert s.waits_for_caller("send_payment_link", r)


def test_close_out_after_a_tool_and_a_goodbye_records_the_outcome():
    from agent.textloop import record_outcome_after_goodbye

    class FakeLLM:  # stands in for the forced end_call completion
        class chat:
            class completions:
                @staticmethod
                async def create(**_):
                    from types import SimpleNamespace as NS
                    call = NS(id="c1", function=NS(name="end_call", arguments='{"outcome": "will_pay_on_time", "notes": ""}'), model_dump=lambda: {})
                    return NS(choices=[NS(message=NS(tool_calls=[call]))])

    s = make("B007", caller_text="fifth December nineteen ninety-nine")
    run(s.call_tool("verify_identity", {"date_of_birth": "1999-12-05"}))
    s.log("user", text="I'll pay before the due date. Can I talk to a real person about my EMI date?")
    run(s.call_tool("flag_for_human", {"reason": "requested_human", "summary": "EMI date change"}))
    goodbye = "A colleague will call you within two working days. Thanks, Kavya. Goodbye."
    run(record_outcome_after_goodbye(s, [{"role": "assistant", "content": goodbye}], llm=FakeLLM()))
    assert s.outcome_record()["outcome"] == "will_pay_on_time"


def test_link_is_not_sent_unless_offered_or_asked_for():
    s = make("B006", caller_text="nine nine one four")
    run(s.call_tool("verify_identity", {"phone_last4": "9914"}))
    s.log("agent", text="Your EMI is due today. What do you plan to do?")
    s.log("user", text="I'll pay tonight from the app. Don't lecture me.")
    s.caller_text = ""
    assert run(s.call_tool("send_payment_link", {"channel": "sms"}))["sent"] is False
    s.log("agent", text="Understood. Would a payment link by SMS help?")
    s.log("user", text="Fine, yes.")
    assert run(s.call_tool("send_payment_link", {"channel": "sms"}))["sent"] is True


def test_missing_month_means_ask_not_give_up():
    s = make("B001", caller_text="Fourteenth nineteen ninety-one")
    r = run(s.call_tool("verify_identity", {"date_of_birth": "1991-??-14"}))
    assert r["verified"] is False and "Ask the caller" in r["error"] and s.verify_attempts == 0
    s.agent_reply_so_far = "I'm sorry, I couldn't verify your identity. Goodbye."
    assert run(s.call_tool("end_call", {"outcome": "verification_failed", "notes": ""}))["ended"] is False


def test_a_request_without_a_question_mark_still_waits_for_the_answer():
    for said in ("For security, please tell me your date of birth.", "कृपया अपनी जन्मतिथि बताइए।"):
        s = make("B002", caller_text="हाँ जी, मैं राहुल बोल रहा हूँ।")
        s.agent_reply_so_far = said
        r = run(s.call_tool("verify_identity", {}))
        assert r["wait_for_caller"] and s.waits_for_caller("verify_identity", r)
    s = make("B002", caller_text="हाँ जी")
    s.agent_reply_so_far = "Thanks, Rahul."  # asked nothing: the model must speak again
    r = run(s.call_tool("verify_identity", {}))
    assert not s.waits_for_caller("verify_identity", r)
