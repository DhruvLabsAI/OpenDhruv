"""Example plugin: flip a coin or roll dice. Offline, changes nothing.

Try "flip a coin", "roll a dice", "roll two dice", "सिक्का उछालो" or "पासा फेंको".
"""

import random

_COUNT = {"a": 1, "one": 1, "two": 2, "three": 3, "एक": 1, "दो": 2, "तीन": 3}
_HINDI_NUMBERS = ["", "एक", "दो", "तीन", "चार", "पाँच", "छह"]


def flip(match, asking):
    heads = random.random() < 0.5
    if asking.hindi:
        return "चित आया।" if heads else "पट आया।"
    return "Heads." if heads else "Tails."


def roll(match, asking):
    count = _COUNT.get((match["n"] or match["n2"] or "a").lower(), 1)
    faces = [random.randint(1, 6) for _ in range(count)]
    if asking.hindi:
        said = ", ".join(_HINDI_NUMBERS[f] for f in faces)
        return f"{said} आया।" + (f" कुल {sum(faces)}।" if count > 1 else "")
    said = ", ".join(map(str, faces))
    return f"You rolled {said}." + (f" That's {sum(faces)} in all." if count > 1 else "")


def roll_tool(asking, count=1, sides=6):
    count, sides = max(1, min(int(count), 10)), max(2, min(int(sides), 100))
    faces = [random.randint(1, sides) for _ in range(count)]
    return f"Rolled {count} dice with {sides} sides: {faces}, total {sum(faces)}"


def register(api):
    api.instant(r"(please )?(flip|toss) (a|the) coin|सिक्का (उछालो|उछालिए|उछाल दो)", flip)
    api.instant(r"(please )?roll (?P<n>a|one|two|three) (dice|die)|(?P<n2>एक|दो|तीन)? ?पासा (फेंको|फेंकिए|फेंक दो)", roll)
    api.tool(
        "roll",
        "Roll dice for games or random choices.",
        {
            "count": {"type": "integer", "description": "How many dice, 1 to 10"},
            "sides": {"type": "integer", "description": "Sides on each die, default 6"},
        },
        [],
        roll_tool,
    )
