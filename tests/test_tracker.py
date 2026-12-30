"""The task tracker connection, against a small copy of its API."""

import json
import re
from datetime import datetime, timedelta

import httpx
import pytest

from dhruv import tracker as tr

NOW = datetime(2026, 12, 28, 12, 0)


@pytest.fixture
def server(monkeypatch):
    """Behaves like the tracker's services, and remembers the requests."""
    data = {
        "tasks": [
            {"id": 1, "title": "Pay bill", "description": "by card", "status": "PENDING", "priority": 4,
             "dueDate": "2026-12-20T00:00:00", "createdAt": "x", "updatedAt": "2026-12-26T00:00:00"},
            {"id": 2, "title": "Old", "description": None, "status": "COMPLETED", "priority": 1,
             "dueDate": None, "createdAt": "x", "updatedAt": "2026-12-20T00:00:00"}],
        "habits": [{"id": 7, "name": "Walk", "active": True, "completedToday": False, "currentStreak": 2}],
        "notes": [],
    }  # fmt: skip
    requests = []

    def handle(method, url, timeout, params=None, json=None):
        requests.append((method, url))
        kind, *rest = re.fullmatch(r"http://t/api/(\w+)/?(.*)", url).groups()
        rest, rows, status = rest[0], data[kind], 200
        if method == "GET" and not rest:
            body = {"content": rows}
        elif method == "GET" and rest.startswith("status/"):
            body = {"content": [r for r in rows if r["status"] == rest[7:]]}
        elif method == "POST" and not rest:
            if kind == "habits" and "active" not in json:
                status, body = 400, {}
            else:
                body = {"id": 50, "createdAt": "x", "updatedAt": "x", **json}
                rows.append(body)
        else:
            row = next((r for r in rows if str(r["id"]) == rest.split("/")[0]), None)
            if row is None:
                status, body = 404, {}
            else:
                row.update(json or ({"completedToday": True, "currentStreak": 3} if method == "POST" else {}))
                body = row
        return httpx.Response(status, json=body, request=httpx.Request(method, url))

    monkeypatch.setattr(httpx, "request", handle)
    server = type("Server", (), {"data": data, "requests": requests})
    server.tools = {t.spec.name: t for t in tr.tracker_tools("http://t/")}
    return server


def test_the_model_can_read_add_and_complete(server):
    use = lambda tool, **p: server.tools[tool].execute(**p)
    assert "task 1: Pay bill (OVERDUE" in use("tracker_list", what="open_tasks").content
    assert "Old" in use("tracker_list", what="finished_tasks").content
    assert "habit 7: Walk (not done today" in use("tracker_list", what="habits").content
    assert use("tracker_list", what="notes").content == "The list is empty."
    assert use("tracker_add_task", title="Buy milk", due="2026-12-31", priority=3).success
    assert server.data["tasks"][-1]["dueDate"] == "2026-12-31T00:00:00"
    assert use("tracker_add_note", title="Idea", content="text", category="Nonsense").success
    assert server.data["notes"][0]["category"] == "General"
    assert use("tracker_add_habit", name="Read").success
    assert "streak 3" in use("tracker_complete", kind="habit", id=7).content


def test_completing_a_task_keeps_its_other_fields(server):
    before = dict(server.data["tasks"][0])
    assert server.tools["tracker_complete"].execute(kind="task", id=1).success
    assert server.data["tasks"][0] == {**before, "status": "COMPLETED"}


def test_nothing_can_be_deleted(server):
    assert set(server.tools) == {
        "tracker_list", "tracker_add_task", "tracker_add_note", "tracker_add_habit", "tracker_complete"}  # fmt: skip
    with pytest.raises(AssertionError):
        tr.Tracker("http://t")._call("DELETE", "tasks/1")
    assert "DELETE" not in json.dumps(server.requests)


