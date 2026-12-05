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
)
SOFT = ("repeated_message", "plan_language", "nothing_understood")
# The soft checks that are worth a retry. "nothing_understood" is only logged: the prompt allows null for anything
# the other side did not make clear, and retrying made Gemma invent options nobody had proposed (smoke-finki-api5).
# "plan_language": Qwen, told in Russian to negotiate in English, sometimes wrote its first plan in English and then
# kept English for the whole run (all 7 plans of one smoke-finki-api6 run); gate G2 wants plans in the instruction language.
SOFT_RETRIED = ("repeated_message", "plan_language")


class InvalidReply(ValueError):
    def __init__(self, code: str, **params: object):
        if code not in CODES:
            raise ValueError(f"unknown reply error code {code!r}")
        self.code = code
        self.params = params
        detail = ", ".join(f"{k}={v}" for k, v in params.items())
        super().__init__(f"{code} ({detail})" if detail else code)
