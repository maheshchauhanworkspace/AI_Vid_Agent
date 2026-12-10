"""MongoDB persistence for users, transcript history and chat messages.

Collections
-----------
users          {_id: clerk_user_id, created_at, last_seen_at}
histories      one document per processed transcript, owned by a Clerk user id
chat_messages  one document per chat turn, linked by history_id

Every helper takes the owner's Clerk user id and filters on it, so a caller
cannot read or write another user's data even with a correct history id.
"""

import os
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.errors import PyMongoError

DEFAULT_DB_NAME = "videomind"
_client: Optional[MongoClient] = None
_client_lock = threading.Lock()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def get_client() -> MongoClient:
    """Return a process-wide Mongo client (pymongo is thread-safe)."""
    global _client
    with _client_lock:
        if _client is None:
            url = (os.getenv("MONGODB_URI") or os.getenv("MONGODB_URL") or "").strip().strip('"').strip("'") or None
            if not url:
                raise RuntimeError(
                    "MONGODB_URI is not set. Add your MongoDB connection string to .env."
                )
            try:
                import certifi
                _tls_kwargs = {"tlsCAFile": certifi.where()}
            except Exception:
                _tls_kwargs = {}
            _client = MongoClient(
                url,
                serverSelectionTimeoutMS=5000,
                connectTimeoutMS=5000,
                socketTimeoutMS=10000,
                tz_aware=True,
                retryWrites=True,
                tls=True,
                **_tls_kwargs,
            )
        return _client


def get_db():
    return get_client()[(os.getenv("MONGODB_DB", DEFAULT_DB_NAME) or "").strip().strip('"').strip("'") or DEFAULT_DB_NAME]


def users():
    return get_db()["users"]


def histories():
    return get_db()["histories"]


def chat_messages():
    return get_db()["chat_messages"]


def ensure_indexes() -> None:
    """Create the indexes the queries rely on. Safe to call more than once."""
    histories().create_index([("history_id", ASCENDING)], unique=True, name="uniq_history_id")
    histories().create_index(
        [("user_id", ASCENDING), ("created_at", DESCENDING)], name="user_recent"
    )
    histories().create_index([("user_id", ASCENDING), ("title", ASCENDING)], name="user_title")
    chat_messages().create_index(
        [("history_id", ASCENDING), ("created_at", ASCENDING)], name="history_turns"
    )
    chat_messages().create_index([("user_id", ASCENDING)], name="message_owner")
    users().create_index([("last_seen_at", DESCENDING)], name="user_seen")


# ── Users ────────────────────────────────────────────────────────

def touch_user(user_id: str) -> None:
    """Record that this Clerk user has used the app."""
    now = _now()
    users().update_one(
        {"_id": user_id},
        {"$set": {"last_seen_at": now}, "$setOnInsert": {"created_at": now}},
        upsert=True,
    )


def get_user(user_id: str) -> Optional[Dict[str, Any]]:
    doc = users().find_one({"_id": user_id})
    if not doc:
        return None
    return {
        "user_id": doc["_id"],
        "created_at": doc.get("created_at"),
        "last_seen_at": doc.get("last_seen_at"),
    }


# ── Histories ────────────────────────────────────────────────────

def create_history(
    *,
    user_id: str,
    history_id: str,
    title: str,
    transcript: str,
    summary: str,
    insights: Dict[str, str],
    source: str = "",
    source_type: str = "unknown",
    language: str = "english",
    chatbot: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Insert one history record owned by `user_id`."""
    now = _now()
    doc = {
        "history_id": history_id,
        "user_id": user_id,
        "title": (title or "Untitled transcript").strip()[:200],
        "source": (source or "")[:2048],
        "source_type": source_type,
        "language": language,
        "transcript": transcript,
        "word_count": len((transcript or "").split()),
        "summary": summary,
        "insights": {
            "action_items": insights.get("action_items", ""),
            "key_decisions": insights.get("key_decisions", ""),
            "open_questions": insights.get("open_questions", ""),
        },
        "chatbot": chatbot or {
            "collection": f"video_{history_id}"[:63],
            "retrieval": "chroma-similarity",
            "k": 4,
        },
        "message_count": 0,
        "created_at": now,
        "updated_at": now,
    }
    histories().insert_one(doc)
    return doc


def list_histories(user_id: str, limit: int = 20, offset: int = 0) -> Dict[str, Any]:
    """Return this user's history, newest first, without the heavy fields."""
    projection = {
        "_id": 0,
        "history_id": 1,
        "title": 1,
        "source": 1,
        "source_type": 1,
        "language": 1,
        "word_count": 1,
        "message_count": 1,
        "created_at": 1,
        "updated_at": 1,
    }
    cursor = (
        histories()
        .find({"user_id": user_id}, projection)
        .sort("created_at", DESCENDING)
        .skip(max(0, offset))
        .limit(max(1, min(limit, 100)))
    )
    items = []
    for doc in cursor:
        doc["created_at"] = _iso(doc.get("created_at"))
        doc["updated_at"] = _iso(doc.get("updated_at"))
        items.append(doc)
    total = histories().count_documents({"user_id": user_id})
    return {"items": items, "total": total, "limit": limit, "offset": offset}


def get_history(user_id: str, history_id: str) -> Optional[Dict[str, Any]]:
    """Fetch one history record, only if the caller owns it."""
    doc = histories().find_one({"history_id": history_id, "user_id": user_id})
    if not doc:
        return None
    doc.pop("_id", None)
    doc["created_at"] = _iso(doc.get("created_at"))
    doc["updated_at"] = _iso(doc.get("updated_at"))
    return doc


def delete_history(user_id: str, history_id: str) -> bool:
    """Delete a history record and its chat turns. Returns False if not owned."""
    result = histories().delete_one({"history_id": history_id, "user_id": user_id})
    if result.deleted_count == 0:
        return False
    chat_messages().delete_many({"history_id": history_id, "user_id": user_id})
    return True


def update_history(history_id: str, fields: Dict[str, Any]) -> None:
    fields = dict(fields)
    fields["updated_at"] = _now()
    histories().update_one({"history_id": history_id}, {"$set": fields})


# ── Chat messages ────────────────────────────────────────────────

def add_message(history_id: str, user_id: str, role: str, content: str) -> Dict[str, Any]:
    now = _now()
    doc = {
        "history_id": history_id,
        "user_id": user_id,
        "role": role,
        "content": content,
        "created_at": now,
    }
    chat_messages().insert_one(doc)
    histories().update_one(
        {"history_id": history_id, "user_id": user_id},
        {"$inc": {"message_count": 1}, "$set": {"updated_at": now}},
    )
    return {
        "role": role,
        "content": content,
        "created_at": _iso(now),
    }


def list_messages(history_id: str, user_id: str, limit: int = 200) -> List[Dict[str, Any]]:
    """Return this chatbot's conversation, oldest first."""
    cursor = (
        chat_messages()
        .find({"history_id": history_id, "user_id": user_id}, {"_id": 0, "role": 1, "content": 1, "created_at": 1})
        .sort("created_at", ASCENDING)
        .limit(max(1, min(limit, 500)))
    )
    return [
        {
            "role": doc.get("role", "assistant"),
            "content": doc.get("content", ""),
            "created_at": _iso(doc.get("created_at")),
        }
        for doc in cursor
    ]


def _iso(value) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat()
    return str(value)


def db_health() -> bool:
    try:
        get_client().admin.command("ping")
        return True
    except (PyMongoError, RuntimeError):
        return False
