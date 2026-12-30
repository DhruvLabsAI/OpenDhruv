"""Profiles: what is one person's stays with them, and what is shared stays shared."""

import os
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
from sqlalchemy import inspect, text

from dhruv.profiles import ProfileChanges, Profiles
from dhruv.storage.database import Database
from tests.test_api import connect  # noqa: F401 - a fixture


@pytest.fixture
def home(connect):  # noqa: F811
    client = connect()
    ask = lambda words, person=None, chat=None: client.post(
        "/api/chat", json={"text": words, "person": person, "conversation_id": chat}
    ).json()
    ann, bob = (client.post("/api/people", json={"name": n}).json()["id"] for n in ("Ann", "Bob"))
    titles = lambda person="": {c["title"] for c in client.get(f"/api/conversations?person={person}").json()}
    return client, ask, ann, bob, titles


def test_chats_are_kept_apart(home):
    client, ask, ann, bob, titles = home
    ask("the shared garden")
    secret = ask("the surprise garden party", ann)["conversation_id"]
    assert titles(ann) == {"the shared garden", "the surprise garden party"}
    assert titles(bob) == titles() == titles("someone-gone") == {"the shared garden"}
    for person in (bob, "", "someone-gone"):
        assert client.get(f"/api/conversations/{secret}?person={person}").status_code == 404
        assert client.delete(f"/api/conversations/{secret}?person={person}").status_code == 404
        assert client.post(f"/api/conversations/{secret}/share?person={person}").status_code == 404
        assert not client.get(f"/api/search?q=surprise&person={person}").json()
    assert not client.get(f"/api/search?q=surprise&project=person:{ann}").json()
    assert not [c for c in client.get(f"/api/conversations?project=person:{ann}").json() if c["id"] == secret]
    # Neither as something to draw on nor by continuing it.
    answer = ask("garden", bob, secret)
    assert answer["conversation_id"] != secret and [s["text"] for s in answer["sources"]] and not any(
        "surprise" in s["text"] for s in answer["sources"]
    )
    assert any("surprise" in s["text"] for s in ask("garden", ann)["sources"])
    # Ann's question isn't readable in the log either.
    log = lambda person: [e["text"] for e in client.get(f"/api/activity?person={person}").json()["entries"]]
    assert "the surprise garden party" in log(ann) and "the surprise garden party" not in log(bob) + log("")
    assert "Private" in log(bob) and "the shared garden" in log(bob)
    assert client.post(f"/api/conversations/{secret}/share?person={ann}").status_code == 204
    assert "the surprise garden party" in titles(bob)


def test_reminders_are_kept_apart(home):
    client, _, ann, bob, _ = home
    due = (datetime.now(UTC) + timedelta(hours=1)).isoformat()
    mine = client.post("/api/reminders", json={"text": "Buy the ring", "due_at": due, "person": ann}).json()
    client.post("/api/reminders", json={"text": "Bins out", "due_at": due})
    texts = lambda person="": [r["text"] for r in client.get(f"/api/reminders?person={person}").json()]
    assert texts(ann) == ["Buy the ring", "Bins out"] and texts(bob) == texts() == ["Bins out"] and mine["personal"]
    with client.app.state.reminders.db.session() as s:
        s.execute(text("UPDATE reminders SET due_at = '2020-01-01 00:00:00'"))
    waiting = [r for r in client.get(f"/api/reminders?person={bob}").json() if r["waiting_for"]]
    assert [(r["text"], r["waiting_for"]) for r in waiting] == [("", "Ann")]  # it says for whom, not what
    assert client.post(f"/api/reminders/{mine['id']}/share").status_code == 204 and "Buy the ring" in texts(bob)


def test_the_model_knows_who_is_asking(home):
    client, ask, ann, _, _ = home
    client.patch(f"/api/people/{ann}", json={"assistant": "dhruv", "personality": "Short and funny"})
    prompt = ask("prompt", ann)["reply"]
    assert "You are talking to Ann" in prompt and "Short and funny" in prompt and "You are Dhruv" in prompt
    assert "You don't know who is speaking" in ask("prompt")["reply"]


