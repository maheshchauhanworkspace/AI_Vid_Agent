import base64
import os

import yt_dlp
from pydub import AudioSegment

DOWNLOAD_DIR = "downloades"
os.makedirs(DOWNLOAD_DIR, exist_ok=True)


def _env(name: str, default: str = "") -> str:
    """Read an env var, stripping whitespace and one layer of quotes."""
    return (os.getenv(name, default) or "").strip().strip('"').strip("'")


def _cookies_path():
    """Return a path to a Netscape cookies.txt file, or None.

    YouTube blocks datacenter IPs (like Render) with a "Sign in to confirm
    you're not a bot" check. A logged-in cookie file gets past it. On a server
    there is no browser, so the cookies arrive through an env var:

      YT_COOKIES_B64  base64-encoded contents of cookies.txt
      YT_COOKIES      a file path, or the raw cookies.txt text
    """
    b64 = _env("YT_COOKIES_B64")
    raw = _env("YT_COOKIES")
    if not b64 and not raw:
        return None

    if b64:
        try:
            text = base64.b64decode(b64).decode("utf-8")
        except Exception as exc:
            print(f"[yt-dlp] could not decode YT_COOKIES_B64: {exc}")
            return None
    elif os.path.isfile(raw):
        return raw
    else:
        text = raw

    path = os.path.join(DOWNLOAD_DIR, ".yt_cookies.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def download_youtube_audio(url: str) -> str:
    output_path = os.path.join(DOWNLOAD_DIR, "%(title)s.%(ext)s")

    # visionos is the client that still returns normal https audio formats in
    # late 2026; web/tv/android hand back SABR-only formats with no direct URL.
    # Override with YT_PLAYER_CLIENT (comma-separated) if YouTube changes again.
    clients = [c.strip() for c in _env("YT_PLAYER_CLIENT", "visionos").split(",") if c.strip()]

    ydl_opts = {
        "format": "bestaudio/best",
        "outtmpl": output_path,
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "wav",
                "preferredquality": "192",
            }
        ],
        "quiet": True,
        "noplaylist": True,
        "retries": 3,
        "socket_timeout": 30,
        "extractor_args": {"youtube": {"player_client": clients or ["android"]}},
    }

    cookies = _cookies_path()
    if cookies:
        ydl_opts["cookiefile"] = cookies
        print(f"[yt-dlp] using cookie file {cookies}")

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            filename = ydl.prepare_filename(info)
            filename = os.path.splitext(filename)[0] + ".wav"
        return filename
    except yt_dlp.utils.DownloadError as exc:
        message = str(exc)
        lower = message.lower()
        if "confirm you" in lower or "not a bot" in lower:
            raise RuntimeError(
                "YouTube blocked this download with a bot check. This usually means "
                "the server's IP is flagged. Set YT_COOKIES_B64 to base64-encoded "
                "YouTube cookies from a logged-in browser, then try again. "
                "Guide: https://github.com/yt-dlp/yt-dlp/wiki/FAQ#how-do-i-pass-cookies-to-yt-dlp"
            ) from exc
        if "requested format is not available" in lower or "sabr" in lower:
            raise RuntimeError(
                "YouTube did not return a downloadable audio format for this video. "
                "Set YT_COOKIES_B64 (logged-in YouTube cookies) or a PO token, then retry. "
                "Guide: https://github.com/yt-dlp/yt-dlp/wiki/PO-Token-Guide"
            ) from exc
        raise


def convert_to_wav(input_path: str) -> str:
    """Convert any audio/video file to WAV format using pydub."""
    output_path = os.path.splitext(input_path)[0] + "_converted.wav"
    audio = AudioSegment.from_file(input_path)
    audio = audio.set_channels(1).set_frame_rate(16000)  # 16khz
    audio.export(output_path, format="wav")
    return output_path


def chunk_audio(wav_path: str, chunk_minutes: int = 20) -> list:
    audio = AudioSegment.from_wav(wav_path)
    chunk_ms = chunk_minutes * 60 * 1000

    chunks = []

    for i, start in enumerate(range(0, len(audio), chunk_ms)):
        chunk = audio[start : start + chunk_ms]
        chunk_path = f"{wav_path}_chunk_{i}.wav"
        chunk.export(chunk_path, format="wav")

        chunks.append(chunk_path)

    return chunks


def process_input(source: str) -> list:
    if source.startswith("http://") or source.startswith("https://"):
        print("Detected YouTube URL. Downloading audio...")
        wav_path = download_youtube_audio(source)
    else:
        print("Detected local file. Converting to WAV...")
        wav_path = convert_to_wav(source)

    print("Chunking audio...")
    chunks = chunk_audio(wav_path)
    print(f"Audio ready — {len(chunks)} chunk(s) created.")
    return chunks
