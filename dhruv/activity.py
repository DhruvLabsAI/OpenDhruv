"""The activity log behind the Stats page. It stays in the local database.

It holds no chat text: questions point to their message, so deleting a chat
also removes its text from the log.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from statistics import median

from sqlalchemy import delete, func, select

from dhruv.storage.database import Database
from dhruv.storage.models import Activity, Conversation, Message, Reminder

KEEP = timedelta(days=90)


class ActivityLog:
    def __init__(self, db: Database):
        self.db = db
        with db.session() as s:
            s.execute(delete(Activity).where(Activity.at < datetime.now(UTC) - KEEP))

    def add(self, kind: str, **values) -> None:
        with self.db.session() as s:
            s.add(Activity(kind=kind, **values))

    def clear(self) -> None:
        with self.db.session() as s:
            s.execute(delete(Activity))

    def entries(self, limit: int, hidden: set[str] | None = None, person: str | None = None) -> list[dict]:
        """Newest first. Text from `hidden` projects is left out, and so are reminders of others than `person`."""
        with self.db.session() as s:
            rows = s.execute(
                select(Activity, Message.content, Message.conversation_id, Reminder.text, Conversation.project, Reminder.owner)
                .outerjoin(Message, (Activity.kind == "question") & (Message.id == Activity.subject_id))
                .outerjoin(Conversation, Conversation.id == Message.conversation_id)
                .outerjoin(Reminder, Activity.kind.like("reminder%") & (Reminder.id == Activity.subject_id))
                .order_by(Activity.at.desc())
                .limit(limit)
            ).all()
            return [
                {
                    "at": a.at.replace(tzinfo=UTC),  # SQLite drops the zone
                    "kind": a.kind, "assistant": a.assistant, "spoken": a.spoken, "ok": a.ok,
                    "seconds": a.seconds, "detail": a.detail, "text": (question or reminder) if ok else ("Private" if question or reminder else None),
                    "conversation_id": conversation_id if ok else None,
                }
                for a, question, conversation_id, reminder, project, owner in rows
                for ok in [hidden is None or (project not in hidden and owner in (None, person))]
            ]  # fmt: skip

    def totals(self) -> dict:
        midnight = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
        asked = Activity.kind.in_(("question", "briefing"))
        with self.db.session() as s:
            count = lambda *where: s.scalar(select(func.count()).select_from(Activity).where(*where))
            times = list(s.scalars(select(Activity.seconds).where(asked, Activity.ok, Activity.seconds.is_not(None))))
            since = s.scalar(select(func.min(Activity.at)))
            return {
                "since": since.replace(tzinfo=UTC) if since else None,
                "today": count(asked, Activity.at >= midnight.astimezone(UTC)),
                "week": count(asked, Activity.at >= (midnight - timedelta(days=6)).astimezone(UTC)),
                "questions": count(asked),
                "spoken": count(asked, Activity.spoken),
                "failed": count(Activity.ok.is_(False)),
                "answer_seconds": round(median(times), 1) if times else None,
            }
