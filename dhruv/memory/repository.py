"""Repository: all reads/writes to conversations, messages, and search index.

Kept as a thin, explicit data-access layer so the orchestrator and API
never touch SQLAlchemy sessions directly — every write here is one unit
that also updates the FTS index in the same transaction.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select, text, update

from dhruv.storage.database import Database
from dhruv.storage.models import Conversation, Message, ToolExecution


@dataclass
class RetrievalResult:
    text: str
    source_type: str
    source_id: str
    conversation_id: str
    timestamp: datetime
    relevance: float


class MemoryRepository:
    def __init__(self, db: Database):
        self.db = db

    # ---- conversations ------------------------------------------------

    def create_conversation(self, project: str = "default", title: str | None = None) -> Conversation:
        with self.db.session() as s:
            conv = Conversation(project=project, title=title)
            s.add(conv)
            s.flush()
            s.refresh(conv)
            s.expunge(conv)
            return conv

    def get_conversation(self, conversation_id: str) -> Conversation | None:
        with self.db.session() as s:
            conv = s.get(Conversation, conversation_id)
            if conv is None:
                return None
            _ = [m.content for m in conv.messages]  # force-load before expunge
            s.expunge_all()
            return conv

    def delete_conversation(self, conversation_id: str) -> bool:
        with self.db.session() as s:
            conv = s.get(Conversation, conversation_id)
            if conv is None:
                return False
            if not self.db.is_postgres:
                s.execute(text("DELETE FROM messages_fts WHERE conversation_id = :id"), {"id": conversation_id})
            s.delete(conv)
            return True

    def share_conversation(self, conversation_id: str, project: str) -> bool:
        with self.db.session() as s:
            changed = s.execute(
                update(Conversation)
                .where(Conversation.id == conversation_id)
                .values(project=project, updated_at=Conversation.updated_at)  # it keeps its place in the list
            )
            return changed.rowcount == 1

    def delete_project(self, project: str) -> None:
        for conversation in self.list_conversations(project, limit=None):
            self.delete_conversation(conversation.id)

    def list_conversations(self, project: str | Sequence[str] | None = None, limit: int | None = 50) -> list[Conversation]:
        with self.db.session() as s:
            stmt = select(Conversation).order_by(Conversation.updated_at.desc()).limit(limit)
            if project:
                stmt = stmt.where(Conversation.project.in_(_several(project)))
            rows = list(s.scalars(stmt))
            s.expunge_all()
            return rows

    def most_recent_conversation(self, project: str = "default") -> Conversation | None:
        rows = self.list_conversations(project=project, limit=1)
        return rows[0] if rows else None

    # ---- messages -------------------------------------------------------

    def add_message(self, conversation_id: str, role: str, content: str) -> Message:
        with self.db.session() as s:
            msg = Message(conversation_id=conversation_id, role=role, content=content)
            s.add(msg)
            s.flush()
            if not self.db.is_postgres:  # there the index follows the messages by itself
                s.execute(
                    text(
                        "INSERT INTO messages_fts (message_id, conversation_id, content) "
                        "VALUES (:mid, :cid, :content)"
                    ),
                    {"mid": msg.id, "cid": conversation_id, "content": content},
                )
            conv = s.get(Conversation, conversation_id)
            if conv is not None:
                conv.updated_at = msg.created_at
            s.refresh(msg)
            s.expunge(msg)
            return msg

    def get_messages(self, conversation_id: str) -> list[Message]:
        with self.db.session() as s:
            stmt = (
                select(Message)
                .where(Message.conversation_id == conversation_id)
                .order_by(Message.created_at)
            )
            rows = list(s.scalars(stmt))
            s.expunge_all()
            return rows

    # ---- tool audit log ---------------------------------------------------

    def record_tool_call(self, conversation_id: str, tool_name: str, arguments: dict) -> None:
        """Log a read-only (level 0) tool call, which needs no approval."""
        with self.db.session() as s:
            s.add(
                ToolExecution(
                    conversation_id=conversation_id,
                    tool_name=tool_name,
                    arguments_json=json.dumps(arguments, default=str),
                    risk_level=0,
                    approved=True,
                    status="executed",
                )
            )

    # ---- retrieval --------------------------------------------------------

    def search_messages(self, query: str, project: str | Sequence[str] | None = None, limit: int = 5) -> list[RetrievalResult]:
        """Full-text search over historical messages, best matches first.

        Every result carries the source conversation/message id and a
        timestamp so answers built from it stay traceable, per the design
        spec's retrieval contract.
        """
        terms = query.replace('"', " ").replace("\0", " ").split()
        if not terms:
            return []
        params = {"limit": limit}
        if self.db.is_postgres:
            terms = terms[:200]  # each one is a parameter
            params |= {f"t{i}": term for i, term in enumerate(terms)}
            any_term = " || ".join(f"phraseto_tsquery('simple', :t{i})" for i in range(len(terms)))
            sql = f"""
                SELECT m.id, m.conversation_id, m.content, m.created_at,
                       -ts_rank_cd(to_tsvector('simple', m.content), q.any_term) AS rank
                FROM (SELECT {any_term} AS any_term) q
                JOIN messages m ON to_tsvector('simple', m.content) @@ q.any_term
                JOIN conversations c ON c.id = m.conversation_id
                WHERE true"""
        else:
            params["q"] = " OR ".join(f'"{term}"' for term in terms)
            sql = """
                SELECT m.id, m.conversation_id, m.content, m.created_at, bm25(messages_fts) AS rank
                FROM messages_fts
                JOIN messages m ON m.id = messages_fts.message_id
                JOIN conversations c ON c.id = m.conversation_id
                WHERE messages_fts MATCH :q"""
        if project:
            projects = {f"p{i}": name for i, name in enumerate(_several(project))}
            sql += f" AND c.project IN ({', '.join(f':{p}' for p in projects)})"
            params |= projects
        with self.db.session() as s:
            rows = s.execute(text(sql + " ORDER BY rank LIMIT :limit"), params).all()
        return [
            RetrievalResult(
                text=row.content,
                source_type="conversation",
                source_id=row.id,
                conversation_id=row.conversation_id,
                timestamp=_parse_timestamp(row.created_at),
                relevance=round(1.0 / (1.0 + abs(row.rank)), 3),  # both ranks are negative, and lower is better
            )
            for row in rows
        ]


def _several(project: str | Sequence[str]) -> list[str]:
    return [project] if isinstance(project, str) else list(project)


def _parse_timestamp(value) -> datetime:
    """Raw `text()` queries skip SQLAlchemy's type decoding, so SQLite hands
    back created_at as a plain string (e.g. "2026-08-04 18:13:00.123456+00:00")
    instead of a datetime. Parse it here so callers always get a real datetime.
    """
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(value)

