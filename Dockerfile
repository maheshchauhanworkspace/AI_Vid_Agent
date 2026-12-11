FROM python:3.12-slim

# ffmpeg is needed to slice and convert audio.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# Deno lets yt-dlp solve YouTube's JavaScript challenge for the signed-in
# "web" client. Without a JS runtime, YouTube returns no audio formats.
COPY --from=denoland/deno:bin /deno /usr/local/bin/deno

WORKDIR /app

COPY Requirements.txt .
RUN pip install --no-cache-dir -r Requirements.txt

COPY . .

# Render sets PORT. Fall back to 10000 for local docker runs.
EXPOSE 10000
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-10000}"]