import base64
import os

import yt_dlp
from pydub import AudioSegment

DOWNLOAD_DIR = "downloades"
os.makedirs(DOWNLOAD_DIR, exist_ok=True)


def _env(name: str, default: str = "") -> str:
    """Read an env var, stripping whitespace and one layer of quotes."""
    return (os.getenv(name, default) or "").strip().strip('"').strip("'")


_COOKIE_MARKERS = ("# Netscape HTTP Cookie File", "# HTTP Cookie File")


def _looks_like_cookie_text(text: str) -> bool:
    if not text:
        return False
    if any(marker in text for marker in _COOKIE_MARKERS):
        return True
    for line in text.splitlines():
        row = line.strip()
        if not row or row.startswith("#"):
            continue
        if "\t" in row and ("youtube.com" in row or "google.com" in row):
            return True
    return False


def _decode_cookie_value(value: str) -> str:
    """Decode a base64 cookie value. Return '' when the value is not base64."""
    compact = "".join(value.split())
    if not compact:
        return ""
    try:
        return base64.b64decode(compact, validate=True).decode("utf-8")
    except Exception:
        return ""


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

    text = ""
    if b64:
        text = _decode_cookie_value(b64)
        if not _looks_like_cookie_text(text):
            # Accept raw cookie text pasted into YT_COOKIES_B64 by mistake.
            if _looks_like_cookie_text(b64):
                text = b64
            else:
                raise RuntimeError(
                    "YT_COOKIES_B64 is set, but it is not a valid base64 Netscape "
                    "cookie file. Run this on your Mac: base64 -i cookies.txt | pbcopy, "
                    "then paste the output into YT_COOKIES_B64. Export the cookies from "
                    "youtube.com while you are logged in."
                )
    elif os.path.isfile(raw):
        return raw
    elif _looks_like_cookie_text(raw):
        text = raw
    else:
        raise RuntimeError(
            "YT_COOKIES is set, but no file exists at that path and the value is "
            "not cookie text. Set YT_COOKIES to a cookies.txt path, or use YT_COOKIES_B64."
        )

    path = os.path.join(DOWNLOAD_DIR, ".yt_cookies.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"[yt-dlp] loaded cookies ({len(text)} bytes)")
    return path


def _download_opts(clients) -> dict:
    opts = {
        "format": "bestaudio/best",
        "outtmpl": os.path.join(DOWNLOAD_DIR, "%(title)s.%(ext)s"),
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
    }
    if clients:
        opts["extractor_args"] = {"youtube": {"player_client": clients}}
    return opts


def _download_help(has_cookies: bool, exc) -> str:
    reason = str(exc or "").lower()
    if "confirm you" in reason or "not a bot" in reason:
        if has_cookies:
            return (
                "YouTube still blocked this download even with your cookies. The cookies "
                "are probably expired, or they were exported from a page that was not "
                "logged in. Open youtube.com while logged in, export fresh cookies, and "
                "set YT_COOKIES_B64 again."
            )
        return (
            "YouTube blocked this download with a bot check. Render's server IP is "
            "flagged. Set YT_COOKIES_B64 to base64-encoded cookies from a logged-in "
            "youtube.com page, then try again. Guide: "
            "https://github.com/yt-dlp/yt-dlp/wiki/FAQ#how-do-i-pass-cookies-to-yt-dlp"
        )
    if "sabr" in reason or "requested format is not available" in reason:
        return (
            "YouTube did not return a downloadable audio format for this video. "
            "Set YT_COOKIES_B64 (logged-in YouTube cookies), then retry. Guide: "
            "https://github.com/yt-dlp/yt-dlp/wiki/PO-Token-Guide"
        )
    return f"YouTube download failed: {exc}"


def download_youtube_audio(url: str) -> str:
    cookies = _cookies_path()
    if cookies:
        print(f"[yt-dlp] using cookie file {cookies}")

    # visionos is the client that still returns normal https audio formats in
    # late 2026. But it does not help an IP block. Cookies are the only thing
    # that passes the block, and the default client set uses cookies best, so
    # YT_PLAYER_CLIENT is ignored when cookies are present.
    override = _env("YT_PLAYER_CLIENT")
    if cookies:
        attempts = [
            ("default", []),
            ("mweb,tv,web_safari", ["mweb", "tv", "web_safari"]),
            ("visionos", ["visionos"]),
        ]
    else:
        chosen = override or "visionos"
        attempts = [
            (chosen, [c.strip() for c in chosen.split(",") if c.strip()]),
            ("default", []),
        ]

    last_error = None
    for name, clients in attempts:
        opts = _download_opts(clients)
        if cookies:
            opts["cookiefile"] = cookies
        print(f"[yt-dlp] trying client set: {name}")
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)
                filename = ydl.prepare_filename(info)
            return os.path.splitext(filename)[0] + ".wav"
        except yt_dlp.utils.DownloadError as exc:
            last_error = exc
            reason = str(exc).lower()
            retryable = (
                "confirm you" in reason
                or "not a bot" in reason
                or "sabr" in reason
                or "requested format is not available" in reason
                or "403" in reason
            )
            if not retryable:
                raise
            print(f"[yt-dlp] client set {name} failed: {str(exc).splitlines()[-1][:200]}")

    raise RuntimeError(_download_help(cookies is not None, last_error))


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
