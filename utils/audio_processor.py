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


# Cookie names that only a signed-in YouTube session has. A cookie file
# without them cannot pass YouTube's bot check.
_LOGIN_COOKIE_NAMES = (
    "SID",
    "HSID",
    "SSID",
    "APISID",
    "SAPISID",
    "LOGIN_INFO",
    "__Secure-1PSID",
    "__Secure-3PSID",
)


def _cookie_text():
    """Return the Netscape cookies.txt text from the env, or None.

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
        text = _decode_cookie_value(b64)
        if _looks_like_cookie_text(text):
            return text
        # Accept raw cookie text pasted into YT_COOKIES_B64 by mistake.
        if _looks_like_cookie_text(b64):
            return b64
        raise RuntimeError(
            "YT_COOKIES_B64 is set, but it is not a valid base64 Netscape "
            "cookie file. Run this on your Mac: base64 -i cookies.txt | pbcopy, "
            "then paste the output into YT_COOKIES_B64. Export the cookies from "
            "youtube.com while you are logged in."
        )
    if os.path.isfile(raw):
        with open(raw, encoding="utf-8", errors="replace") as f:
            return f.read()
    if _looks_like_cookie_text(raw):
        return raw
    raise RuntimeError(
        "YT_COOKIES is set, but no file exists at that path and the value is "
        "not cookie text. Set YT_COOKIES to a cookies.txt path, or use YT_COOKIES_B64."
    )


def _cookie_names(text: str) -> set:
    """Return the cookie names in a Netscape cookie file."""
    names = set()
    for line in text.splitlines():
        row = line.strip()
        if not row:
            continue
        if row.startswith("#"):
            if not row.startswith("#HttpOnly_"):
                continue
            row = row[len("#HttpOnly_") :]
        parts = row.split("\t")
        if len(parts) >= 7:
            names.add(parts[5].strip())
    return names


def cookie_status() -> dict:
    """Say if the cookie env vars hold a signed-in YouTube cookie file.

    Returns no cookie values, so it is safe to show in the health check.
    """
    try:
        text = _cookie_text()
    except RuntimeError as exc:
        return {"set": True, "ok": False, "detail": str(exc)}
    if not text:
        return {"set": False, "ok": False}
    names = _cookie_names(text)
    login = sorted(name for name in names if name in _LOGIN_COOKIE_NAMES)
    print(f"[yt-dlp] cookie file: {len(names)} cookies, login cookies: {login}")
    return {"set": True, "ok": True, "count": len(names), "login_cookies": login}


def _cookies_path():
    """Write the cookie file to disk and return its path, or None."""
    text = _cookie_text()
    if not text:
        return None
    path = os.path.join(DOWNLOAD_DIR, ".yt_cookies.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"[yt-dlp] loaded cookies ({len(text)} bytes)")
    return path


def _proxy() -> str:
    """Return a proxy address for yt-dlp from the env, or ''."""
    return _env("YT_PROXY") or _env("HTTPS_PROXY") or _env("https_proxy")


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
    proxy = _proxy()
    if proxy:
        opts["proxy"] = proxy
    return opts


def _short_error(exc) -> str:
    """Return the last line of a yt-dlp error, without the ERROR: prefix."""
    text = str(exc or "").replace("ERROR: ", "")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return (lines[-1] if lines else "")[:300]


def _download_help(has_cookies: bool, exc, cookie_info=None) -> str:
    reason = str(exc or "").lower()
    said = _short_error(exc)
    tail = f"\n\nYouTube said: {said}" if said else ""
    if "confirm you" in reason or "not a bot" in reason:
        if has_cookies:
            info = cookie_info or {}
            login = info.get("login_cookies") or []
            if not login:
                return (
                    "YouTube blocked this download. Your cookie file has no sign-in "
                    "cookies, so YouTube sees a guest. Open youtube.com in a browser "
                    "where you are logged in, export the cookies again, and set "
                    "YT_COOKIES_B64." + tail
                )
            if _proxy():
                return (
                    "YouTube blocked this download. The proxy in YT_PROXY also gets "
                    "the bot check. Use a proxy with a home network address, or upload "
                    "the audio file instead." + tail
                )
            return (
                "YouTube blocked this download. YouTube refuses audio to server "
                "addresses like Render's. The sign-in cookies are fine. Set YT_PROXY "
                "to a proxy with a home network address, or upload the audio file "
                "instead." + tail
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


def _download_attempts(has_cookies: bool):
    """Return (name, clients, use_cookies) attempts, in the order to try them.

    yt-dlp 2026.12.06 crashes with UnboundLocalError (new_player_ytcfg) when the
    "web" client is the first client in the list, so "web" always comes after
    another client. "web" and "tv_downgraded" are the clients that use a login.
    visionos needs no login, but it cannot pass an IP block.
    """
    if has_cookies:
        return [
            ("tv_downgraded,web", ["tv_downgraded", "web"], True),
            ("tv_samsung,visionos (no cookies)", ["tv_samsung", "visionos"], False),
        ]
    chosen = _env("YT_PLAYER_CLIENT") or "visionos"
    return [
        (chosen, [c.strip() for c in chosen.split(",") if c.strip()], False),
        ("default", [], False),
    ]


def download_youtube_audio(url: str) -> str:
    cookies = _cookies_path()
    if cookies:
        print(f"[yt-dlp] using cookie file {cookies}")
    cookie_info = cookie_status()

    last_error = None
    for name, clients, use_cookies in _download_attempts(cookies is not None):
        opts = _download_opts(clients)
        if cookies and use_cookies:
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
                or "no video formats" in reason
                or "no player clients" in reason
                or "403" in reason
            )
            if not retryable:
                raise
            print(f"[yt-dlp] client set {name} failed: {_short_error(exc)}")

    raise RuntimeError(_download_help(cookies is not None, last_error, cookie_info))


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
