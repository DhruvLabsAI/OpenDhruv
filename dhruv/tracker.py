"""An optional task tracker: tasks, notes and habits.

Any tracker with the REST endpoints used below (tasks, notes and habits behind one API gateway) works.
Speech gets misheard, so this can read, add and complete, but there is no code
here to delete anything or to change its text.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, time

import httpx

DEFAULT_URL = "http://localhost:8080"
PRIORITIES = ("very low", "low", "medium", "high", "critical")  # 1 to 5
NOTE_CATEGORIES = ("General", "DB", "Research", "Favorites")
OPEN = ("PENDING", "IN_PROGRESS")
PAGE = 200


class TrackerError(RuntimeError):
    """The message is shown to the user or given to the model."""


class Tracker:
    """`viewer` is whose entries to work with: None for all, "" for the shared ones, or a name for theirs and those."""

    def __init__(self, url: str, viewer: str | None = None):
        self._url = url.rstrip("/")
        self.viewer = viewer

    # ---- read -----------------------------------------------------------

    def check(self) -> None:
        for kind in ("tasks", "notes", "habits"):
            self._call("GET", kind, params={"size": 1})

    def open_tasks(self) -> list[dict]:
        """Soonest first, then those without a date by priority."""
        tasks = [t for status in OPEN for t in self._all(f"tasks/status/{status}")]
        return sorted(tasks, key=lambda t: (t["dueDate"] or "9999", -t["priority"]))

    def finished_tasks(self) -> list[dict]:
        return sorted(self._all("tasks/status/COMPLETED"), key=lambda t: t["updatedAt"], reverse=True)

    def notes(self) -> list[dict]:
        return self._all("notes")

    def habits(self) -> list[dict]:
        return [h for h in self._all("habits") if h["active"]]

    def owners(self) -> list[str]:
        return [name for kind in ("tasks", "notes", "habits") for name in self._call("GET", f"{kind}/owners")]

    # ---- add and complete -------------------------------------------------

    def _owner(self, shared: bool) -> dict:
        return {} if self.viewer is None else {"owner": "" if shared else self.viewer}

    def add_task(
        self, title: str, due: datetime | None, priority: int, description: str, shared: bool = False,
        repeat: str = "",
    ) -> dict:
        return self._call("POST", "tasks", json={
            "title": title, "description": description, "status": "PENDING", "priority": priority,
            "dueDate": due.isoformat(timespec="seconds") if due else None, **self._owner(shared),
            **({"repeat": repeat} if repeat else {}),
        })  # fmt: skip

    def add_note(self, title: str, content: str, category: str, shared: bool = False) -> dict:
        note = {"title": title, "content": content, "category": category, **self._owner(shared)}
        return self._call("POST", "notes", json=note)

    def add_habit(self, name: str, category: str, shared: bool = False) -> dict:
        # The tracker refuses a habit without the last three.
        return self._call("POST", "habits", json={
            "name": name, "description": "", "category": category,
            "active": True, "completedToday": False, "currentStreak": 0, **self._owner(shared),
        })  # fmt: skip

    def complete_task(self, task_id: int) -> dict:
        task = self._mine(f"tasks/{task_id}")
        # An update replaces every field, so send the others back as they are.
        return self._call("PUT", f"tasks/{task_id}", json={**task, "status": "COMPLETED"})

    def complete_habit(self, habit_id: int) -> dict:
        self._mine(f"habits/{habit_id}")
        return self._call("POST", f"habits/{habit_id}/complete", params={"date": date.today().isoformat()})

    def _mine(self, path: str) -> dict:
        """An entry that this person may complete."""
        entry = self._call("GET", path)
        owner = entry.get("owner")
        if self.viewer is not None and owner and owner.casefold() != self.viewer.casefold():
            raise TrackerError("There is no such entry in the tracker.")
        return entry

    # ---- requests -------------------------------------------------------

    def _all(self, path: str) -> list[dict]:
        viewer = {} if self.viewer is None else {"viewer": self.viewer}
        return self._call("GET", path, params={"size": PAGE, **viewer})["content"]

    def _call(self, method: str, path: str, **options) -> dict:
        assert method in ("GET", "POST", "PUT")
        try:
            response = httpx.request(method, f"{self._url}/api/{path}", timeout=8, **options)
            if response.status_code == 404 and path[-1].isdigit():
                raise TrackerError("There is no such entry in the tracker.")
            if response.status_code >= 500:  # the gateway's answer when a service behind it is down
                raise TrackerError(f"The {path.split('/')[0]} part of Daily Activity Tracker is not running properly.")
            response.raise_for_status()
            return response.json()
        except httpx.TransportError as e:
            raise TrackerError("Daily Activity Tracker is not running.") from e
        except (httpx.HTTPError, httpx.InvalidURL, ValueError) as e:
            raise TrackerError("Daily Activity Tracker gave an unexpected answer.") from e


def parse_due(text: str) -> datetime | None:
    """A date alone is stored at midnight, as the tracker's own page does."""
    if not text:
        return None
    due = datetime.fromisoformat(text)
    return due.astimezone().replace(tzinfo=None) if due.tzinfo else due


