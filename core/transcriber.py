import os
import time
import threading
import requests
from pydub import AudioSegment

# Sarvam's sync STT-translate API rejects audio longer than 30s.
# We slice each chunk into 25s pieces (with a 5s safety margin) before sending.
SARVAM_PIECE_SECONDS = 25

WHISPER_MODEL_NAME = (os.getenv("WHISPER_MODEL", "base") or "").strip().strip('"').strip("'") or "base"

# ── Groq hosted Whisper (free tier) ──────────────────────────────
# Set GROQ_API_KEY to send audio to Groq instead of running the model here.
# Groq's free tier allows 25 MB per request, so we send 10-minute FLAC pieces.
GROQ_API_KEY        = (os.getenv("GROQ_API_KEY", "") or "").strip().strip('"').strip("'")
GROQ_STT_MODEL      = (os.getenv("GROQ_STT_MODEL", "whisper-large-v3") or "").strip().strip('"').strip("'") or "whisper-large-v3"
GROQ_STT_URL        = "https://api.groq.com/openai/v1/audio/transcriptions"
GROQ_PIECE_SECONDS  = int((os.getenv("GROQ_PIECE_SECONDS", "600") or "").strip().strip('"').strip("'") or "600")

SARVAM_API_KEY          = ((os.getenv("SARVAM_API_KEY") or "").strip().strip('"').strip("'") or None)
SARVAM_STT_TRANSLATE_URL = "https://api.sarvam.ai/speech-to-text-translate"
SARVAM_MODEL            = (os.getenv("SARVAM_STT_MODEL", "saaras:v2.5") or "").strip().strip('"').strip("'") or "saaras:v2.5"

# ── Whisper singleton + lock ─────────────────────────────────────
# Only used when GROQ_API_KEY is empty (local model).
# Whisper's internal kv_cache is NOT thread-safe — concurrent calls corrupt
# each other, so the lock guarantees only one transcription at a time.
_model      = None
_model_lock = threading.Lock()


def load_model():
    global _model
    if _model is None:
        try:
            import whisper  # imported here so the app runs without torch installed
        except ImportError as exc:
            raise RuntimeError(
                "Local Whisper needs 'openai-whisper' and 'torch', which are not "
                "installed. Set GROQ_API_KEY to use Groq's hosted Whisper instead."
            ) from exc

        print(f"Loading Whisper model: {WHISPER_MODEL_NAME} …")
        _model = whisper.load_model(WHISPER_MODEL_NAME)
        print("Whisper model loaded.")
    return _model


def engine_name() -> str:
    """Name of the engine that will transcribe English audio."""
    return f"Groq ({GROQ_STT_MODEL})" if GROQ_API_KEY else f"Whisper ({WHISPER_MODEL_NAME}, local)"


def transcribe_chunk_whisper(chunk_path: str) -> str:
    """Transcribe a single WAV chunk.

    When GROQ_API_KEY is set, the audio goes to Groq's hosted Whisper.
    Otherwise the local model runs in this process.
    """
    if GROQ_API_KEY:
        return _transcribe_chunk_groq(chunk_path)

    with _model_lock:
        model = load_model()
        # fp16=False avoids the CPU warning and is required on MPS/CPU
        result = model.transcribe(chunk_path, task="transcribe", fp16=False)
    return result["text"]


# ── Groq client ──────────────────────────────────────────────────

def _send_to_groq(piece_path: str) -> str:
    """Send one small audio file to Groq and return its text."""
    headers = {"Authorization": f"Bearer {GROQ_API_KEY}"}

    last_error = None
    for attempt in range(4):
        with open(piece_path, "rb") as f:
            files = {"file": (os.path.basename(piece_path), f, "application/octet-stream")}
            data  = {"model": GROQ_STT_MODEL, "response_format": "text", "temperature": "0"}
            response = requests.post(
                GROQ_STT_URL,
                headers=headers,
                files=files,
                data=data,
                timeout=300,
            )

        if response.ok:
            return response.text.strip()

        last_error = f"{response.status_code} {response.text[:300]}"
        # 429 = rate limit, 5xx = Groq problem. Both are worth a short wait.
        if response.status_code != 429 and response.status_code < 500:
            break
        wait = 5 * (attempt + 1)
        print(f"  ⏳ Groq asked us to wait ({response.status_code}). Retry in {wait}s …")
        time.sleep(wait)

    print(f"\n❌ Groq transcription failed: {last_error}\n")
    raise RuntimeError(f"Groq transcription failed: {last_error}")


