# Speech-to-text with Groq (free tier)

The app sends English audio to Groq's hosted Whisper. No local model, no
container, no Docker.

## 1. Get a key

1. Open <https://console.groq.com/keys>.
2. Sign in with Google or GitHub. No card is needed.
3. Click **Create API Key**, copy the value. It starts with `gsk_`.

## 2. Add it to the app

Local `.env`:

```bash
GROQ_API_KEY=gsk_your_key_here
GROQ_STT_MODEL=whisper-large-v3
```

On Render, add the same two names in **Environment**.

With the key set, the log shows `Using Groq (whisper-large-v3) for transcription.`
With no key, the app uses the local Whisper model again, as before.

## 3. What the free tier gives you

| Limit | Value |
|---|---|
| Audio per hour | 7,200 seconds (2 hours) |
| Audio per day | 28,800 seconds (8 hours) |
| Requests per minute | 20 |
| Requests per day | 2,000 |
| Max file size | 25 MB per request |
| Card needed | No |

`whisper-large-v3` supports translation to English. `whisper-large-v3-turbo` is
cheaper but cannot translate.

## 4. How the app stays inside the limits

- Audio is cut into 10-minute pieces (`GROQ_PIECE_SECONDS`, default 600).
- Each piece is converted to 16 kHz mono FLAC. That is about 6 MB, well under
  25 MB.
- Pieces are sent one at a time, so a 1-hour video uses about 6 requests.
- On a `429` (rate limit) the app waits 5, 10 or 15 seconds and tries again.

## 5. If you need more than 8 hours a day

- Lower `GROQ_STT_MODEL` cost with `whisper-large-v3-turbo` (still free).
- Or use a second provider. `core/transcriber.py` keeps all engines in one file.

## Cost if the free tier runs out

`whisper-large-v3` costs $0.111 per audio hour, `whisper-large-v3-turbo`
$0.04. 8 hours of `whisper-large-v3` is about $0.89.
