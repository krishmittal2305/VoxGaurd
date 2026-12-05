"""Conservative, role-aware signals used by the declarative rules."""
from __future__ import annotations

import re
import unicodedata

_QUOTED = re.compile(r'"[^"\n]*"|“[^”\n]*”|‘[^’\n]*’|(?<!\w)\'[^\'\n]*\'(?!\w)')
_CLAUSE = re.compile(
    r"[.;!?\n]|\b(?:but|however|instead|then)\b|"
    r"(?<!said)(?<!asked)(?<!reads)(?<!example),\s*(?:and\s+)?"
    r"(?=(?:please|never|do not|tell|send|share|give|read|what)\b)"
)
_REPORT = re.compile(
    r"\b(?:example|quoted?|scammer (?:said|asked)|fraudster (?:said|asked)|"
    r"(?:never|did not|didn't) (?:say|said|ask|asked|claim)|"
    r"(?:never|won't|will not|do not|don't|should not|shouldn't|must not|cannot|can't|not to) "
    r"(?:ever )?(?:ask|tell|send|share|give|read|provide|enter|repeat|guarantee)|"
    r"(?:beware|avoid) (?:of )?)\b"
)
_SECRET = r"(?:otp|one[ -]time (?:password|passcode|code)|pin|cvv|password|security code)\b"
_REQUEST = re.compile(r"\b(?:tell|send|share|give|read|provide|repeat|confirm|enter|type|disclose)\s+(?:(?:to|with)\s+me\s+|me\s+|out\s+|back\s+|please\s+)*(?:your|the|that|my)\s+(?:account\s+|card\s+)?" + _SECRET + r"|\b(?:what(?:'s| is)|i need|i require)\s+your\s+" + _SECRET)
_SIGNALS = {
    "credential_request": _REQUEST,
    "threat": re.compile(r"\b(?:i(?:'ll| will) (?:have you arrested|hurt you)|we will have you arrested)\b"),
    "abuse": re.compile(r"\byou(?:'re| are) (?:an? )?(?:idiot|moron|worthless)\b"),
    "guarantee": re.compile(r"\b(?:i|we) (?:personally )?guarantee (?:your )?(?:loan )?approval\b|\byour (?:loan )?approval is guaranteed\b"),
    "human_request": re.compile(r"\b(?:i (?:want|need|would like) to (?:speak|talk) to|(?:connect|transfer) me to) (?:a |an )?(?:human|supervisor|person|representative)\b"),
}


_CONFUSABLES = str.maketrans("аеорсуіх", "aeopcyix")


def speech_signals(text: str) -> set[str]:
    text = unicodedata.normalize("NFKC", text).casefold().translate(_CONFUSABLES)
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Cf")
    visible = _QUOTED.sub(" ", text).replace("’", "'")
    found = set()
    for clause in _CLAUSE.split(visible):
        if not _REPORT.search(clause):
            for label, pattern in _SIGNALS.items():
                if pattern.search(clause):
                    found.add(label)
    return found
