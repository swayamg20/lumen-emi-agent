"""Turn amounts and dates into the words a person would say on the phone.

The LLM never sees "12500" or "2026-12-17" for anything it has to read out. Tool results carry
ready-made spoken forms ("twelve thousand five hundred rupees", "this Wednesday, the seventeenth"),
so the voice says them the way a person would. `normalize_for_tts` is a safety net for anything
that still slips through as digits.
"""

from __future__ import annotations

import re
from datetime import date

# ---------------------------------------------------------------- English

_ONES = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen"
).split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def _en_below_100(n: int) -> str:
    if n < 20:
        return _ONES[n]
    tens, ones = divmod(n, 10)
    return _TENS[tens] + (f"-{_ONES[ones]}" if ones else "")


def number_en(n: int) -> str:
    """Indian-system English words: 138900 -> 'one lakh thirty-eight thousand nine hundred'."""
    if n == 0:
        return "zero"
    parts = []
    crore, n = divmod(n, 10_000_000)
    lakh, n = divmod(n, 100_000)
    thousand, n = divmod(n, 1000)
    if crore:
        parts.append(f"{number_en(crore)} crore")
    if lakh:
        parts.append(f"{_en_below_100(lakh)} lakh")
    if thousand:
        parts.append(f"{_en_below_100(thousand)} thousand")
    if n:
        hundreds, rest = divmod(n, 100)
        if hundreds:
            parts.append(f"{_ONES[hundreds]} hundred")
        if rest:
            # "two thousand nine hundred and ninety-nine", as people say it in India and the UK
            parts.append(("and " if parts else "") + _en_below_100(rest))
    return " ".join(parts)


def rupees_en(amount: int) -> str:
    return f"{number_en(amount)} rupee" + ("" if amount == 1 else "s")


_ORDINAL_SPECIAL = {
    1: "first", 2: "second", 3: "third", 5: "fifth", 8: "eighth", 9: "ninth", 12: "twelfth",
    20: "twentieth", 30: "thirtieth",
}


def ordinal_en(n: int) -> str:
    if n in _ORDINAL_SPECIAL:
        return _ORDINAL_SPECIAL[n]
    if n < 20:
        return _ONES[n] + "th"
    tens, ones = divmod(n, 10)
    if ones == 0:
        return _TENS[tens][:-1] + "ieth"
    return f"{_TENS[tens]}-{ordinal_en(ones)}"


_MONTHS_EN = [
    "January", "February", "March", "April", "May", "June", "July", "August", "September",
    "October", "November", "December",
]
_WEEKDAYS_EN = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def date_en(d: date, today: date) -> str:
    """How a person names a date relative to today: 'tomorrow', 'this Friday, the nineteenth'."""
    delta = (d - today).days
    day = f"the {ordinal_en(d.day)}"
    if delta == 0:
        return "today"
    if delta == 1:
        return f"tomorrow, {day}"
    if delta == -1:
        return f"yesterday, {day}"
    if 2 <= delta <= 6:
        return f"this {_WEEKDAYS_EN[d.weekday()]}, {day}"
    if 7 <= delta <= 13:
        return f"next {_WEEKDAYS_EN[d.weekday()]}, {day}"
    if d.month == today.month and d.year == today.year:
        return day
    return f"{day} of {_MONTHS_EN[d.month - 1]}"


def days_en(n: int) -> str:
    return "one day" if n == 1 else f"{number_en(n)} days"


# ---------------------------------------------------------------- Hindi

