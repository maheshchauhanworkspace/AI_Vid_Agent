from dotenv import load_dotenv
import uuid
import threading
import os
import shutil
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator
from typing import List, Optional

load_dotenv()

from core import db
from core.auth import PUBLISHABLE_KEY, FRONTEND_API, CurrentUser, get_current_user

# ── FastAPI App ──────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        db.ensure_indexes()
        print("[db] MongoDB indexes ready")
    except Exception as exc:
        print(f"[db] ⚠️  could not prepare MongoDB indexes: {exc}")
    yield


app = FastAPI(title="VideoMind AI", version="1.1.0", lifespan=lifespan)

# CORS — the API is called with an Authorization header, not cookies. Set
# CORS_ALLOW_ORIGINS to a comma-separated list in production.
_allowed_origins = [
    origin.strip().rstrip("/")
    for origin in (os.getenv("CORS_ALLOW_ORIGINS", "*") or "*").strip().strip('"').strip("'").split(",")
    if origin.strip()
]
# Static files change often in this project. Tell browsers to revalidate them,
# so an old cached api.js can never run against a new backend.
@app.middleware("http")
async def _revalidate_static(request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path == "/" or path.startswith(("/js/", "/css/")):
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins or ["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

# ── In-memory session store for uploads in progress ──────────────
sessions = {}

LANGUAGES = {"english", "hinglish"}


# ── Request models ───────────────────────────────────────────────
class UploadRequest(BaseModel):
    url: str = Field(min_length=5, max_length=2048)
    language: Optional[str] = "english"

    @field_validator("url")
    @classmethod
    def _check_url(cls, value: str) -> str:
        value = value.strip()
        if not value.startswith(("http://", "https://")):
            raise ValueError("URL must start with http:// or https://")
        return value


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


class TranscriptRequest(BaseModel):
    transcript: str = Field(min_length=20, max_length=200_000)
    title: Optional[str] = Field(default=None, max_length=200)
    language: Optional[str] = "english"


def _normalize_language(value: Optional[str]) -> str:
    language = (value or "english").strip().lower()
    return language if language in LANGUAGES else "english"


# ── Pipeline (lazy imports so the server starts instantly) ───────
def run_pipeline(source: str, language: str = "english", session_id: Optional[str] = None,
                 on_stage=None) -> dict:
    """Run the full audio-to-intelligence pipeline.
    All heavy ML imports live here so the web server starts without loading torch/whisper.
    `on_stage(name)` is called as each stage begins, so callers can report real progress.
    """
    from utils.audio_processor import process_input
    from core.transcriber import transcribe_all
    from core.summarizer import summarize, generate_title
    from core.extractor import extract_action_items, extract_key_decisions, extract_questions
    from core.rag_engine import build_rag_chain

    print(f"[pipeline] Starting — source={source!r}  language={language!r}")

    chunks = process_input(source)
    print(f"[pipeline] Got {len(chunks)} audio chunk(s). Transcribing with language={language!r}…")

    transcript = transcribe_all(chunks, language)
    print(f"[pipeline] Transcription complete ({len(transcript.split())} words). First 200 chars: {transcript[:200]!r}")

    title       = generate_title(transcript)
    summary     = summarize(transcript)
    action_item = extract_action_items(transcript)
    decisions   = extract_key_decisions(transcript)
    questions   = extract_questions(transcript)

    # Indexing (embedding + Chroma write) is the last stage before the session is
    # usable, so report it here rather than after the work has already finished.
    if on_stage is not None:
        on_stage("indexing")
    rag_chain   = build_rag_chain(transcript, session_id=session_id)

    return {
        "title":         title,
        "transcript":    transcript,
        "summary":       summary,
        "action_items":  action_item,
        "key_decisions": decisions,
        "open_questions":questions,
        "rag_chain":     rag_chain,
    }


# ── Background pipeline runner ───────────────────────────────────
def _run_pipeline_bg(session_id: str, source: str, language: str,
                     user_id: str, history_id: str, source_type: str):
    try:
        def _set_status(stage: str) -> None:
            if session_id in sessions:
                sessions[session_id]["status"] = stage

        _set_status("transcribing")
        result = run_pipeline(source, language, session_id=history_id, on_stage=_set_status)

        # Persist first: the record is the durable copy of this transcript.
        try:
            db.create_history(
                user_id=user_id,
                history_id=history_id,
                title=result["title"],
                transcript=result["transcript"],
                summary=result["summary"],
                insights={
                    "action_items":  result["action_items"],
                    "key_decisions": result["key_decisions"],
                    "open_questions":result["open_questions"],
                },
                source=source,
                source_type=source_type,
                language=language,
            )
        except Exception as exc:
            import traceback
            traceback.print_exc()
            if session_id in sessions:
                sessions[session_id].update({
                    "status": "error",
                    "error": f"Could not save this transcript to your history: {exc}",
                })
            return

        if session_id in sessions:
            sessions[session_id].update({
                "status":       "ready",
                "history_id":   history_id,
                "rag_chain":    result["rag_chain"],
                "word_count":   len(result["transcript"].split()),
            })
        print(f"[pipeline] ✅ Session {session_id} is ready (history {history_id})")
    except Exception as e:
        import traceback
        traceback.print_exc()
        if session_id in sessions:
            sessions[session_id]["status"] = "error"
            sessions[session_id]["error"]  = str(e)
        print(f"[pipeline] ❌ Session {session_id} failed: {e}")


def _owned_session(session_id: str, user: CurrentUser) -> dict:
    session = sessions.get(session_id)
    if not session or session.get("user_id") != user.user_id:
        raise HTTPException(status_code=404, detail="Session not found.")
    return session


def _owned_history(history_id: str, user: CurrentUser) -> dict:
    try:
        record = db.get_history(user.user_id, history_id)
    except Exception as exc:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=503, detail="Database is unavailable. Please try again in a moment.") from exc
    if not record:
        # 404 for both "missing" and "not yours" — do not reveal other users' ids.
        raise HTTPException(status_code=404, detail="History record not found.")
    return record


# ── Public config ────────────────────────────────────────────────
@app.get("/api/config")
def get_config():
    """Public Clerk configuration for the browser. Never returns secrets."""
    return {
        "clerk_publishable_key": PUBLISHABLE_KEY,
        "clerk_frontend_api": FRONTEND_API,
    }


@app.get("/api/health")
def health():
    """Liveness + dependency check. Used by Render and for debugging 502s."""
    db_ok = False
    try:
        db_ok = db.db_health()
    except Exception as exc:
        print(f"[health] db check failed: {exc}")
    try:
        from utils.audio_processor import cookie_status

        cookies = cookie_status()
    except Exception as exc:
        cookies = {"set": True, "ok": False, "detail": str(exc)[:200]}
    warp = "none"
    try:
        with open("/tmp/warp_state") as fh:
            warp = fh.read().strip() or "none"
    except OSError:
        pass
    warp_log = ""
    try:
        with open("/tmp/warp_detail") as fh:
            warp_log = " | ".join(line.strip() for line in fh.read().splitlines())[-1200:]
    except OSError:
        pass
    return {
        "status": "ok" if db_ok else "degraded",
        "db": db_ok,
        "config": {
            "clerk": bool(PUBLISHABLE_KEY),
            "gemini": bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")),
            "groq": bool(os.getenv("GROQ_API_KEY")),
            "mongo": bool(os.getenv("MONGODB_URI") or os.getenv("MONGODB_URL")),
            "yt_cookies": cookies.get("set", False),
            "yt_cookie_valid": cookies.get("ok", False),
            "yt_cookie_login": bool(cookies.get("login_cookies")),
            "yt_cookie_count": cookies.get("count", 0),
            "yt_proxy": bool(os.getenv("YT_PROXY")),
            "warp": warp,
            "warp_log": warp_log,
        },
    }


# ── Profile ──────────────────────────────────────────────────────
@app.get("/api/me")
def get_me(user: CurrentUser = Depends(get_current_user)):
    """Return the authenticated user's identity and app profile."""
    try:
        db.touch_user(user.user_id)
        profile = db.get_user(user.user_id) or {}
    except Exception as exc:
        print(f"[db] touch_user failed: {exc}")
        profile = {}

    return {
        "user_id": user.user_id,
        "session_id": user.session_id,
        "created_at": profile.get("created_at"),
        "last_seen_at": profile.get("last_seen_at"),
    }


# ── Upload + processing ──────────────────────────────────────────
@app.post("/api/upload")
def upload_video(req: UploadRequest, user: CurrentUser = Depends(get_current_user)):
    """Accept a YouTube URL + language and start the pipeline."""
    try:
        db.touch_user(user.user_id)
    except Exception as exc:
        print(f"[db] touch_user failed: {exc}")
    session_id = str(uuid.uuid4())
    history_id = uuid.uuid4().hex
    language   = _normalize_language(req.language)
    sessions[session_id] = {
        "status": "pending",
        "source": req.url,
        "language": language,
        "user_id": user.user_id,
        "history_id": history_id,
    }
    thread = threading.Thread(
        target=_run_pipeline_bg,
        args=(session_id, req.url, language, user.user_id, history_id, "url"),
    )
    thread.daemon = True
    thread.start()
    return {"session_id": session_id, "history_id": history_id, "status": "pending"}


@app.post("/api/upload-file")
def upload_file(
    file: UploadFile = File(...),
    language: str = Form("english"),
    user: CurrentUser = Depends(get_current_user),
):
    """Accept a video/audio file + language and start the pipeline."""
    try:
        db.touch_user(user.user_id)
    except Exception as exc:
        print(f"[db] touch_user failed: {exc}")
    session_id = str(uuid.uuid4())
    history_id = uuid.uuid4().hex
    language   = _normalize_language(language)
    os.makedirs("downloades", exist_ok=True)
    safe_name = os.path.basename(file.filename or "upload.bin")
    file_path = os.path.join("downloades", f"{session_id}_{safe_name}")
    with open(file_path, "wb") as f:
        shutil.copyfileobj(file.file, f)
    sessions[session_id] = {
        "status": "pending",
        "source": file_path,
        "language": language,
        "user_id": user.user_id,
        "history_id": history_id,
    }
    thread = threading.Thread(
        target=_run_pipeline_bg,
        args=(session_id, file_path, language, user.user_id, history_id, "file"),
    )
    thread.daemon = True
    thread.start()
    return {"session_id": session_id, "history_id": history_id, "status": "pending"}


@app.get("/api/status")
def get_status(session_id: str, user: CurrentUser = Depends(get_current_user)):
    """Poll current pipeline status for one of the caller's sessions."""
    session  = _owned_session(session_id, user)
    response = {"status": session["status"]}
    if session.get("error"):
        response["error"] = session["error"]
    if session.get("history_id"):
        response["history_id"] = session["history_id"]
    return response


# ── History ──────────────────────────────────────────────────────
@app.get("/api/history")
def list_history(limit: int = 20, offset: int = 0, user: CurrentUser = Depends(get_current_user)):
    """Paginated list of the caller's processed transcripts, newest first."""
    if limit < 1 or limit > 100:
        raise HTTPException(status_code=422, detail="limit must be between 1 and 100.")
    if offset < 0:
        raise HTTPException(status_code=422, detail="offset must be 0 or more.")
    try:
        return db.list_histories(user.user_id, limit=limit, offset=offset)
    except Exception as exc:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=503, detail="Database is unavailable. Please try again in a moment.") from exc