def describe_due(value: str | None, now: datetime) -> str:
    if not value:
        return "no due date"
    due = datetime.fromisoformat(value)
    whole_day = due.time() == time.min
    late = due.date() < now.date() if whole_day else due < now.replace(tzinfo=None)
    return f"{'OVERDUE, was due' if late else 'due'} {due:%A %d %B %Y}{'' if whole_day else f' {due:%H:%M}'}"


def task_line(task: dict, now: datetime) -> str:
    priority = PRIORITIES[min(max(task["priority"], 1), 5) - 1]
    every = f", repeats {task['repeat'].lower()}" if task.get("repeat") else ""
    return f"{task['title']} ({describe_due(task['dueDate'], now)}, {priority} priority{every})"


def for_briefing(url: str, now: datetime, viewer: str | None = None) -> str:
    """Tasks due by today and habits still to do."""
    tracker = Tracker(url, viewer)
    due = [t for t in tracker.open_tasks() if t["dueDate"] and t["dueDate"][:10] <= f"{now:%Y-%m-%d}"]
    habits = [h["name"] for h in tracker.habits() if not h["completedToday"]]
    return (
        f"TASKS due today or overdue:\n{chr(10).join(f'- {task_line(t, now)}' for t in due) or 'none'}\n\n"
        f"HABITS still to do today:\n{chr(10).join(f'- {h}' for h in habits) or 'none'}"
    )


def due_items(url: str, start: datetime, end: datetime) -> list[tuple[str, str, str | None, datetime]]:
    """What falls due between two local times: (source, words, owner, when).

    Open tasks with a due date and notes with a reminder date. A date without a time counts from 9.
    """
    tracker = Tracker(url)
    entries = [("task", t, t.get("dueDate"), f"{t['title']} is due") for t in tracker.open_tasks()]
    entries += [("note", n, n.get("reminderDate"), n["title"]) for n in tracker.notes()]
    found = []
    for kind, entry, value, words in entries:
        if not value:
            continue
        due = datetime.fromisoformat(value)
        if due.time() == time.min:
            due = due.replace(hour=9)
        if start <= due <= end:
            owner = entry.get("owner")
            found.append((f"{kind}:{entry['id']}:{due:%Y%m%d%H%M}:{owner or ''}"[:120], words, owner, due))
    return found


