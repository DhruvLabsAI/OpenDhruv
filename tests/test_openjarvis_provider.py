import asyncio
import json

import pytest
from sqlalchemy import select

from dhruv.agent.orchestrator import Orchestrator
from dhruv.assistants import ASSISTANTS
from dhruv.config import Settings
from dhruv.memory.repository import MemoryRepository
from dhruv.models import openjarvis_provider as ojp
from dhruv.models.provider import ModelProviderError
from dhruv.reminders import ReminderStore, reminder_tools
from dhruv.storage.database import Database
from dhruv.storage.models import ToolExecution


class FakeEngine:
    """Asks for one tool call, then answers with whatever the tool returned."""

    engine_id = "fake"
    is_cloud = False

    def __init__(self, tool, arguments):
        self.tool, self.arguments = tool, arguments
        self.requests = []

    def health(self):
        return True

    def list_models(self):
        return ["test-model"]

    def close(self):
        pass

    def generate(self, messages, **kwargs):
        self.requests.append((list(messages), kwargs))
        last = messages[-1]
        if last.role.value == "tool":
            return {"content": f"answer: {last.content}", "usage": {}}
        call = {"id": "1", "name": self.tool, "arguments": json.dumps(self.arguments)}
        return {"content": "", "tool_calls": [call], "usage": {}}


@pytest.fixture
def run_chat(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path / "home"))
    docs = tmp_path / "documents"
    docs.mkdir()
    monkeypatch.setattr(ojp, "DOCUMENTS_DIR", docs)
    repo = MemoryRepository(Database(tmp_path / "test.db"))

    store = ReminderStore(repo.db)

    def run(tool, arguments, text="question", conversation_id=None):
        engine = FakeEngine(tool, arguments)
        provider = ojp.OpenJarvisProvider(
            Settings(_env_file=None), engine=engine, extra_tools=reminder_tools(store)
        )
        result = asyncio.run(Orchestrator(repo, provider, ASSISTANTS["dhruv"]).chat(text, conversation_id))
        return result, engine

    run.repo, run.docs, run.tmp_path, run.store = repo, docs, tmp_path, store
    return run


def test_tool_call_runs_and_is_logged(run_chat):
    result, _ = run_chat("calculator", {"expression": "6*7"})
    assert "42" in result.reply
    assert result.tools_used == ["calculator"]
    with run_chat.repo.db.session() as s:
        row = s.scalars(select(ToolExecution)).one()
        assert (row.tool_name, row.conversation_id) == ("calculator", result.conversation_id)
        assert json.loads(row.arguments_json) == {"expression": "6*7"}


def test_history_and_system_prompt_reach_the_engine(run_chat):
    first, _ = run_chat("calculator", {"expression": "1+1"}, text="first question")
    _, engine = run_chat("calculator", {"expression": "2+2"}, "second question", first.conversation_id)
    messages = engine.requests[0][0]
    assert messages[0].role.value == "system" and "You are Dhruv" in messages[0].content
    assert [m.content for m in messages if m.role.value == "user"] == ["first question", "second question"]


def test_file_read_is_limited_to_documents(run_chat):
    (run_chat.docs / "note.txt").write_text("inside-text")
    outside = run_chat.tmp_path / "secret.txt"
    outside.write_text("outside-text")
    assert "inside-text" in run_chat("file_read", {"path": str(run_chat.docs / "note.txt")})[0].reply
    assert "outside-text" not in run_chat("file_read", {"path": str(outside)})[0].reply


def test_unlisted_tool_does_not_run(run_chat):
    target = run_chat.tmp_path / "pwned"
    result, engine = run_chat("shell_exec", {"command": f"touch {target}"})
    assert not target.exists()
    assert result.tools_used == []
    offered = {t["function"]["name"] for t in engine.requests[0][1]["tools"]}
    assert offered == ojp.READ_ONLY_TOOLS | {"set_reminder"}


def test_reminder_can_be_set_from_chat(run_chat):
    result, _ = run_chat("set_reminder", {"text": "Call Ann", "due": "2099-01-01T17:00"})
    assert result.tools_used == ["set_reminder"]
    assert [r.text for r in run_chat.store.list()] == ["Call Ann"]
    late, _ = run_chat("set_reminder", {"text": "Too late", "due": "2020-01-01T17:00"})
    assert "already passed" in late.reply and len(run_chat.store.list()) == 1


@pytest.mark.parametrize(
    "old, new, message",
    [
        ("[analytics]\nenabled = false", "[analytics]\nenabled = true", "analytics"),
        ("calculator,web_search", "calculator,shell_exec,web_search", "shell_exec"),
    ],
)
def test_unsafe_config_is_refused(tmp_path, monkeypatch, old, new, message):
    monkeypatch.setenv("OPENJARVIS_HOME", str(tmp_path / "home"))
    text = ojp.CONFIG_PATH.read_text()
    assert old in text
    config = tmp_path / "bad.toml"
    config.write_text(text.replace(old, new))
    with pytest.raises(ModelProviderError, match=message):
        ojp.OpenJarvisProvider(Settings(_env_file=None), engine=FakeEngine("think", {}), config_path=config)