def test_the_briefing_is_personal(home, monkeypatch):
    client, ask, ann, bob, _ = home
    seen = []

    async def briefing(provider, assistant, tracker_url, **about):
        seen.append((assistant.id, about["google"], "Ann" in about["about"], "habits" in about["wishes"]))
        return "Hello"

    monkeypatch.setattr("apps.api.main.create_briefing", briefing)
    monkeypatch.setattr("apps.api.main.build_plain_provider", lambda settings: None)
    client.patch(f"/api/people/{ann}", json={"assistant": "jarvis", "google": True, "briefing": "My habits"})
    for person in (ann, bob, None):
        ask("brief me", person)
    assert seen[0] == ("jarvis", True, True, True)
    assert not seen[1][1] and not seen[2][1]  # Google's calendar and email are only for Ann
    assert "Bob" in client.get(f"/api/events?person={bob}").json()["detail"]


def test_a_voice_and_its_profile_belong_together(home, tmp_path):
    client, ask, ann, _, _ = home
    engine, state = client.app.state.voice, client.app.state
    prints = lambda *v: [np.array(v, np.float32)] * 3
    assert engine.learn("ann", prints(1, 0)) == "ann" and engine.people.all()[0].id == ann
    engine.learn("Cat", prints(0, 1))
    assert state.profiles.named("Cat").id == engine.people.all()[1].id  # made along with it
    client.patch(f"/api/people/{ann}", json={"name": "Anna"})
    assert engine.people.all()[0].name == "Anna"
    ask("mine alone", ann)
    client.put("/api/settings", json={"voice_id": True})
    assert client.delete(f"/api/people/{ann}").status_code == 204
    assert [p.name for p in engine.people.all()] == ["Cat"] and state.settings.voice_id
    assert not state.repository.search_messages("alone")
    client.delete(f"/api/people/{state.profiles.named('Cat').id}")
    assert not state.settings.voice_id  # or nobody would be answered


def test_choices_are_checked_and_kept(tmp_path):
    profiles = Profiles(tmp_path)
    ann = profiles.add(ProfileChanges(name=" Ann  Lee ", assistant="jarvis"))
    profiles.change(ann.id, ProfileChanges(face="robot"))
    [kept] = Profiles(tmp_path).all()
    assert (kept.name, kept.assistant, kept.face) == ("Ann Lee", "jarvis", "robot")
    with pytest.raises(ValueError, match="already"):
        profiles.add(ProfileChanges(name="ann lee"))
    for wrong in ({"face": "x"}, {"dhruv_voice": "bm_george"}, {"assistant": "x"}, {"unknown": 1}):
        with pytest.raises(ValueError):
            ProfileChanges(name="B", **wrong)
    if os.name == "posix":
        assert (tmp_path / "profiles.json").stat().st_mode & 0o777 == 0o600


def test_reminders_from_before_profiles_become_shared(tmp_path):
    db = Database(tmp_path / "old.db")
    with db.engine.begin() as c:
        c.execute(text("ALTER TABLE reminders DROP COLUMN owner"))
        c.execute(text("INSERT INTO reminders (id, text, due_at, announced, created_at) VALUES ('1', 'Old', '2030-01-01', 0, '2026-01-01')"))
    db.engine.dispose()
    again = Database(tmp_path / "old.db")
    assert "owner" in {c["name"] for c in inspect(again.engine).get_columns("reminders")}
    with again.session() as s:
        assert s.execute(text("SELECT text, owner FROM reminders")).all() == [("Old", None)]


def test_the_reminder_tool_knows_whose_it_is(tmp_path):
    pytest.importorskip("openjarvis")
    from dhruv.reminders import ReminderStore, reminder_tools

    store = ReminderStore(Database(tmp_path / "t.db"))
    [tool] = reminder_tools(store)
    tool.owner = "ann"
    tool.execute(text="Buy the ring", due="2099-01-01T10:00")
    assert store.list()[0].owner == "ann"


def test_a_new_name_keeps_the_tracker_entries(home, monkeypatch):
    client, _, ann, bob, _ = home
    client.app.state.settings.tracker_url = "http://t"
    monkeypatch.setattr("apps.api.people.Tracker.owners", lambda self: ["Ann"])
    profiles = client.app.state.profiles
    for person, name in ((ann, "Anna"), (bob, "Rob")):
        client.patch(f"/api/people/{person}", json={"name": name, "tracker_name": ""})
    assert (profiles.viewer(ann), profiles.viewer(bob), profiles.viewer(None)) == ("Ann", "Rob", "")
