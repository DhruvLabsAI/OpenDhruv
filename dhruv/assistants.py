"""The two assistants: Dhruv speaks Hindi, Jarvis speaks English. Chosen on the Settings screen."""

from __future__ import annotations

import re
from dataclasses import dataclass

_GREETING = r"(?:hey|hay|he|hi|hello|ok|okay|arey|suno|sunu|namaste)"


def _wake(names: str) -> re.Pattern:
    return re.compile(rf"\W*(?:{names})\b[\W_]*", re.IGNORECASE)


@dataclass(frozen=True)
class Assistant:
    id: str
    name: str
    language: str  # "hi" | "en"
    wake: re.Pattern  # what Whisper's English model writes for "Hey <name>"
    instruction: str  # for the language model


ASSISTANTS = {
    a.id: a
    for a in (
        Assistant(
            "dhruv", "Dhruv", "hi",
            # Whisper doesn't know the name and writes "Hey Drew", "He drove" or "Hey Druva". Giving it the
            # name as a hint is worse: it then hears "Hey Dhruv" in "Hey there" as well.
            _wake(
                rf"(?:{_GREETING}\W*(?:dh?r(?:ew|oo|ou|ov|u|ea)\w*|d\W?h\W{{0,2}}r\w+)"
                r"|hey\W+(?:true|through|thru\w*))"
            ),
            "Reply in Hindi, in the natural way people speak it, written in Devanagari. Keep English words that "
            "Hindi speakers use, such as laptop or meeting, in Latin letters. Reply in Hindi even if the user or "
            "earlier messages use English, unless the user asks for another language. The user's words come from "
            "speech recognition, which misspells Hindi: work out what was meant.",
        ),
        Assistant(
            "jarvis", "Jarvis", "en",
            # Rare enough to work without "Hey". The last ones are what Whisper makes of it in noise.
            _wake(
                rf"(?:{_GREETING}\W+)?(?:(?:[jc]h?|dj)[aeu]r?v[aeiy]s\w*|jar\s?v\w+)"
                r"|h(?:ey|age|ay)\W+(?:java|jobs?(?:\W+is)?|harvest|garbage|travis|service)"
            ),
            "Reply in English, even if earlier messages use Hindi, unless the user asks for another language.",
        ),
    )
}  # fmt: skip
