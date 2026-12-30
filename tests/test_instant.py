from datetime import UTC, datetime, timedelta

import pytest

from dhruv import instant
from dhruv.reminders import ReminderStore
from dhruv.storage.database import Database

NOW = datetime(2026, 12, 27, 17, 5).astimezone()


@pytest.fixture
def store(tmp_path):
    return ReminderStore(Database(str(tmp_path / "t.db")))


@pytest.mark.parametrize("text, hindi, reply", [
    ("What time is it?", False, "It's 5:05 PM."), ("Hey Jarvis, what's the time please?", False, "It's 5:05 PM."),
    ("Can you tell me the time?", False, "It's 5:05 PM."), ("कितने बजे हैं?", True, "अभी शाम के 5 बजकर 5 मिनट हुए हैं।"),
    ("टाइम क्या हुआ है", True, "अभी शाम के 5 बजकर 5 मिनट हुए हैं।"), ("What time is it?", True, "अभी शाम के 5 बजकर 5 मिनट हुए हैं।"),
    ("What's today's date?", False, "It's Sunday, December 27."), ("आज क्या तारीख है?", True, "आज रविवार, 27 दिसंबर है।")])  # fmt: skip
def test_time_and_date(store, text, hindi, reply):
    assert instant.answer(text, store, hindi, NOW).reply == reply


@pytest.mark.parametrize("hour, reply", [
    (0, "It's 12:00 AM."), (12, "It's 12:00 PM."), (3, "रात के 3 बजे"), (9, "सुबह के 9 बजे"), (13, "दोपहर के 1 बजे"),
    (22, "रात के 10 बजे")])  # fmt: skip
def test_parts_of_the_day(store, hour, reply):
    said = instant.answer("what time is it", store, "के" in reply, NOW.replace(hour=hour, minute=0)).reply
    assert reply in said


# Questions that only look like commands belong to the model.
@pytest.mark.parametrize("text", [
    "What time is it in Delhi?", "What time is my meeting?", "What time is it and will it rain?", "Set a timer",
    "Remind me in 5 minutes to call Ann", "How do I set a timer for 5 minutes on my phone?", "What is a timer?",
    "Set a timer for 5 minutes and tell me a joke", "What is the volume of a sphere?", "volume 3 of the book",
    "Tell me about the time machine", "Stop", "Cancel the 5 pm reminder", "What day is Christmas?", "Why are you louder?",
    "What was the date yesterday?", "10 minutes", "I muted my phone", "एक timer क्या होता है?", "कल क्या तारीख है?", "",
    "How long should I boil an egg?", "How long is the movie?", "Time", "the time is now for all good men"])  # fmt: skip
def test_everything_else_goes_to_the_model(store, text):
    assert instant.answer(text, store, False, NOW) is None and store.list() == []


@pytest.mark.parametrize("text, seconds, name", [
    ("Set a timer for 5 minutes", 300, "5 minutes"), ("set a five-minute timer", 300, "5 minutes"),
    ("Start a timer for an hour and 20 minutes.", 4800, "1 hour and 20 minutes"), ("Timer for 90 seconds", 90, "1 minute and 30 seconds"),
    ("set a timer for one and a half hours", 5400, "1 hour and 30 minutes"), ("set a timer for half an hour", 1800, "30 minutes"),
    ("Set a timer for 2 minutes and a half", 150, "2 minutes and 30 seconds"), ("set a timer for twenty five minutes", 1500, "25 minutes"),
    ("Set a tea timer for 3 minutes", 180, "tea, 3 minutes"), ("Set a 10 minute timer for the pasta", 600, "pasta, 10 minutes"),
    ("Can you set a timer for 1 hour, 2 minutes and 3 seconds please", 3723, "1 hour, 2 minutes and 3 seconds"),
    ("5 मिनट का टाइमर लगाओ", 300, "5 minutes"), ("दस मिनट का timer लगा दो", 600, "10 minutes"), ("आधे घंटे का टाइमर लगाओ", 1800, "30 minutes"),
    ("डेढ़ घंटे का टाइमर", 5400, "1 hour and 30 minutes"), ("१५ मिनट का टाइमर सेट करो", 900, "15 minutes")])  # fmt: skip
def test_starting_a_timer(store, text, seconds, name):
    now = datetime.now().astimezone()
    done = instant.answer(text, store, False, now)
    [timer] = store.list()
    assert done.timers_changed and timer.text == f"Timer: {name}"
    assert timer.due_at == now.astimezone(UTC) + timedelta(seconds=seconds)


def test_timer_limits(store):
    for text in ("set a timer for 25 hours", "set a timer for 0 minutes"):
        assert "24 hours" in instant.answer(text, store, False).reply
    assert store.list() == []


def test_checking_and_cancelling_timers(store):
    say = lambda text, hindi=False: instant.answer(text, store, hindi).reply
    store.add("Buy timer: batteries", datetime.now(UTC) + timedelta(hours=1))  # an ordinary reminder
    assert say("cancel the timer") == say("how much time is left on the timer") == "No timer is running."
    say("set a timer for 10 minutes")
    assert say("How much time is left on the timer?") in ("10 minutes left.", "9 minutes and 59 seconds left.")
    assert "बाकी" in say("टाइमर में कितना समय बचा है?", True)
    say("set a tea timer for 3 minutes")
    assert "tea" in say("how long is left on my timers") and "cancel all timers" in say("cancel the timer")
    assert say("cancel the tea timer") == "Timer cancelled." and len(store.list()) == 2
    say("set a tea timer for 3 minutes")
    assert say("cancel all timers") == "All timers cancelled."
    assert [r.text for r in store.list()] == ["Buy timer: batteries"]


@pytest.mark.parametrize("text, volume", [
    ("Volume 40", "40"), ("set the volume to forty percent", "40"), ("turn the volume up to 70%", "70"), ("volume 0", "5"),
    ("Volume 500", "100"), ("louder", "up"), ("Speak a little louder please", "up"), ("turn down the volume", "down"),
    ("Speak quieter", "down"), ("mute", "mute"), ("unmute", "unmute"), ("आवाज़ बढ़ाओ", "up"), ("धीरे बोलो", "down"),
    ("वॉल्यूम 50 करो", "50")])  # fmt: skip
def test_volume(store, text, volume):
    assert instant.answer(text, store, False).volume == volume