@app.get("/api/history/{history_id}")
def get_history(history_id: str, user: CurrentUser = Depends(get_current_user)):
    """Full record: transcript, summary, insights, chatbot and chat turns."""
    record = _owned_history(history_id, user)
    try:
        record["messages"] = db.list_messages(history_id, user.user_id)
    except Exception as exc:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=503, detail="Database is unavailable. Please try again in a moment.") from exc
    return record


@app.post("/api/history", status_code=201)
def create_history_from_transcript(
    req: TranscriptRequest,
    user: CurrentUser = Depends(get_current_user),
):
    """Save a pasted transcript: summarise, extract insights, index and store."""
    from core.summarizer import summarize, generate_title
    from core.extractor import extract_action_items, extract_key_decisions, extract_questions
    from core.rag_engine import build_rag_chain

    db.touch_user(user.user_id)
    transcript = req.transcript.strip()
    history_id = uuid.uuid4().hex
    language   = _normalize_language(req.language)

    title   = (req.title or "").strip() or generate_title(transcript)
    summary = summarize(transcript)
    insights = {
        "action_items":   extract_action_items(transcript),
        "key_decisions":  extract_key_decisions(transcript),
        "open_questions": extract_questions(transcript),
    }
    build_rag_chain(transcript, session_id=history_id)

    record = db.create_history(
        user_id=user.user_id,
        history_id=history_id,
        title=title,
        transcript=transcript,
        summary=summary,
        insights=insights,
        source="pasted transcript",
        source_type="transcript",
        language=language,
    )
    record.pop("_id", None)
    return record


