"""Version 0.1 orchestrator: the narrow milestone only.

Loop implemented here:
  1. Receive text input for a conversation (creating one if needed).
  2. Retrieve relevant prior context via full-text search over history.
  3. Build the message list (system + retrieved context + recent turns + new input).
  4. Call the configured model provider.
  5. Persist both the user message and the assistant reply.
  6. Return the reply.

Tool selection happens inside the OpenJarvis provider, limited to read-only
tools; this loop only logs the calls. Risk classification and approvals
(sections 7-10 of the design spec) are out of scope until Phase 5.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from dhruv.assistants import Assistant
from dhruv.memory.repository import MemoryRepository, RetrievalResult
from dhruv.models.provider import ChatMessage, ModelProvider
from dhruv.profiles import is_private

SYSTEM_PROMPT = (
    "You are {name}, a local-first personal assistant. Be direct and concise. "
    "If context from prior conversations is provided below, use it to answer "
    "accurately and mention when you are drawing on something discussed before."
)

# Shown on the face. apps/web/js/faces.js draws each one.
MOODS = ("neutral", "happy", "laughing", "excited", "caring", "sad", "worried", "surprised", "confused")
MOOD_PROMPT = (
    "You have a face. Start every final reply with the expression that fits the user's message and your answer, "
    f"in square brackets, one of: {', '.join(MOODS)}. Example: [happy] You're welcome! "
    "Use neutral for plain facts, caring when the user is having a hard time. Never mention the tag."
)
_MOOD_TAG = re.compile(rf"\s*\[({'|'.join(MOODS)})\]\s*", re.IGNORECASE)


def split_mood(reply: str) -> tuple[str, str]:
    """Take the leading "[happy]" off a reply."""
    if tag := _MOOD_TAG.match(reply):
        return tag[1].lower(), reply[tag.end() :]
    return "neutral", reply

MAX_RECENT_MESSAGES = 20


@dataclass
class ChatResult:
    conversation_id: str
    message_id: str  # of the user's message
    reply: str
    mood: str
    provider: str
    model: str
    sources: list[RetrievalResult]
    tools_used: list[str]


class Orchestrator:
    def __init__(self, repository: MemoryRepository, provider: ModelProvider, assistant: Assistant):
        self.repository = repository
        self.provider = provider
        self.assistant = assistant

    async def chat(
        self,
        text: str,
        conversation_id: str | None = None,
        project: str = "default",
        visible: list[str] | None = None,
        about: str = "",
    ) -> ChatResult:
        """`project` is for a new chat, `visible` are all those it may draw on, and `about` says who is asking."""
        visible = visible or [project]
        conversation = (
            self.repository.get_conversation(conversation_id)
            if conversation_id
            else None
        )
        if conversation and is_private(conversation.project) and conversation.project not in visible:
            conversation = None  # somebody else's
        if conversation is None:
            conversation = self.repository.create_conversation(project=project, title=text[:60])

        sources = self.repository.search_messages(text, project=visible, limit=4)
        history = self.repository.get_messages(conversation.id)[-MAX_RECENT_MESSAGES:]

        system = [SYSTEM_PROMPT.format(name=self.assistant.name), about, self.assistant.instruction, MOOD_PROMPT]
        messages = [ChatMessage(role="system", content="\n\n".join(filter(None, system)))]
        if sources:
            context_block = "\n".join(
                f"- ({r.timestamp.isoformat()}) {r.text}" for r in sources
            )
            messages.append(
                ChatMessage(
                    role="system",
                    content=f"Relevant prior context (cite by date if you use it):\n{context_block}",
                )
            )
        for m in history:
            messages.append(ChatMessage(role=m.role, content=m.content))
        messages.append(ChatMessage(role="user", content=text))

        question = self.repository.add_message(conversation.id, "user", text)
        response = await self.provider.generate(messages)
        for call in response.tool_calls:
            self.repository.record_tool_call(conversation.id, call.name, call.arguments)
        mood, reply = split_mood(response.content)
        self.repository.add_message(conversation.id, "assistant", reply)

        return ChatResult(
            conversation_id=conversation.id,
            message_id=question.id,
            reply=reply,
            mood=mood,
            provider=response.provider,
            model=response.model,
            sources=sources,
            tools_used=[call.name for call in response.tool_calls],
        )