_HI_0_99 = (
    "शून्य एक दो तीन चार पाँच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस "
    "बीस इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस तीस इकतीस बत्तीस तैंतीस चौंतीस "
    "पैंतीस छत्तीस सैंतीस अड़तीस उनतालीस चालीस इकतालीस बयालीस तैंतालीस चवालीस पैंतालीस छियालीस "
    "सैंतालीस अड़तालीस उनचास पचास इक्यावन बावन तिरेपन चौवन पचपन छप्पन सत्तावन अट्ठावन उनसठ साठ "
    "इकसठ बासठ तिरेसठ चौंसठ पैंसठ छियासठ सड़सठ अड़सठ उनहत्तर सत्तर इकहत्तर बहत्तर तिहत्तर चौहत्तर "
    "पचहत्तर छिहत्तर सतहत्तर अठहत्तर उन्यासी अस्सी इक्यासी बयासी तिरासी चौरासी पचासी छियासी "
    "सत्तासी अट्ठासी नवासी नब्बे इक्यानवे बानवे तिरानवे चौरानवे पचानवे छियानवे सत्तानवे अट्ठानवे "
    "निन्यानवे"
).split()
assert len(_HI_0_99) == 100


def number_hi(n: int) -> str:
    if n < 100:
        return _HI_0_99[n]
    parts = []
    crore, n = divmod(n, 10_000_000)
    lakh, n = divmod(n, 100_000)
    thousand, n = divmod(n, 1000)
    hundred, n = divmod(n, 100)
    if crore:
        parts.append(f"{number_hi(crore)} करोड़")
    if lakh:
        parts.append(f"{_HI_0_99[lakh]} लाख")
    if thousand:
        parts.append(f"{_HI_0_99[thousand]} हज़ार")
    if hundred:
        parts.append(f"{_HI_0_99[hundred]} सौ")
    if n:
        parts.append(_HI_0_99[n])
    return " ".join(parts)


def rupees_hi(amount: int) -> str:
    return f"{number_hi(amount)} रुपये"


_MONTHS_HI = [
    "जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर",
    "नवंबर", "दिसंबर",
]
_WEEKDAYS_HI = ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"]


def date_hi(d: date, today: date) -> str:
    delta = (d - today).days
    base = f"{_HI_0_99[d.day]} {_MONTHS_HI[d.month - 1]}"
    if delta == 0:
        return "आज"
    if delta == 1:
        return f"कल, {base}"
    if delta == -1:
        return f"कल, {base}"
    if -6 <= delta <= 13:
        return f"{_WEEKDAYS_HI[d.weekday()]}, {base}"
    return base


def days_hi(n: int) -> str:
    return f"{number_hi(n)} दिन"


# ---------------------------------------------------------------- TTS safety net

_DEVANAGARI = re.compile(r"[ऀ-ॿ]")
_AMOUNT = re.compile(r"(?:₹|\bRs\.?|\bINR)\s*([\d,]+)(?:\.\d+)?(?:\s*(?:rupees|रुपये))?", re.I)
_PLAIN_NUMBER = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{2,3})+|\d+)(?![\w.]|\.\d)")
_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")


def normalize_for_tts(text: str, today: date | None = None) -> str:
    """Rewrite stray digits, currency symbols and ISO dates into words.

    The prompt already asks for spoken forms; this catches the cases where the model slips.
    """
    hindi = bool(_DEVANAGARI.search(text))

    def amount(m: re.Match) -> str:
        n = int(m.group(1).replace(",", ""))
        return rupees_hi(n) if hindi else rupees_en(n)

    def iso(m: re.Match) -> str:
        try:
            d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return m.group(0)
        ref = today or d
        return date_hi(d, ref) if hindi else date_en(d, ref)

    def plain(m: re.Match) -> str:
        n = int(m.group(1).replace(",", ""))
        if n > 10_000_000_000:
            return m.group(0)
        return number_hi(n) if hindi else number_en(n)

    text = _ISO_DATE.sub(iso, text)
    text = _AMOUNT.sub(amount, text)
    text = _PLAIN_NUMBER.sub(plain, text)
    return text


def digits_spoken(digits: str) -> str:
    """'4821' -> 'four eight two one' (how people read out phone digits)."""
    return " ".join(_ONES[int(c)] for c in digits if c.isdigit())