@pytest.mark.parametrize("name, arguments", [
    ("tracker_add_task", {"title": " "}), ("tracker_add_task", {"title": "x", "due": "friday"}),
    ("tracker_add_task", {"title": "x", "priority": 9}), ("tracker_complete", {"kind": "task", "id": 99}),
    ("tracker_complete", {"kind": "note", "id": 1}), ("tracker_list", {"what": "secrets"}),
    ("tracker_list", {"nonsense": 1})])
def test_mistakes_change_nothing_and_are_explained(server, name, arguments):
    before = json.dumps(server.data)
    result = server.tools[name].execute(**arguments)
    assert not result.success and "nothing was changed" in result.content
    assert json.dumps(server.data) == before


def test_a_stopped_tracker_is_explained(monkeypatch):
    def refuse(*a, **k):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(httpx, "request", refuse)
    with pytest.raises(tr.TrackerError, match="not running"):
        tr.Tracker("http://t").check()
    assert tr.tracker_tools("") == []


def test_due_dates():
    assert tr.describe_due("2026-12-28T00:00:00", NOW).startswith("due")  # the whole day counts
    assert tr.describe_due("2026-12-28T09:00:00", NOW).startswith("OVERDUE")
    assert tr.describe_due(None, NOW) == "no due date"
    assert tr.parse_due("2026-12-31T10:00:00+00:00").tzinfo is None


def test_briefing_has_only_what_is_due(server):
    later = (NOW + timedelta(days=3)).isoformat()
    server.data["tasks"].append({**server.data["tasks"][0], "id": 3, "title": "Later", "dueDate": later})
    text = tr.for_briefing("http://t", NOW)
    assert "Pay bill" in text and "Walk" in text and "Later" not in text


def test_each_person_has_their_own_entries(server):
    """The tracker filters lists by `viewer`; what is added or completed is up to us."""
    who = {"1": "Ann", None: ""}.get
    tools = {t.spec.name: t for t in tr.tracker_tools("http://t/", who)}
    use = lambda tool, person, **p: setattr(tools[tool], "owner", person) or tools[tool].execute(**p)
    assert "(shared)" not in use("tracker_add_task", "1", title="Buy the ring").content
    assert use("tracker_add_task", "1", title="Bins out", shared=True).content.endswith("(shared)")
    use("tracker_add_note", None, title="Wifi", content="x")
    use("tracker_add_habit", "1", name="Read")
    owners = [server.data[kind][-1]["owner"] for kind in ("notes", "habits")]
    assert [t.get("owner") for t in server.data["tasks"]] == [None, None, "Ann", ""] and owners == ["", "Ann"]
    server.data["tasks"][2]["id"] = 60
    refused = use("tracker_complete", None, kind="task", id=60)
    assert not refused.success and "no such entry" in refused.content and server.data["tasks"][2]["status"] == "PENDING"
    assert use("tracker_complete", "1", kind="task", id=60).success and use("tracker_complete", "1", kind="task", id=1).success
    assert server.data["tasks"][2]["owner"] == "Ann"


def test_without_profiles_owners_are_not_mentioned(server):
    server.tools["tracker_add_task"].execute(title="Buy milk")
    assert "owner" not in server.data["tasks"][-1]


def test_what_falls_due(server):
    server.data["tasks"] = [
        {"id": 1, "title": "Rent", "status": "PENDING", "priority": 1, "dueDate": "2026-05-02T00:00:00", "owner": "Ann"},
        {"id": 2, "title": "Later", "status": "PENDING", "priority": 1, "dueDate": "2026-06-30T10:00:00"},
    ]
    server.data["notes"] = [{"id": 3, "title": "Call the bank", "content": "", "reminderDate": "2026-05-02T15:30:00"}]
    found = tr.due_items("http://t", datetime(2026, 5, 1), datetime(2026, 5, 3))
    assert [(words, owner, due.hour) for _, words, owner, due in found] == [
        ("Rent is due", "Ann", 9), ("Call the bank", None, 15)]  # fmt: skip

