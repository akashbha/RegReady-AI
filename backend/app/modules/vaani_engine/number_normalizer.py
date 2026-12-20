"""Deterministic Indian-language & code-mixed number, currency, date, and negation normalizer."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel

_DIGIT_TRANSLATION = str.maketrans(
    "०१२३४५६७८९೦೧೨೩೪೫೬೭೮೯",
    "01234567890123456789",
)

_APPROXIMATE_RE = re.compile(
    r"(?:\b(?:around|approx|approximately|roughly|nearly|about|maybe|lagbhag|karib|qareeb|sumaru|andaaju)\b|लगभग|करीब|ಸುಮಾರು|ಅಂದಾಜು)",
    re.IGNORECASE,
)
_RANGE_RE = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:-|to|se|athava|or)\s*\d+(?:\.\d+)?\b",
    re.IGNORECASE,
)
_EXPLICIT_NEGATIVE_RE = re.compile(
    r"(?:\b(?:no|none|never|not|false|dont|don't|nahi|nahin|illa|illai|illave|illari)\b|नहीं|नही|नाही|ಇಲ್ಲ|ಬಳಸುವುದಿಲ್ಲ)",
    re.IGNORECASE,
)
_POSITIVE_RE = re.compile(
    r"(?:\b(?:yes|yeah|yep|true|ha|haan|houdu|howdu|avunu|aama)\b|हाँ|हां|जी हाँ|ಹೌದು)",
    re.IGNORECASE,
)

# English, Hindi (romanized + Devanagari), and Kannada (romanized + Kannada) number words
_ONES: dict[str, int] = {
    "zero": 0,
    "shunya": 0,
    "sonne": 0,
    "one": 1,
    "ek": 1,
    "ondu": 1,
    "एक": 1,
    "ಒಂದು": 1,
    "two": 2,
    "do": 2,
    "eradu": 2,
    "दो": 2,
    "ಎರಡು": 2,
    "three": 3,
    "teen": 3,
    "tin": 3,
    "mooru": 3,
    "muru": 3,
    "तीन": 3,
    "ಮೂರು": 3,
    "four": 4,
    "char": 4,
    "chaar": 4,
    "naalku": 4,
    "nalku": 4,
    "चार": 4,
    "ನಾಲ್ಕು": 4,
    "five": 5,
    "paanch": 5,
    "panch": 5,
    "aidu": 5,
    "पांच": 5,
    "पाँच": 5,
    "ಐದು": 5,
    "six": 6,
    "chhah": 6,
    "che": 6,
    "chhe": 6,
    "aaru": 6,
    "aru": 6,
    "छह": 6,
    "ಆರು": 6,
    "seven": 7,
    "saat": 7,
    "elu": 7,
    "yelu": 7,
    "सात": 7,
    "ಏಳು": 7,
    "eight": 8,
    "aath": 8,
    "entu": 8,
    "yentu": 8,
    "आठ": 8,
    "ಎಂಟು": 8,
    "nine": 9,
    "nau": 9,
    "ombattu": 9,
    "नौ": 9,
    "ಒಂಬತ್ತು": 9,
    "ten": 10,
    "das": 10,
    "hattu": 10,
    "दस": 10,
    "ಹತ್ತು": 10,
    "eleven": 11,
    "gyarah": 11,
    "hannondu": 11,
    "ग्यारह": 11,
    "ಹನ್ನೊಂದು": 11,
    "twelve": 12,
    "barah": 12,
    "hanneradu": 12,
    "बारह": 12,
    "ಹನ್ನೆರಡು": 12,
    "thirteen": 13,
    "terah": 13,
    "hadimooru": 13,
    "तेरह": 13,
    "ಹದಿಮೂರು": 13,
    "fourteen": 14,
    "chaudah": 14,
    "hadinalku": 14,
    "चौदह": 14,
    "ಹದಿನಾಲ್ಕು": 14,
    "fifteen": 15,
    "pandrah": 15,
    "hadinaidu": 15,
    "पंद्रह": 15,
    "पन्द्रह": 15,
    "ಹದಿನೈದು": 15,
    "sixteen": 16,
    "solah": 16,
    "hadinaru": 16,
    "सोलह": 16,
    "ಹದಿನಾರು": 16,
    "seventeen": 17,
    "satrah": 17,
    "hadinelu": 17,
    "सत्रह": 17,
    "ಹದಿನೇಳು": 17,
    "eighteen": 18,
    "atharah": 18,
    "hadinentu": 18,
    "अठारह": 18,
    "ಹದಿನೆಂಟು": 18,
    "nineteen": 19,
    "unnis": 19,
    "hattombattu": 19,
    "उन्नीस": 19,
    "ಹತ್ತೊಂಬತ್ತು": 19,
}

_TENS: dict[str, int] = {
    "twenty": 20,
    "bees": 20,
    "ippattu": 20,
    "ipattu": 20,
    "बीस": 20,
    "ಇಪ್ಪತ್ತು": 20,
    "thirty": 30,
    "tees": 30,
    "muvattu": 30,
    "moovattu": 30,
    "तीस": 30,
    "ಮೂವತ್ತು": 30,
    "forty": 40,
    "chalis": 40,
    "chaalis": 40,
    "nalavattu": 40,
    "nalvattu": 40,
    "चालीस": 40,
    "ನಲವತ್ತು": 40,
    "fifty": 50,
    "pachas": 50,
    "pachaas": 50,
    "aivattu": 50,
    "पचास": 50,
    "ಐವತ್ತು": 50,
    "sixty": 60,
    "saath": 60,
    "aravattu": 60,
    "साठ": 60,
    "ಅರವತ್ತು": 60,
    "seventy": 70,
    "sattar": 70,
    "eppattu": 70,
    "सत्तर": 70,
    "ಎಪ್ಪತ್ತು": 70,
    "eighty": 80,
    "assi": 80,
    "embattu": 80,
    "अस्सी": 80,
    "ಎಂಬತ್ತು": 80,
    "ninety": 90,
    "nabbe": 90,
    "tombattu": 90,
    "नब्बे": 90,
    "ತೊಂಬತ್ತು": 90,
}

# Precomposed Hindi / Kannada compound tokens (21-99 common business figures)
_COMPOUND_WORDS: dict[str, int] = {
    "pachchis": 25,
    "pachees": 25,
    "पच्चीस": 25,
    "ippattaidu": 25,
    "ಇಪ್ಪತ್ತೈದು": 25,
    "chhattis": 36,
    "छत्तीस": 36,
    "adatis": 38,
    "अड़तीस": 38,
    "ಮೂವತ್ತೆಂಟು": 38,
    "bayalis": 42,
    "bayaalis": 42,
    "बयालीस": 42,
    "ನಲವತ್ತೆರಡು": 42,
    "painthalis": 45,
    "पैंतालीस": 45,
    "pachpan": 55,
    "पचपन": 55,
    "pachhattar": 75,
    "पचहत्तर": 75,
    "eppattaidu": 75,
    "ಎಪ್ಪತ್ತೈದು": 75,
    "asi": 80,
    "pachasi": 85,
    "पचासी": 85,
    "ಎಂಬತ್ತೈದು": 85,
}

_SCALES: dict[str, Decimal] = {
    "hundred": Decimal("100"),
    "sau": Decimal("100"),
    "nooru": Decimal("100"),
    "सौ": Decimal("100"),
    "ನೂರು": Decimal("100"),
    "thousand": Decimal("1000"),
    "hazaar": Decimal("1000"),
    "hazar": Decimal("1000"),
    "saavira": Decimal("1000"),
    "savira": Decimal("1000"),
    "हजार": Decimal("1000"),
    "ಹಜಾರ್": Decimal("1000"),
    "ಸಾವಿರ": Decimal("1000"),
    "lakh": Decimal("100000"),
    "lakhs": Decimal("100000"),
    "lac": Decimal("100000"),
    "lacs": Decimal("100000"),
    "laakh": Decimal("100000"),
    "laksha": Decimal("100000"),
    "लाख": Decimal("100000"),
    "ಲಕ್ಷ": Decimal("100000"),
    "million": Decimal("1000000"),
    "millions": Decimal("1000000"),
    "crore": Decimal("10000000"),
    "crores": Decimal("10000000"),
    "karod": Decimal("10000000"),
    "koti": Decimal("10000000"),
    "करोड़": Decimal("10000000"),
    "ಕೋಟಿ": Decimal("10000000"),
}

_FRACTION_WORDS: dict[str, Decimal] = {
    "dedh": Decimal("1.5"),
    "dhai": Decimal("2.5"),
    "aadha": Decimal("0.5"),
    "ardha": Decimal("0.5"),
}


class NormalizedQuantityResult(BaseModel):
    """Deterministic result from parsing spoken Indian/English quantities."""

    raw_text: str
    normalized_decimal: str | None = None
    normalized_integer: int | None = None
    minor_units_paise: int | None = None
    is_approximate: bool = False
    is_ambiguous: bool = False
    clarification_reason: str | None = None
    recognized_tokens: list[str] = []


def normalize_indic_digits(text: str) -> str:
    """Convert Devanagari and Kannada digits to ASCII digits."""
    return text.translate(_DIGIT_TRANSLATION)


def _tokenize_quantity_expression(text: str) -> list[str]:
    ascii_text = normalize_indic_digits(text)
    cleaned = ascii_text.replace("₹", " ").replace("Rs.", " ").replace("rs.", " ")
    cleaned = cleaned.replace(",", "")
    # Split hyphenated words like "forty-two" or "eppattaidu-laksha"
    cleaned = re.sub(r"[-/]", " ", cleaned)
    # Separate number+unit like "42lakh" -> "42 lakh"
    cleaned = re.sub(r"(\d+(?:\.\d+)?)([a-zA-Z\u0900-\u097f\u0c80-\u0cff]+)", r"\1 \2", cleaned)
    raw_tokens = re.findall(r"\d+(?:\.\d+)?|[a-zA-Z\u0900-\u097f\u0c80-\u0cff]+", cleaned)
    return [tok.lower() for tok in raw_tokens]


def parse_indian_quantity(text: str) -> NormalizedQuantityResult:
    """Parse English, Hindi, Kannada, or code-mixed Indian numbers deterministically."""
    ascii_text = normalize_indic_digits(text).strip()
    if not ascii_text:
        return NormalizedQuantityResult(
            raw_text=text,
            is_ambiguous=True,
            clarification_reason="Empty quantity expression.",
        )

    is_approx = bool(_APPROXIMATE_RE.search(ascii_text))
    is_range = bool(_RANGE_RE.search(ascii_text))
    if is_range:
        return NormalizedQuantityResult(
            raw_text=text,
            is_approximate=True,
            is_ambiguous=True,
            clarification_reason=("Range expression detected; please confirm one exact number."),
        )

    tokens = _tokenize_quantity_expression(ascii_text)
    if not tokens:
        return NormalizedQuantityResult(
            raw_text=text,
            is_approximate=is_approx,
            is_ambiguous=True,
            clarification_reason="No numeric tokens found in quantity expression.",
        )

    total = Decimal("0")
    current = Decimal("0")
    recognized: list[str] = []
    saw_numeric = False
    saw_half_suffix = False

    # Support Kannada joined tens+ones like "nalavatteradu" -> 42 or Hindi/Kannada compound
    for tok in tokens:
        if tok in {
            "and",
            "rupees",
            "rupee",
            "inr",
            "rs",
            "employees",
            "workers",
            "staff",
            "people",
            "janaru",
            "log",
        }:
            continue
        if tok in {"half", "sade", "sadhe"}:
            saw_half_suffix = True
            recognized.append(tok)
            continue

        # Direct numeric literal
        if re.fullmatch(r"\d+(?:\.\d+)?", tok):
            try:
                val = Decimal(tok)
            except InvalidOperation:
                continue
            current += val
            saw_numeric = True
            recognized.append(tok)
            continue

        if tok in _FRACTION_WORDS:
            current += _FRACTION_WORDS[tok]
            saw_numeric = True
            recognized.append(tok)
            continue

        if tok in _ONES:
            current += Decimal(_ONES[tok])
            saw_numeric = True
            recognized.append(tok)
            continue

        if tok in _TENS:
            current += Decimal(_TENS[tok])
            saw_numeric = True
            recognized.append(tok)
            continue

        if tok in _COMPOUND_WORDS:
            current += Decimal(_COMPOUND_WORDS[tok])
            saw_numeric = True
            recognized.append(tok)
            continue

        if tok in _SCALES:
            scale = _SCALES[tok]
            if saw_half_suffix and current > Decimal("0"):
                current += Decimal("0.5")
                saw_half_suffix = False
            if current == Decimal("0"):
                current = Decimal("1")
            if scale == Decimal("100"):
                current *= scale
            else:
                total += current * scale
                current = Decimal("0")
            saw_numeric = True
            recognized.append(tok)
            continue

    if not saw_numeric:
        return NormalizedQuantityResult(
            raw_text=text,
            is_approximate=is_approx,
            is_ambiguous=True,
            clarification_reason=f"Could not deterministically parse numeric value from {text!r}.",
            recognized_tokens=recognized,
        )

    if saw_half_suffix:
        current += Decimal("0.5")
    final_dec = (total + current).quantize(Decimal("0.01"))
    paise = int((final_dec * 100).to_integral_exact())
    int_val = int(final_dec) if final_dec == final_dec.to_integral_value() else None

    clarify = None
    if is_approx:
        clarify = (
            f"Approximate phrasing detected in {text!r}; parsed candidate {final_dec} "
            "requires exact confirmation."
        )

    return NormalizedQuantityResult(
        raw_text=text,
        normalized_decimal=str(final_dec),
        normalized_integer=int_val,
        minor_units_paise=paise,
        is_approximate=is_approx,
        is_ambiguous=is_approx,
        clarification_reason=clarify,
        recognized_tokens=recognized,
    )


def parse_spoken_boolean(text: str) -> tuple[bool | None, bool]:
    """Return ``(parsed_bool_or_none, is_explicit_negative)`` from multilingual cues."""
    lowered = text.strip().lower()
    if _EXPLICIT_NEGATIVE_RE.search(lowered):
        return False, True
    if _POSITIVE_RE.search(lowered):
        return True, False
    return None, False


def parse_spoken_date(text: str) -> str | None:
    """Normalize ISO, DD/MM/YYYY, or spoken EN/HI/KN dates inside text to YYYY-MM-DD."""
    cleaned = normalize_indic_digits(text).strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", cleaned):
        try:
            return date.fromisoformat(cleaned).isoformat()
        except ValueError:
            return None

    m_iso_inline = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", cleaned)
    if m_iso_inline:
        try:
            return date.fromisoformat(m_iso_inline.group(1)).isoformat()
        except ValueError:
            return None

    m_dmy = re.search(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b", cleaned)
    if m_dmy:
        day_s, month_s, year_s = m_dmy.groups()
        try:
            return date(int(year_s), int(month_s), int(day_s)).isoformat()
        except ValueError:
            return None

    months = {
        "january": 1, "jan": 1, "जनवरी": 1, "ಜನವರಿ": 1,
        "february": 2, "feb": 2, "फरवरी": 2, "ಫೆಬ್ರವರಿ": 2,
        "march": 3, "mar": 3, "मार्च": 3, "ಮಾರ್ಚ್": 3,
        "april": 4, "apr": 4, "अप्रैल": 4, "ಏಪ್ರಿಲ್": 4,
        "may": 5, "मई": 5, "ಮೇ": 5,
        "june": 6, "jun": 6, "जून": 6, "ಜೂನ್": 6,
        "july": 7, "jul": 7, "जुलाई": 7, "ಜುಲೈ": 7,
        "august": 8, "aug": 8, "अगस्त": 8, "ಆಗಸ್ಟ್": 8,
        "september": 9, "sep": 9, "sept": 9, "सितंबर": 9, "ಸೆಪ್ಟೆಂಬರ್": 9,
        "october": 10, "oct": 10, "अक्टूबर": 10, "ಅಕ್ಟೋಬರ್": 10,
        "november": 11, "nov": 11, "नवंबर": 11, "ನವೆಂಬರ್": 11,
        "december": 12, "dec": 12, "दिसंबर": 12, "ಡಿಸೆಂಬರ್": 12,
    }
    # Match last spoken date so mid-sentence date corrections resolve to corrected date
    matches = list(
        re.finditer(
            r"(\d{1,2})(?:st|nd|rd|th)?\s+([^\s\d.,;!?]+)\s+(\d{4})",
            cleaned,
        )
    )
    for m_spoken in reversed(matches):
        day_s, mon_s, year_s = m_spoken.groups()
        mon = months.get(mon_s.lower())
        if mon:
            try:
                return date(int(year_s), mon, int(day_s)).isoformat()
            except ValueError:
                return None
    return None
