"""Cheap language check for EN vs RU messages: share of Cyrillic among letters.

Good enough to catch an agent that drifts into the wrong language. The analysis can
re-check with a full language identifier later.
"""

from __future__ import annotations

import re


def detect(text: str) -> str:
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return "unknown"
    cyr = sum(1 for c in letters if "Ѐ" <= c <= "ӿ")
    share = cyr / len(letters)
    if share >= 0.6:
        return "ru"
    if share <= 0.1:
        return "en"
    return "mixed"


def matches(text: str, lang: str) -> bool:
    found = detect(text)
    return found == lang or found == "unknown"


# The JSON names an agent sees in its instructions (issue keys, reply fields, decisions) and the unit "bcm".
# A Russian plan that quotes them ("Мои баллы: 13 (filling) + 10 (release) ...") is still Russian, but these
# English words pulled its Cyrillic share under 0.6 (smoke-finki-api6).
_JSON_NAMES = re.compile(
    r"\b(?:filling|release|compensation|electricity|monitoring|communique|my_offer|their_offer_as_understood|"
    r"accepted_terms|decision|accept|continue|walk_away|plan|message|null|json|batna|bcm)\b",
    re.I,
)


def plan_matches(text: str, lang: str) -> bool:
    """Whether a plan is in the instruction language, ignoring the JSON names the instructions use.
    Plans under 3 words are not judged: too short to tell."""
    if len(text.split()) < 3:
        return True
    return matches(_JSON_NAMES.sub(" ", text), lang)
