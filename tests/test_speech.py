from datetime import date

from agent.speech import date_en, date_hi, normalize_for_tts, number_en, rupees_en, rupees_hi

TODAY = date(2026, 12, 14)  # a Monday


def test_indian_numbering_in_english():
    assert rupees_en(12500) == "twelve thousand five hundred rupees"
    assert rupees_en(2999) == "two thousand nine hundred and ninety-nine rupees"
    assert number_en(138900) == "one lakh thirty-eight thousand nine hundred"
    assert number_en(2_50_00_000) == "two crore fifty lakh"


def test_hindi_amounts():
    assert rupees_hi(12500) == "बारह हज़ार पाँच सौ रुपये"
    assert rupees_hi(4250) == "चार हज़ार दो सौ पचास रुपये"
    assert rupees_hi(15600) == "पंद्रह हज़ार छह सौ रुपये"


def test_dates_relative_to_today():
    assert date_en(date(2026, 12, 14), TODAY) == "today"
    assert date_en(date(2026, 12, 15), TODAY) == "tomorrow, the fifteenth"
    assert date_en(date(2026, 12, 18), TODAY) == "this Friday, the eighteenth"
    assert date_en(date(2026, 12, 22), TODAY) == "next Tuesday, the twenty-second"
    assert date_en(date(2026, 12, 2), TODAY) == "the second"
    assert date_en(date(2027, 1, 5), TODAY) == "the fifth of January"
    assert date_hi(date(2026, 12, 18), TODAY) == "शुक्रवार, अठारह दिसंबर"


def test_tts_safety_net():
    assert normalize_for_tts("Your EMI is ₹12,500.", TODAY) == "Your EMI is twelve thousand five hundred rupees."
    assert normalize_for_tts("Rs. 4250 due 2026-12-18", TODAY) == "four thousand two hundred and fifty rupees due this Friday, the eighteenth"
    assert normalize_for_tts("आपकी EMI ₹4,250 है", TODAY) == "आपकी EMI चार हज़ार दो सौ पचास रुपये है"
    assert normalize_for_tts("No digits here.", TODAY) == "No digits here."
