FROM python:3.12-slim

# ffmpeg is needed to slice and convert audio.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Deno lets yt-dlp solve YouTube's JavaScript challenge for the signed-in
# "web" client. Without a JS runtime, YouTube returns no audio formats.
COPY --from=denoland/deno:bin /deno /usr/local/bin/deno

# Cloudflare WARP (free) gives the YouTube download a Cloudflare address instead
# of Render's, which YouTube blocks. usque speaks WARP's current MASQUE protocol
# (HTTP/3 over UDP 443) and exposes the tunnel as a local SOCKS5 proxy without
# root. deploy/start.sh registers a free account, starts it, and sets YT_PROXY.
RUN python -c "import urllib.request; urllib.request.urlretrieve('https://github.com/Diniboy1123/usque/releases/download/v4.2.1/usque_4.2.1_linux_amd64.zip', '/tmp/usque.zip')" \
    && python -c "import zipfile; zipfile.ZipFile('/tmp/usque.zip').extract('usque', '/usr/local/bin')" \
    && chmod +x /usr/local/bin/usque \
    && rm -f /tmp/usque.zip

WORKDIR /app

COPY Requirements.txt .
RUN pip install --no-cache-dir -r Requirements.txt

COPY . .

# Render sets PORT. Fall back to 10000 for local docker runs.
# start.sh starts the free Cloudflare WARP tunnel first, then uvicorn.
EXPOSE 10000
CMD ["sh", "/app/deploy/start.sh"]