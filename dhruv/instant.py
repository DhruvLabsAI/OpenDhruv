"""Instant commands: the time, timers and the speaking volume, answered here without asking an AI.

Only a sentence that is a command from start to end counts. Anything else, such as "what time is it in
Delhi?" or "remind me when the timer is done", goes to the model as before.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from dhruv.reminders import ReminderStore

TIMER = "Timer: "  # how a timer is told from a reminder; apps/web/js/app.js knows it too
MAX_TIMER = timedelta(hours=24)


@dataclass(frozen=True)
class Instant:
    reply: str
    mood: str = "neutral"
    volume: str | None = None  # for the page: "40", "up", "down", "mute" or "unmute"
    timers_changed: bool = False


# --- numbers and lengths of time ---

_SMALL = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
_TENS = {w: 10 * n for n, w in enumerate(["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"], 2)}
_WORDS = {w: n for n, w in enumerate(_SMALL)} | _TENS | {"a": 1, "an": 1, "hundred": 100, "a hundred": 100}
_WORDS |= {f"{t} {w}": n + d for t, n in _TENS.items() for d, w in enumerate(_SMALL[1:10], 1)}
_WORDS |= {
    "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "छह": 6, "छः": 6, "छे": 6, "सात": 7, "आठ": 8, "नौ": 9,
    "दस": 10, "बारह": 12, "पंद्रह": 15, "पन्द्रह": 15, "बीस": 20, "पच्चीस": 25, "तीस": 30, "चालीस": 40, "पैंतालीस": 45,
    "पचास": 50, "साठ": 60, "सत्तर": 70, "अस्सी": 80, "नब्बे": 90, "सौ": 100, "डेढ़": 1.5, "ढाई": 2.5,
}  # fmt: skip
_NUMBER = r"\d+(?:\.\d+)?|" + "|".join(sorted(map(re.escape, _WORDS), key=len, reverse=True))
_UNITS = {
    1: "seconds?|secs?|सेकंड|सेकेंड|सेकण्ड",
    60: "minutes?|mins?|मिनट|मिनिट",
    3600: "hours?|hrs?|घंटे|घंटा|घण्टे|घण्टा",
}
_UNIT = "|".join(_UNITS.values())
_PART = rf"(?:half an? (?:hour|minute)|आध[ाे] (?:घंटे|घंटा|घण्टे|घण्टा)|(?:{_NUMBER}) ?(?:{_UNIT})(?: and a half)?|(?:{_NUMBER}) and a half (?:{_UNIT}))"
_LENGTH = rf"{_PART}(?: (?:and |और )?{_PART})*"


def _number(text: str) -> float:
    return _WORDS[text] if text in _WORDS else float(text)


def _length(text: str) -> timedelta:
    seconds = 0.0
    for part in re.findall(_PART, text):
        unit = next(n for n, words in _UNITS.items() if re.search(rf"(?:{words})(?: and a half)?$", part))
        if part.startswith(("half", "आध")):
            seconds += unit / 2
        else:
            seconds += (_number(re.match(_NUMBER, part)[0]) + 0.5 * ("and a half" in part)) * unit
    return timedelta(seconds=round(seconds))


def _say_length(length: timedelta, hindi: bool) -> str:
    total = max(1, round(length.total_seconds()))
    hours, minutes, seconds = total // 3600, total % 3600 // 60, total % 60
    names = (("घंटे", "घंटा"), ("मिनट", "मिनट"), ("सेकंड", "सेकंड")) if hindi else (("hours", "hour"), ("minutes", "minute"), ("seconds", "second"))
    parts = [f"{n} {name[n == 1]}" for n, name in zip((hours, minutes, seconds), names, strict=True) if n]
    return (" और " if hindi else " and ").join([", ".join(parts[:-1]), parts[-1]] if len(parts) > 1 else parts)


# --- what counts as a command ---

_NAME = r"(?:hey |hi |ok |okay |हे |अरे )?(?:jarvis|dhruv|जार्विस|ध्रुव) "
_POLITE = rf"(?:(?:{_NAME})?(?:(?:please|now|so|ok|okay|and|प्लीज|अभी|ज़रा|जरा) )*(?:(?:can|could|will|would) you (?:please )?)?(?:tell me |मुझे )?)"
_END = r"(?: (?:please|now|right now|thanks|thank you|jarvis|dhruv|प्लीज|अभी|ध्रुव|जार्विस))*"


def _command(*forms: str) -> re.Pattern:
    return re.compile(rf"{_POLITE}(?:{'|'.join(forms)}){_END}")


_TIME = _command(
    r"what time is it", r"whats the time", r"what is the time", r"the time", r"what the time is", r"what time it is",
    r"(?:अभी )?(?:समय|टाइम|time) (?:क्या|कितना) (?:हुआ|हो रहा|हो गया)(?: है)?", r"(?:अभी )?क्या (?:समय|टाइम|time) (?:हुआ|हो रहा|हो गया)(?: है)?",
    r"(?:अभी )?कितने बजे (?:हैं|है)", r"(?:अभी )?कितने बज (?:रहे हैं|गए हैं|गए)", r"(?:समय|टाइम|time) (?:बताओ|बताइए|बता दो)",
)  # fmt: skip
_DATE = _command(
    r"(?:what is|whats) (?:the date|the date today|todays date)", r"what day is (?:it|today)(?: today)?",
    r"what is today", r"todays date", r"what date is (?:it|today)(?: today)?",
    r"आज (?:क्या |कौन सी |की )?(?:तारीख|तारीख़|date|डेट)(?: क्या)?(?: है)?", r"आज कौन सा दिन है", r"आज क्या दिन है",
)  # fmt: skip
_LABEL = r"(?P<label>(?!all\b|my\b|the\b|a\b|an\b|timer)[a-z\u0900-\u0963]+(?: [a-z\u0900-\u0963]+)?)"
_START = _command(
    rf"(?:set|start|make|create|put|give me|run)(?: me)?(?: an?| the)?(?: new)?(?: {_LABEL})? timer (?:for|of|to) (?P<a>{_LENGTH})(?: (?:for|called|named) (?:the |my )?(?P<for>[a-z ]{{2,30}}?))?",
    rf"(?:(?:set|start|make|create|give me|run)(?: me)?(?: an?| the)? ?)?(?P<b>{_LENGTH}) (?:(?P<label2>[a-z]+) )?timer(?: (?:for|called|named) (?:the |my )?(?P<for2>[a-z ]{{2,30}}?))?",
    rf"timer(?: for)? (?P<c>{_LENGTH})",
    rf"(?P<d>{_LENGTH}) (?:का|के लिए|की) (?:एक )?(?:टाइमर|timer)(?: (?:लगाओ|लगा दो|लगाइए|लगा दीजिए|सेट करो|सेट कर दो|सेट कीजिए|set करो|शुरू करो|चालू करो))?",
)
_CANCEL = _command(
    rf"(?:cancel|stop|delete|remove|clear|end|turn off)(?: (?P<all>all|all the|all my|every))?(?: (?:the|my))?(?: {_LABEL})? timers?",
    r"(?P<all2>सभी |सारे |सब )?(?:टाइमर|timer) (?:बंद|कैंसल|कैंसिल|रद्द|हटा|cancel|बन्द)(?: (?:करो|कर दो|कीजिए|कर दीजिए|दो|दीजिए))?",
)
_LEFT = _command(
    rf"how (?:much time|long|much longer)(?: is| are)?(?: left| remaining)?(?: (?:on|for|in))?(?: (?:the|my))?(?: {_LABEL})? timers?(?: left| remaining)?",
    r"(?:what|which) timers (?:are|do i have)(?: running| set)?(?: running| set)?", r"(?:check|show)(?: me)?(?: the| my)? timers?",
    r"(?:टाइमर|timer) (?:में|पर) कितना (?:समय|टाइम|time) (?:बचा|बाकी|बाक़ी)(?: है)?", r"कितना (?:समय|टाइम|time) (?:बचा|बाकी|बाक़ी)(?: है)?",
)  # fmt: skip
_VOLUME_WORD = r"(?:volume|वॉल्यूम|वाल्यूम|वॉल्यूम|आवाज़|आवाज)"
_VOLUME = _command(
    rf"(?:(?:set|turn|put|change|make)(?: the| your)? )?{_VOLUME_WORD}(?: (?:to|at|up to|down to))? (?P<n>{_NUMBER})(?: ?%| percent| प्रतिशत)?(?: (?:करो|कर दो|कीजिए|पर करो|पर कर दो))?",
)
_UP = _command(
    r"(?:turn |put )?(?:the |your )?volume up", r"turn up (?:the |your )?volume", r"(?:increase|raise) (?:the |your )?volume",
    r"(?:speak |talk |be )?(?:a (?:bit|little) )?louder", r"speak up", r"turn it up",
    rf"(?:अपनी )?{_VOLUME_WORD} (?:थोड़ी |थोड़ा )?(?:बढ़ाओ|बढ़ा दो|बढ़ाइए|तेज़ करो|तेज करो|ज़्यादा करो)", r"(?:थोड़ा )?(?:ज़ोर से|जोर से|तेज़|तेज) बोलो",
)  # fmt: skip
_DOWN = _command(
    r"(?:turn |put )?(?:the |your )?volume down", r"turn down (?:the |your )?volume", r"(?:decrease|lower|reduce) (?:the |your )?volume",
    r"(?:speak |talk |be )?(?:a (?:bit|little) )?(?:quieter|softer|more quietly)", r"turn it down",
    rf"(?:अपनी )?{_VOLUME_WORD} (?:थोड़ी |थोड़ा )?(?:कम करो|कम कर दो|कम कीजिए|घटाओ|धीमी करो|धीमा करो)", r"(?:थोड़ा )?(?:धीरे|धीमे|आहिस्ता) बोलो",
)  # fmt: skip
_MUTE = _command(r"mute(?: yourself| the volume)?", r"म्यूट(?: करो| कर दो| हो जाओ)?")
_UNMUTE = _command(r"unmute(?: yourself| the volume)?", r"अनम्यूट(?: करो| कर दो| हो जाओ)?")

_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_WEEKDAYS = ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"]
_MONTHS = ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"]


def _plain(text: str) -> str:
    text = text.lower().translate(_DIGITS).replace("'", "").replace("\u2019", "")
    text = re.sub(r"(?<=\d)[-](?=[a-z])|(?<=[a-z])-(?=[a-z])", " ", text)
    text = re.sub(r"\.(?!\d)|[^\w\s.%\u0900-\u0963]", " ", text)
    return " ".join(text.replace("\u0964", " ").split())


def answer(text: str, store: ReminderStore, hindi: bool, now: datetime | None = None) -> Instant | None:
    """The reply, or None if the model should answer. `now` is this computer's local time."""
    if len(text) > 120:
        return None
    text, now = _plain(text), now or datetime.now().astimezone()
    say = lambda english, hindi_text: hindi_text if hindi else english
    if _TIME.fullmatch(text):
        return Instant(_time(now, hindi))
    if _DATE.fullmatch(text):
        day = f"{now:%A}, {now:%B} {now.day}"
        return Instant(say(f"It's {day}.", f"आज {_WEEKDAYS[now.weekday()]}, {now.day} {_MONTHS[now.month - 1]} है।"))
    if m := _START.fullmatch(text):
        return _start(m, store, hindi, now)
    if m := _CANCEL.fullmatch(text):
        return _cancel(m, store, hindi)
    if m := _LEFT.fullmatch(text):
        timers = _running(store, now, m["label"])
        if not timers:
            return Instant(say("No timer is running.", "अभी कोई timer नहीं चल रहा है।"))
        left = [(_name(r.text), _say_length(r.due_at - now, hindi)) for r in timers]
        if len(left) == 1:
            return Instant(say(f"{left[0][1]} left.", f"{left[0][1]} बाकी हैं।"))
        return Instant(" ".join(say(f"{name}: {length} left.", f"{name}: {length} बाकी।") for name, length in left))
    if m := _VOLUME.fullmatch(text):
        level = max(5, min(100, round(_number(m["n"]))))
        return Instant(say(f"Volume {level} percent.", f"आवाज़ {level} प्रतिशत।"), volume=str(level))
    if _UP.fullmatch(text):
        return Instant(say("Louder now.", "अब तेज़ है।"), volume="up")
    if _DOWN.fullmatch(text):
        return Instant(say("Quieter now.", "अब धीमी है।"), volume="down")
    if _UNMUTE.fullmatch(text):
        return Instant(say("I'm back.", "मैं वापस आ गया।"), "happy", volume="unmute")
    if _MUTE.fullmatch(text):
        return Instant(say('Muted. Say "unmute" to hear me again.', 'आवाज़ बंद है। वापस सुनने के लिए "अनम्यूट" बोलिए।'), volume="mute")
    return None


