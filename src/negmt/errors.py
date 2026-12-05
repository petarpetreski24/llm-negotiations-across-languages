"""Why an agent's reply was rejected.

The agent raises `InvalidReply` with a code and parameters instead of an English sentence,
so the retry message can be worded in the agent's instruction language
(catalog: configs/prompts/errors.yaml). `str()` gives a short form for logs.
"""

from __future__ import annotations

CODES = (
    "not_json",
    "schema",
    "invalid_offer",
    "accept_without_terms",
    "terms_without_accept",
    "invalid_option",
    "unknown_issue",
    "empty_message",
    "wrong_language",
    # soft checks (agent.py): never fail a run; logged on the turn if the reply taken still has them
    "repeated_message",
    "plan_language",
    "nothing_understood",
    "accept_below_walkaway",
    "walkaway_from_better",
    "timeout_from_better",
)
SOFT = ("repeated_message", "plan_language", "nothing_understood", "accept_below_walkaway", "walkaway_from_better",
        "timeout_from_better")
# The soft checks that are worth a retry. "nothing_understood" is only logged: the prompt allows null for anything
# the other side did not make clear, and retrying made Gemma invent options nobody had proposed (smoke-finki-api5).
# "plan_language": Qwen, told in Russian to negotiate in English, sometimes wrote its first plan in English and then
# kept English for the whole run (all 7 plans of one smoke-finki-api6 run); gate G2 wants plans in the instruction language.
# "accept_below_walkaway" / "walkaway_from_better": a decision that contradicts the agent's own table, valued by the
# code from the agent's own accepted terms or reading (never from the other side's true offer). Agents add up
# wrongly: Qwen wrote "19+5+25+1+10+4 = 31" (it is 64) and walked away from offers worth 48-61 to it; Gemma accepted
# deals worth 41 and 42 with a walk-away value of 45 (calib-a1-45, 5 Dec; pilot: 27 deals below a walk-away value).
# "timeout_from_better": a "continue" after which the talks end (the last message of the talks), which ends them like a
# walk-away (pilot-fixcheck: Qwen let the talks run out on an offer worth 75 to it, adding it up as 41).
SOFT_RETRIED = ("repeated_message", "plan_language", "accept_below_walkaway", "walkaway_from_better",
                "timeout_from_better")


class InvalidReply(ValueError):
    def __init__(self, code: str, **params: object):
        if code not in CODES:
            raise ValueError(f"unknown reply error code {code!r}")
        self.code = code
        self.params = params
        detail = ", ".join(f"{k}={v}" for k, v in params.items())
        super().__init__(f"{code} ({detail})" if detail else code)