def tracker_tools(url: str, viewer_for: Callable[[str | None], str | None] = lambda person: None) -> list:
    """Tools for the model, or none if the tracker is off or OpenJarvis is missing.

    `viewer_for` turns the id of a profile into the `viewer` of a Tracker.
    """
    if not url:
        return []
    try:
        from openjarvis.core.types import ToolResult
        from openjarvis.tools._stubs import BaseTool, ToolSpec
    except ImportError:
        return []

    def tool(name: str, description: str, properties: dict, required: list[str], run) -> BaseTool:
        class TrackerTool(BaseTool):
            tool_id = name
            owner: str | None = None  # the profile, set for each question by the provider

            @property
            def spec(self) -> ToolSpec:
                parameters = {"type": "object", "properties": properties, "required": required}
                return ToolSpec(name=name, description=description, parameters=parameters, category="productivity")

            def execute(self, **params) -> ToolResult:
                try:
                    return ToolResult(tool_name=name, content=run(Tracker(url, viewer_for(self.owner)), **params), success=True)
                except (TrackerError, ValueError, TypeError) as e:
                    return ToolResult(tool_name=name, content=f"Failed, nothing was changed: {e}", success=False)

        return TrackerTool()

    def whose(tracker: Tracker, entry: dict) -> str:
        return "" if tracker.viewer is None or entry.get("owner") else " (shared)"

    def show(tracker: Tracker, what: str) -> str:
        now = datetime.now()
        if what == "open_tasks":
            lines = [f"task {t['id']}: {task_line(t, now)}{whose(tracker, t)}" for t in tracker.open_tasks()]
        elif what == "finished_tasks":
            lines = [f"{t['title']} (finished {t['updatedAt'][:10]}){whose(tracker, t)}" for t in tracker.finished_tasks()[:30]]
        elif what == "habits":
            lines = [
                f"habit {h['id']}: {h['name']} ({'done' if h['completedToday'] else 'not done'} today, "
                f"streak {h['currentStreak']} days){whose(tracker, h)}"
                for h in tracker.habits()
            ]
        elif what == "notes":
            lines = [
                f"{n['createdAt'][:10]} {n['title']}{whose(tracker, n)}: {(n['content'] or '')[:300]}"
                for n in tracker.notes()[:40]
            ]
        else:
            raise ValueError(f"unknown list {what}")
        return "\n".join(lines) or "The list is empty."

    def text_of(value: str, limit: int = 255) -> str:
        value = value.strip()
        if not 1 <= len(value) <= limit:
            raise ValueError(f"it needs 1 to {limit} characters of text")
        return value

    def add_task(
        tracker: Tracker, title: str, due: str = "", priority: int = 1, description: str = "", shared: bool = False,
        repeat: str = "",
    ) -> str:
        if not 1 <= int(priority) <= 5:
            raise ValueError("priority must be 1 to 5")
        task = tracker.add_task(text_of(title), parse_due(due), int(priority), description, shared, repeat)
        return f"Added task {task['id']}: {task_line(task, datetime.now())}{whose(tracker, task)}"

    def add_note(
        tracker: Tracker, title: str, content: str = "", category: str = "General", shared: bool = False
    ) -> str:
        category = category if category in NOTE_CATEGORIES else "General"
        note = tracker.add_note(text_of(title), content, category, shared)
        return f"Added the note \"{note['title']}\"{whose(tracker, note)}"

    def add_habit(tracker: Tracker, name: str, shared: bool = False) -> str:
        habit = tracker.add_habit(text_of(name), "General", shared)
        return f"Added habit {habit['id']}: {habit['name']}{whose(tracker, habit)}"

    def complete(tracker: Tracker, kind: str, id: int) -> str:
        if kind == "task":
            return f"Completed the task \"{tracker.complete_task(int(id))['title']}\""
        if kind == "habit":
            habit = tracker.complete_habit(int(id))
            return f"Marked \"{habit['name']}\" as done today, streak {habit['currentStreak']} days"
        raise ValueError("kind must be task or habit")

    string = {"type": "string"}
    shared = {"type": "boolean", "description": "True only if it is for the whole household, not just the person asking"}
    return [
        tool("tracker_list", "Read the user's tasks, habits or notes. Shows the ids that tracker_complete needs.",
             {"what": {"type": "string", "enum": ["open_tasks", "finished_tasks", "habits", "notes"]}}, ["what"], show),
        tool("tracker_add_task", "Add a task to the user's to-do list.",
             {"title": string,
              "due": {"type": "string", "description": "Only if the user gave one. Local, e.g. 2026-12-31 or 2026-12-31T17:30"},
              "priority": {"type": "integer", "description": "1 very low (default), 2 low, 3 medium, 4 high, 5 critical"},
              "description": string, "shared": shared,
              "repeat": {"type": "string", "enum": ["daily", "weekly", "monthly", "yearly"],
                         "description": "Only for something that comes round again, such as a bill"}},
             ["title"], add_task),
        tool("tracker_add_note", "Save a note for the user.",
             {"title": string, "content": string, "category": {"type": "string", "enum": list(NOTE_CATEGORIES)},
              "shared": shared},
             ["title", "content"], add_note),
        tool("tracker_add_habit", "Add a daily habit to track.", {"name": string, "shared": shared}, ["name"], add_habit),
        tool("tracker_complete", "Mark a task as completed, or a habit as done today.",
             {"kind": {"type": "string", "enum": ["task", "habit"]}, "id": {"type": "integer"}}, ["kind", "id"], complete),
    ]  # fmt: skip


GUIDANCE = (
    "The user's tasks, habits and notes are in their Daily Activity Tracker; use the tracker_ tools for them. "
    "Before completing something, find its id with tracker_list, and ask which one is meant if several could be. "
    "Only add or complete what the user asked for in their own message. You can't delete or change entries: say that "
    "the user can do it in the tracker. If several people use you, each has their own entries besides the shared ones, "
    "and you only see those of whoever is asking. set_reminder is for being told at a certain time, tracker_add_task for to-dos."
)