def _time(now: datetime, hindi: bool) -> str:
    hour = now.hour % 12 or 12
    if not hindi:
        return f"It's {hour}:{now:%M} {'AM' if now.hour < 12 else 'PM'}."
    part = "रात" if now.hour < 4 or now.hour >= 20 else "सुबह" if now.hour < 12 else "दोपहर" if now.hour < 16 else "शाम"
    if now.minute == 0:
        return f"अभी {part} के {hour} बजे हैं।"
    return f"अभी {part} के {hour} बजकर {now.minute} मिनट हुए हैं।"


# --- timers, kept as reminders so that they survive a restart ---


def _name(text: str) -> str:
    return text.removeprefix(TIMER)


def _running(store: ReminderStore, now: datetime, label: str | None = None) -> list:
    timers = [r for r in store.list() if r.text.startswith(TIMER) and not r.announced and r.due_at > now]
    return [r for r in timers if not label or label in _name(r.text)]


def _start(m: re.Match, store: ReminderStore, hindi: bool, now: datetime) -> Instant:
    length = _length(m["a"] or m["b"] or m["c"] or m["d"])
    if not timedelta(seconds=1) <= length <= MAX_TIMER:
        return Instant(
            "मैं 24 घंटे तक का timer लगा सकता हूँ।" if hindi else "I can set a timer for up to 24 hours.", "confused"
        )
    spoken = _say_length(length, hindi)
    label = m["label"] or m["label2"] or m["for"] or m["for2"]
    # What is left of old timers would only fill up the list.
    for old in store.list():
        if old.text.startswith(TIMER) and old.announced:
            store.delete(old.id)
    store.add(f"{TIMER}{f'{label}, ' if label else ''}{spoken}", now.astimezone(UTC) + length)
    if hindi:
        return Instant(f"ठीक है, {spoken} का timer शुरू।", "happy", timers_changed=True)
    return Instant(f"{f'{label.capitalize()} timer' if label else 'Timer'} set for {spoken}.", "happy", timers_changed=True)


def _cancel(m: re.Match, store: ReminderStore, hindi: bool) -> Instant:
    timers = _running(store, datetime.now(UTC), m["label"])
    if not timers:
        return Instant("अभी कोई timer नहीं चल रहा है।" if hindi else "There is no such timer running." if m["label"] else "No timer is running.")
    if len(timers) > 1 and not (m["all"] or m["all2"]):
        names = "; ".join(_name(r.text) for r in timers)
        return Instant(
            f"{len(timers)} timer चल रहे हैं: {names}। सभी हटाने के लिए \"सभी timer बंद करो\" बोलिए।" if hindi
            else f'{len(timers)} timers are running: {names}. Say "cancel all timers" to stop them.',
            "confused",
        )  # fmt: skip
    for timer in timers:
        store.delete(timer.id)
    many = len(timers) > 1
    return Instant("timer बंद कर दिया।" if hindi else "All timers cancelled." if many else "Timer cancelled.", timers_changed=True)
