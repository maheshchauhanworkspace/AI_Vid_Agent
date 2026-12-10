import threading
from typing import Any, Dict, List, Optional

from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate

from core.llm import get_llm as _get_llm
from core.vector_store import (
    build_vector_store,
    collection_exists,
    delete_vector_store,
    get_retriever,
    load_vector_store,
)

NO_CONTEXT_MESSAGE = (
    "I couldn't find anything about that in this transcript. "
    "Try asking about something the speaker actually said."
)

SYSTEM_PROMPT = (
    "You are an AI assistant answering questions about ONE specific video or "
    "audio transcript.\n"
    "Answer only from the transcript context below. Do not use outside "
    "knowledge and do not describe any other video.\n"
    "If the context does not contain the answer, say clearly that the "
    "transcript does not cover it.\n"
    "Keep the answer short, factual and grounded in the transcript. Quote the "
    "speaker only when it helps.\n\n"
    "Conversation so far (oldest first, may be empty):\n{conversation}\n\n"
    "Transcript context:\n{context}"
)

# Only the most recent turns are sent back to the model, to keep prompts small.
HISTORY_TURNS = 6
MAX_TURN_CHARS = 600


def get_llm():
    return _get_llm(temperature=0.3)


def format_docs(docs) -> str:
    """Combine retrieved document chunks into a single context string."""
    return "\n\n".join(doc.page_content for doc in docs)


def format_history(chat_history: Optional[List[Dict[str, Any]]]) -> str:
    """Render prior chat turns as plain text for the prompt."""
    if not chat_history:
        return "(no previous messages)"
    lines = []
    for turn in chat_history[-HISTORY_TURNS:]:
        role = "User" if str(turn.get("role")) == "user" else "Assistant"
        text = str(turn.get("content") or "").strip()
        if not text:
            continue
        if len(text) > MAX_TURN_CHARS:
            text = text[:MAX_TURN_CHARS] + "…"
        lines.append(f"{role}: {text}")
    return "\n".join(lines) if lines else "(no previous messages)"


class TranscriptChat:
    """A chatbot bound to exactly one transcript's vector index."""

    def __init__(self, vector_store, history_id: Optional[str] = None):
        self.history_id = history_id
        self.retriever = get_retriever(vector_store, k=4)
        self.chain = (
            ChatPromptTemplate.from_messages(
                [
                    ("system", SYSTEM_PROMPT),
                    ("human", "{question}"),
                ]
            )
            | get_llm()
            | StrOutputParser()
        )

    def ask(self, question: str, chat_history: Optional[List[Dict[str, Any]]] = None) -> str:
        question = (question or "").strip()
        if not question:
            return "Please type a question about this transcript."

        # Retrieve first and stop when nothing comes back. Passing an empty
        # context to the LLM lets it answer from its own knowledge, which is how
        # it ends up describing a completely different video.
        docs = self.retriever.invoke(question)
        print(f"[rag] retrieved {len(docs)} chunk(s) for {question[:80]!r}")
        if not docs:
            return NO_CONTEXT_MESSAGE

        return self.chain.invoke(
            {
                "context": format_docs(docs),
                "conversation": format_history(chat_history),
                "question": question,
            }
        )


# ── Chain cache, one chat object per transcript ──────────────────
_chats: Dict[str, TranscriptChat] = {}
_chats_lock = threading.Lock()
_build_lock = threading.Lock()


def build_rag_chain(transcript: str, session_id: Optional[str] = None) -> TranscriptChat:
    """Embed a transcript, index it, and return its chatbot.

    `session_id` is the vector-store key. History records use their history id,
    so each transcript keeps its own collection.
    """
    vector_store = build_vector_store(transcript, session_id=session_id)
    chat = TranscriptChat(vector_store, history_id=session_id)
    if session_id:
        with _chats_lock:
            _chats[session_id] = chat
    return chat


def get_or_build_chat(history_id: str, transcript: str) -> TranscriptChat:
    """Return the chatbot for this transcript, rebuilding the index if needed.

    The same collection and the same cached object are reused on every visit, so
    reopening a history record continues the same chatbot instead of creating a
    new, unrelated one.
    """
    with _chats_lock:
        cached = _chats.get(history_id)
    if cached is not None:
        return cached

    with _build_lock:
        with _chats_lock:
            cached = _chats.get(history_id)
        if cached is not None:
            return cached

        if collection_exists(history_id):
            print(f"[rag] reusing existing index for {history_id}")
            vector_store = load_vector_store(history_id)
            chat = TranscriptChat(vector_store, history_id=history_id)
        else:
            print(f"[rag] index missing for {history_id}, rebuilding from transcript")
            chat = build_rag_chain(transcript, session_id=history_id)

        with _chats_lock:
            _chats[history_id] = chat
        return chat


def forget_chat(history_id: str) -> None:
    """Drop the cached chatbot and its on-disk index."""
    with _chats_lock:
        _chats.pop(history_id, None)
    delete_vector_store(history_id)


def ask_question(
    rag_chain,
    question: str,
    chat_history: Optional[List[Dict[str, Any]]] = None,
) -> str:
    """Query a transcript chatbot and return the answer."""
    if rag_chain is None:
        return "This transcript's chatbot is not ready yet."
    if isinstance(rag_chain, TranscriptChat):
        return rag_chain.ask(question, chat_history)
    return rag_chain(question, chat_history, None)