@app.delete("/api/history/{history_id}")
def delete_history(history_id: str, user: CurrentUser = Depends(get_current_user)):
    """Delete a history record, its chat turns and its vector index."""
    from core.rag_engine import forget_chat

    if not db.delete_history(user.user_id, history_id):
        raise HTTPException(status_code=404, detail="History record not found.")
    try:
        forget_chat(history_id)
    except Exception as exc:
        print(f"[rag] could not drop index for {history_id}: {exc}")
    return {"deleted": True, "history_id": history_id}


@app.post("/api/history/{history_id}/chat")
def chat_with_history(
    history_id: str,
    req: ChatRequest,
    user: CurrentUser = Depends(get_current_user),
):
    """Answer from this transcript only, and persist both chat turns."""
    from core.rag_engine import ask_question, get_or_build_chat

    record = _owned_history(history_id, user)
    question = req.message.strip()
    if not question:
        raise HTTPException(status_code=422, detail="Message cannot be empty.")

    try:
        chat = get_or_build_chat(history_id, record.get("transcript", ""))
        history = db.list_messages(history_id, user.user_id, limit=200)
        answer = ask_question(chat, question, history)
    except Exception as exc:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="The chatbot could not answer. Please try again.") from exc

    try:
        user_turn = db.add_message(history_id, user.user_id, "user", question)
        ai_turn   = db.add_message(history_id, user.user_id, "assistant", answer)
    except Exception as exc:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=503, detail="Database is unavailable. Please try again in a moment.") from exc
    return {"answer": answer, "user_message": user_turn, "ai_message": ai_turn}


