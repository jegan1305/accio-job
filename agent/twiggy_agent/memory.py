"""Thread-safe, tenant-isolated IN-MEMORY multi-turn conversation memory.

Memory is strictly keyed by (user_id, thread_id) so one authenticated user can
never read, continue, or confirm another user's conversation thread.

IMPORTANT LIMITATIONS (Non-Persistent):
  - Conversation state is stored strictly in local Python process memory.
  - All conversation history, follow-up context, and pending chat preview refs
    are LOST on server restart or reload (underlying orders/carts/confirmations
    in PostgreSQL remain durable).
  - Multi-worker / multi-replica deployments DO NOT share this store across
    processes; sticky routing or an external persistent checkpointer (e.g.,
    PostgreSQL-backed LangGraph checkpointer or Redis) is required for scale-out.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4


@dataclass
class ConversationRecord:
    messages: list[dict[str, str]] = field(default_factory=list)
    last_intent: dict[str, Any] = field(default_factory=dict)
    last_candidates: list[dict[str, Any]] = field(default_factory=list)
    last_restaurant_id: str | None = None
    last_dish_id: str | None = None
    last_order_id: str | None = None
    pending_confirmation_token: str | None = None
    pending_confirmation_state: str = "none"
    pending_preview: dict[str, Any] | None = None
    pending_total_amount: int | None = None

    def snapshot_context(self) -> dict[str, Any]:
        return {
            "last_intent": dict(self.last_intent),
            "last_candidates": list(self.last_candidates[:5]),
            "last_restaurant_id": self.last_restaurant_id,
            "last_dish_id": self.last_dish_id,
            "last_order_id": self.last_order_id,
            "pending_confirmation_token": self.pending_confirmation_token,
            "pending_confirmation_state": self.pending_confirmation_state,
            "pending_preview": dict(self.pending_preview) if self.pending_preview else None,
            "pending_total_amount": self.pending_total_amount,
        }


class ConversationStore:
    """In-memory tenant-isolated store for multi-turn agent state."""

    def __init__(self, max_messages_per_thread: int = 30) -> None:
        self._lock = threading.Lock()
        self._threads: dict[tuple[str, str], ConversationRecord] = {}
        self._max_messages = max_messages_per_thread

    @staticmethod
    def ensure_thread_id(thread_id: str | None) -> str:
        if thread_id and thread_id.strip():
            return thread_id.strip()[:80]
        return f"thr_{uuid4().hex}"

    def get(self, user_id: str, thread_id: str) -> ConversationRecord:
        key = (str(user_id), str(thread_id))
        with self._lock:
            rec = self._threads.get(key)
            if rec is None:
                return ConversationRecord()
            # Return a shallow copy snapshot for thread safety
            return ConversationRecord(
                messages=list(rec.messages),
                last_intent=dict(rec.last_intent),
                last_candidates=list(rec.last_candidates),
                last_restaurant_id=rec.last_restaurant_id,
                last_dish_id=rec.last_dish_id,
                last_order_id=rec.last_order_id,
                pending_confirmation_token=rec.pending_confirmation_token,
                pending_confirmation_state=rec.pending_confirmation_state,
                pending_preview=dict(rec.pending_preview) if rec.pending_preview else None,
                pending_total_amount=rec.pending_total_amount,
            )

    def save_turn(
        self,
        *,
        user_id: str,
        thread_id: str,
        user_message: str,
        assistant_message: str,
        last_intent: dict[str, Any] | None = None,
        last_candidates: list[dict[str, Any]] | None = None,
        last_restaurant_id: str | None = None,
        last_dish_id: str | None = None,
        last_order_id: str | None = None,
        pending_confirmation_token: str | None = None,
        pending_confirmation_state: str = "none",
        pending_preview: dict[str, Any] | None = None,
        pending_total_amount: int | None = None,
    ) -> None:
        key = (str(user_id), str(thread_id))
        with self._lock:
            rec = self._threads.setdefault(key, ConversationRecord())
            rec.messages.append({"role": "user", "content": user_message})
            rec.messages.append({"role": "assistant", "content": assistant_message})
            if len(rec.messages) > self._max_messages:
                rec.messages = rec.messages[-self._max_messages :]
            if last_intent is not None:
                rec.last_intent = dict(last_intent)
            if last_candidates is not None:
                rec.last_candidates = list(last_candidates[:5])
            if last_restaurant_id is not None:
                rec.last_restaurant_id = last_restaurant_id
            if last_dish_id is not None:
                rec.last_dish_id = last_dish_id
            if last_order_id is not None:
                rec.last_order_id = last_order_id
            rec.pending_confirmation_token = pending_confirmation_token
            rec.pending_confirmation_state = pending_confirmation_state
            rec.pending_preview = dict(pending_preview) if pending_preview else None
            rec.pending_total_amount = pending_total_amount

    def clear_user(self, user_id: str) -> None:
        uid = str(user_id)
        with self._lock:
            for key in [k for k in self._threads if k[0] == uid]:
                del self._threads[key]