def _transcribe_chunk_groq(chunk_path: str) -> str:
    """Slice the chunk into 10-minute FLAC pieces, send each to Groq, join."""
    audio    = AudioSegment.from_wav(chunk_path)
    piece_ms = GROQ_PIECE_SECONDS * 1000

    def send(start_ms: int, end_ms: int, index: int, total: int) -> str:
        piece_path = f"{chunk_path}_groq_{index}.flac"
        # 16 kHz mono FLAC is about 6 MB for 10 minutes, far below the 25 MB limit.
        piece = audio[start_ms:end_ms].set_frame_rate(16000).set_channels(1)
        piece.export(piece_path, format="flac")
        try:
            if total > 1:
                print(f"  → Groq piece {index + 1}/{total} …")
            else:
                print(f"  → Groq: {os.path.basename(chunk_path)}")
            return _send_to_groq(piece_path)
        finally:
            if os.path.exists(piece_path):
                os.remove(piece_path)

    if len(audio) <= piece_ms:
        return send(0, len(audio), 0, 1)

    totals  = (len(audio) + piece_ms - 1) // piece_ms
    results = [send(start, start + piece_ms, i, totals)
               for i, start in enumerate(range(0, len(audio), piece_ms))]
    return " ".join(results).strip()


# ── Sarvam helpers ───────────────────────────────────────────────

def _send_to_sarvam(piece_path: str) -> str:
    """Send one ≤30 s WAV file to Sarvam and return the English transcript."""
    headers = {"api-subscription-key": SARVAM_API_KEY}

    with open(piece_path, "rb") as f:
        files    = {"file": (os.path.basename(piece_path), f, "audio/wav")}
        data     = {"model": SARVAM_MODEL, "with_diarization": "false"}
        response = requests.post(
            SARVAM_STT_TRANSLATE_URL,
            headers=headers,
            files=files,
            data=data,
            timeout=120,
        )

    if not response.ok:
        print(f"\n❌ Sarvam returned {response.status_code}")
        print(f"Response body: {response.text}\n")
        response.raise_for_status()

    return response.json().get("transcript", "")


def transcribe_chunk_sarvam(chunk_path: str) -> str:
    """Split a chunk into ≤25 s pieces, send each to Sarvam, join results."""
    if not SARVAM_API_KEY:
        raise RuntimeError("SARVAM_API_KEY is not set in environment / .env")

    audio    = AudioSegment.from_wav(chunk_path)
    piece_ms = SARVAM_PIECE_SECONDS * 1000

    full_text    = ""
    total_pieces = (len(audio) + piece_ms - 1) // piece_ms

    for i, start in enumerate(range(0, len(audio), piece_ms)):
        piece      = audio[start: start + piece_ms]
        piece_path = f"{chunk_path}_sv_{i}.wav"
        piece.export(piece_path, format="wav")

        try:
            print(f"  → Sarvam piece {i + 1}/{total_pieces} …")
            full_text += _send_to_sarvam(piece_path) + " "
        finally:
            if os.path.exists(piece_path):
                os.remove(piece_path)

    return full_text.strip()


# ── Dispatcher ───────────────────────────────────────────────────

def transcribe_chunk(chunk_path: str, language: str = "english") -> str:
    """Route one chunk to Whisper (english) or Sarvam (hinglish)."""
    if language.lower() == "hinglish":
        return transcribe_chunk_sarvam(chunk_path)
    return transcribe_chunk_whisper(chunk_path)


def transcribe_all(chunks: list, language: str = "english") -> str:
    """Transcribe all chunks sequentially and return the joined transcript."""
    engine = "Sarvam AI" if language.lower() == "hinglish" else engine_name()
    print(f"Using {engine} for transcription.")

    full_transcript = ""
    for i, chunk in enumerate(chunks):
        print(f"Transcribing chunk {i + 1}/{len(chunks)} …")
        text             = transcribe_chunk(chunk, language=language)
        full_transcript += text + " "

    print("Transcription complete.")
    return full_transcript.strip()