# ── Legacy session endpoints (kept, now protected) ───────────────
@app.get("/api/summary")
def get_summary(session_id: str, user: CurrentUser = Depends(get_current_user)):
    """Return title, summary and insights for the caller's processed session."""
    session = _owned_session(session_id, user)
    if not session.get("history_id"):
        return {"error": "Video still processing", "status": session["status"]}
    record = db.get_history(user.user_id, session["history_id"])
    if not record:
        return {"error": "History record not found"}
    insights = record.get("insights", {})
    return {
        "history_id":     record["history_id"],
        "title":          record.get("title", "Untitled"),
        "summary":        record.get("summary", ""),
        "action_items":   insights.get("action_items", ""),
        "key_decisions":  insights.get("key_decisions", ""),
        "open_questions": insights.get("open_questions", ""),
        "word_count":     record.get("word_count", 0),
    }


@app.post("/api/chat")
def chat(req: dict, user: CurrentUser = Depends(get_current_user)):
    """Legacy chat entry point. Delegates to the persisted history chatbot."""
    session_id = str((req or {}).get("session_id") or "")
    message = str((req or {}).get("message") or "").strip()
    if not session_id or not message:
        raise HTTPException(status_code=422, detail="session_id and message are required.")
    session = _owned_session(session_id, user)
    history_id = session.get("history_id")
    if not history_id:
        return {"error": "Video still processing"}
    return chat_with_history(history_id, ChatRequest(message=message[:4000]), user)


# ── Serve Frontend ───────────────────────────────────────────────
FRONTEND_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "frontend")
if os.path.isdir(FRONTEND_DIR):
    app.mount("/css", StaticFiles(directory=os.path.join(FRONTEND_DIR, "css")), name="css")
    app.mount("/js",  StaticFiles(directory=os.path.join(FRONTEND_DIR, "js")),  name="js")
    # 3D scenes for the login page (served from our own domain, so no CORS).
    _assets_dir = os.path.join(FRONTEND_DIR, "assets")
    if os.path.isdir(_assets_dir):
        app.mount("/assets", StaticFiles(directory=_assets_dir), name="assets")

    @app.get("/")
    async def serve_index():
        return FileResponse(os.path.join(FRONTEND_DIR, "index.html"))


# ── CLI fallback ─────────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "cli":
        from core.rag_engine import ask_question
        source   = input("Enter YouTube URL or local file path: ").strip()
        language = input("Language (english/hinglish) [default: english]: ").strip() or "english"
        result   = run_pipeline(source, language, session_id=uuid.uuid4().hex)

        print("\n" + "=" * 60)
        print(f"📌 Title: {result['title']}")
        print(f"\n📋 Summary:\n{result['summary']}")
        print(f"\n✅ Action Items:\n{result['action_items']}")
        print(f"\n🔑 Key Decisions:\n{result['key_decisions']}")
        print(f"\n❓ Open Questions:\n{result['open_questions']}")
        print("=" * 60)

        rag_chain = result["rag_chain"]
        print("\n💬 Chat with your video (type 'exit' to quit)\n")
        while True:
            question = input("You: ").strip()
            if question.lower() in ["exit", "quit", "q"]:
                print("👋 Goodbye!")
                break
            if not question:
                continue
            print(f"\n🤖 Assistant: {ask_question(rag_chain, question)}\n")
    else:
        import uvicorn
        uvicorn.run(app, host="0.0.0.0", port=8000, reload=False)
