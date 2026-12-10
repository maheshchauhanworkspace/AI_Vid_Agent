import os
import re
import threading
import uuid
from typing import Optional
import chromadb
from langchain_chroma import Chroma
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_core.documents import Document

CHROMA_DIR = "vector_db"
COLLECTION_NAME = "meeting_transcript"
EMBEDDING_MODEL = "all-MiniLM-L6-v2"

_embeddings = None
_embeddings_lock = threading.Lock()


def _make_collection_name(session_id: Optional[str] = None) -> str:
    """Build a unique, Chroma-valid collection name so each video stays isolated."""
    raw = session_id or uuid.uuid4().hex
    sanitized = re.sub(r"[^a-zA-Z0-9_-]", "_", raw)
    return f"video_{sanitized}"[:63]


def get_embeddings():
    global _embeddings
    with _embeddings_lock:
        if _embeddings is None:
            _embeddings = HuggingFaceEmbeddings(
                model_name=EMBEDDING_MODEL,
                model_kwargs={"device": "cpu"},
            )
    return _embeddings


def build_vector_store(transcript: str, session_id: Optional[str] = None) -> Chroma:
    """Embed and index transcript chunks into an isolated Chroma collection."""
    collection_name = _make_collection_name(session_id)
    print(f"Building vector store (collection={collection_name})")

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=500,
        chunk_overlap=50,
    )
    chunks = splitter.split_text(transcript)

    docs = [
        Document(page_content=chunk, metadata={"chunk_index": i})
        for i, chunk in enumerate(chunks)
    ]

    embeddings = get_embeddings()

    # Drop any existing collection with this name before indexing. Without this,
    # Chroma appends to the collection, so a re-used session id would keep chunks
    # from a previous (possibly unrelated) video and the retriever would answer
    # from the wrong transcript.
    client = chromadb.PersistentClient(path=CHROMA_DIR)
    try:
        client.delete_collection(collection_name)
        print(f"  dropped stale collection {collection_name}")
    except Exception:
        pass  # nothing to drop on a first build

    vector_store = Chroma.from_documents(
        documents=docs,
        embedding=embeddings,
        collection_name=collection_name,
        persist_directory=CHROMA_DIR,
    )
    print(f"  indexed {len(docs)} chunk(s) into {collection_name}")
    return vector_store


def collection_exists(session_id: Optional[str] = None) -> bool:
    """True when an index for this transcript is already on disk."""
    if not session_id:
        return False
    name = _make_collection_name(session_id)
    try:
        client = chromadb.PersistentClient(path=CHROMA_DIR)
        return any(getattr(c, "name", None) == name for c in client.list_collections())
    except Exception as exc:
        print(f"  could not list collections: {exc}")
        return False


def delete_vector_store(session_id: Optional[str] = None) -> bool:
    """Remove this transcript's index. Used when a history record is deleted."""
    if not session_id:
        return False
    name = _make_collection_name(session_id)
    try:
        chromadb.PersistentClient(path=CHROMA_DIR).delete_collection(name)
        print(f"  dropped collection {name}")
        return True
    except Exception:
        return False


def load_vector_store(session_id: Optional[str] = None) -> Chroma:
    embeddings = get_embeddings()
    collection_name = _make_collection_name(session_id) if session_id else COLLECTION_NAME
    return Chroma(
        collection_name=collection_name,
        embedding_function=embeddings,
        persist_directory=CHROMA_DIR,
    )


def get_retriever(vector_store: Chroma, k: int = 4):
    return vector_store.as_retriever(
        search_type="similarity",
        search_kwargs={"k": k},
    )

