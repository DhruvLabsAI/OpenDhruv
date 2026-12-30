"""Reminders: storage, plus the tool that lets Dhruv set one from a chat."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import delete, select, update

from dhruv.storage.database import Database
from dhruv.storage.models import Reminder

MAX_TEXT = 300


class ReminderError(ValueError):
    """The reminder is not valid; the message is shown to the user or the model."""


class ReminderStore:
    def __init__(self, db: Database):
        self.db = db

    def add(self, text: str, due_at: datetime, owner: str | None = None) -> Reminder:
        """`due_at` without a time zone is taken as local time."""
        text = text.strip()
        if not text or len(text) > MAX_TEXT:
            raise ReminderError(f"A reminder needs 1 to {MAX_TEXT} characters of text")
        due_at = due_at.astimezone(UTC)
        if due_at <= datetime.now(UTC):
            raise ReminderError("That time has already passed")
        with self.db.session() as s:
            reminder = Reminder(text=text, due_at=due_at, owner=owner)
            s.add(reminder)
            s.flush()
            return reminder

    def list(self) -> list[Reminder]:
        with self.db.session() as s:
            rows = list(s.scalars(select(Reminder).where(Reminder.dismissed.is_(False)).order_by(Reminder.due_at)))
        for row in rows:
            row.due_at = row.due_at.replace(tzinfo=UTC)  # SQLite drops the zone
        return rows

    def share(self, reminder_id: str) -> bool:
        with self.db.session() as s:
            changed = s.execute(update(Reminder).where(Reminder.id == reminder_id).values(owner=None))
            return changed.rowcount == 1

    def delete_of(self, owner: str) -> None:
        with self.db.session() as s:
            s.execute(delete(Reminder).where(Reminder.owner == owner))

    def mirror(self, wanted: dict[str, tuple[str, datetime, str | None]]) -> None:
        """Make the reminders that stand for tracker entries match `wanted`: source to (text, due, owner).

        One that was announced or dismissed is remembered, so that it doesn't come back.
        """
        with self.db.session() as s:
            have = {r.source: r for r in s.scalars(select(Reminder).where(Reminder.source.is_not(None)))}
            for source, row in have.items():
                if source in wanted:
                    row.text = wanted[source][0][:MAX_TEXT]
                elif row.announced:
                    row.dismissed = True  # kept, as the activity log shows its text
                else:
                    s.delete(row)
            for source, (words, due, owner) in wanted.items():
                if source not in have:
                    s.add(Reminder(text=words[:MAX_TEXT], due_at=due.astimezone(UTC), owner=owner, source=source))

    def claim(self, reminder_id: str) -> bool:
        """True for the first caller once due, so only one open screen announces it."""
        with self.db.session() as s:
            result = s.execute(
                update(Reminder)
                .where(
                    Reminder.id == reminder_id,
                    Reminder.announced.is_(False),
                    Reminder.due_at <= datetime.now(UTC),
                )
                .values(announced=True)
            )
            return result.rowcount == 1

    def delete(self, reminder_id: str) -> bool:
        with self.db.session() as s:
            reminder = s.get(Reminder, reminder_id)
            if reminder is None or reminder.dismissed:
                return False
            if reminder.source:  # or the next look at the tracker would bring it back
                reminder.announced = reminder.dismissed = True
            else:
                s.delete(reminder)
            return True


def reminder_tools(store: ReminderStore) -> list:
    """The set_reminder tool, or nothing if OpenJarvis is not installed."""
    try:
        from openjarvis.core.types import ToolResult
        from openjarvis.tools._stubs import BaseTool, ToolSpec
    except ImportError:
        return []

    class SetReminderTool(BaseTool):
        tool_id = "set_reminder"
        owner: str | None = None  # set for each question by the provider

        @property
        def spec(self) -> ToolSpec:
            return ToolSpec(
                name="set_reminder",
                description="Set a reminder that Dhruv will show and say aloud at the given time.",
                parameters={
                    "type": "object",
                    "properties": {
                        "text": {"type": "string", "description": "What to remind the user of"},
                        "due": {"type": "string", "description": "Local date and time, e.g. 2026-12-31T17:30"},
                    },
                    "required": ["text", "due"],
                },
                category="productivity",
            )

        def execute(self, **params) -> ToolResult:
            try:
                due = datetime.fromisoformat(str(params.get("due", "")))
                store.add(str(params.get("text", "")), due, self.owner)
            except ValueError as e:  # includes ReminderError
                return ToolResult(tool_name="set_reminder", content=f"Not set: {e}", success=False)
            return ToolResult(tool_name="set_reminder", content=f"Reminder set for {due:%A %d %B, %H:%M}", success=True)

    return [SetReminderTool()]
