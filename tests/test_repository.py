import os
from datetime import UTC, datetime, timedelta

import pytest

from dhruv.activity import ActivityLog
from dhruv.memory.repository import MemoryRepository
from dhruv.reminders import ReminderStore
from dhruv.storage.database import Database
from dhruv.storage.models import Base
from dhruv.storage.move import move

POSTGRES = os.environ.get("TEST_DATABASE_URL")  # an empty database that the tests may wipe


@pytest.fixture(params=["sqlite", pytest.param("postgres", marks=pytest.mark.skipif(not POSTGRES, reason="not set"))])
def db(request, tmp_path):
    if request.param == "sqlite":
        return Database(tmp_path / "test.db")
    db = Database(POSTGRES)
    with db.engine.begin() as connection:
        for table in reversed(Base.metadata.sorted_tables):
            connection.execute(table.delete())
    return db


def test_create_conversation_and_add_messages(db):
    repo = MemoryRepository(db)
    conv = repo.create_conversation(project="p1", title="hello")
    repo.add_message(conv.id, "user", "hi there")
    repo.add_message(conv.id, "assistant", "hello!")

    messages = repo.get_messages(conv.id)
    assert [m.role for m in messages] == ["user", "assistant"]


def test_search_messages_finds_prior_decision(db):
    repo = MemoryRepository(db)
    conv = repo.create_conversation(project="p1")
    repo.add_message(conv.id, "user", "We decided to use SQLite for the MVP.")

    results = repo.search_messages("SQLite decision")
    assert len(results) == 1
    assert "SQLite" in results[0].text
    assert results[0].conversation_id == conv.id


def test_most_recent_conversation_resumes_correct_project(db):
    repo = MemoryRepository(db)
    c1 = repo.create_conversation(project="a")
    c2 = repo.create_conversation(project="b")

    assert repo.most_recent_conversation(project="a").id == c1.id
    assert repo.most_recent_conversation(project="b").id == c2.id
    assert repo.most_recent_conversation(project="missing") is None


@pytest.mark.skipif(os.name == "nt", reason="Windows has no such permissions")
def test_only_the_user_can_read_the_chats(tmp_path):
    path = tmp_path / "old.db"
    path.touch()
    path.chmod(0o644)  # as earlier versions made it
    MemoryRepository(Database(path)).create_conversation(project="p", title="t")
    files = list(tmp_path.iterdir())
    assert path in files and all(f.stat().st_mode & 0o077 == 0 for f in files)


def test_search_in_hindi_and_with_odd_characters(db):
    repo = MemoryRepository(db)
    conv = repo.create_conversation(project="p")
    repo.add_message(conv.id, "user", "कल शाम को दूध लाना है")
    repo.add_message(conv.id, "user", "Pay the electricity bill")
    assert [r.text for r in repo.search_messages("दूध", project="p")] == ["कल शाम को दूध लाना है"]
    assert [r.text for r in repo.search_messages("bill? (now) & 'x' | !y :* \\ \"")] == ["Pay the electricity bill"]
    assert repo.search_messages("दूध", project="other") == repo.search_messages("?!") == repo.search_messages(" ") == []


def test_best_match_first_and_deleted_chats_are_gone(db):
    repo = MemoryRepository(db)
    conv = repo.create_conversation()
    repo.add_message(conv.id, "user", "the red car")
    repo.add_message(conv.id, "user", "the red car and the red bicycle in the garden")
    assert repo.search_messages("red bicycle garden")[0].text.endswith("garden")
    repo.record_tool_call(conv.id, "think", {})
    assert repo.delete_conversation(conv.id) and not repo.search_messages("red") and not repo.get_messages(conv.id)


def test_times_survive(db):
    due = datetime.now(UTC) + timedelta(hours=1)
    reminders, log = ReminderStore(db), ActivityLog(db)
    reminder = reminders.add("call Ann", due)
    assert reminders.list()[0].due_at == due and not reminders.claim(reminder.id)
    log.add("question", seconds=1.5)
    assert abs(log.entries(5)[0]["at"] - datetime.now(UTC)) < timedelta(minutes=1)
    assert log.totals()["today"] == log.totals()["week"] == 1


def test_moving_to_another_database(db, tmp_path):
    old = Database(tmp_path / "old.db")
    repo = MemoryRepository(old)
    conv = repo.create_conversation(title="Milk")
    for i in range(3):
        repo.add_message(conv.id, "user", f"message {i} नमस्ते")
    ReminderStore(old).add("call Ann", datetime.now(UTC) + timedelta(hours=1))
    assert move(old, db)["messages"] == 3
    new = MemoryRepository(db)
    pairs = zip(repo.get_messages(conv.id), new.get_messages(conv.id), strict=True)
    for a, b in pairs:
        assert (a.id, a.content, a.created_at.replace(tzinfo=UTC)) == (b.id, b.content, b.created_at.replace(tzinfo=UTC))
    with pytest.raises(RuntimeError, match="already has data"):
        move(old, db)
    assert len(new.get_messages(conv.id)) == 3
