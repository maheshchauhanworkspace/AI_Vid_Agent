FROM python:3.12-slim

# ffmpeg is needed to slice and convert audio.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

# Deno lets yt-dlp solve YouTube's JavaScript challenge for the signed-in
# "web" client. Without a JS runtime, YouTube returns no audio formats.
COPY --from=denoland/deno:bin /deno /usr/local/bin/deno

# Cloudflare WARP (free) gives the YouTube download a Cloudflare address instead
# of Render's, which YouTube blocks. wgcf makes a free WARP account and writes a
# WireGuard profile. wireproxy runs that profile as a local SOCKS5 proxy without
# root or a TUN device. deploy/start.sh starts it and sets YT_PROXY.
RUN python -c "import urllib.request; urllib.request.urlretrieve('https://github.com/ViRb3/wgcf/releases/download/v2.3.1/wgcf_2.3.1_linux_amd64', '/usr/local/bin/wgcf')" \
    && python -c "import urllib.request; urllib.request.urlretrieve('https://github.com/windtf/wireproxy/releases/download/v1.1.3/wireproxy_linux_amd64.tar.gz', '/tmp/wireproxy.tar.gz')" \
    && tar -xzf /tmp/wireproxy.tar.gz -C /usr/local/bin wireproxy \
    && chmod +x /usr/local/bin/wgcf /usr/local/bin/wireproxy \
    && rm -f /tmp/wireproxy.tar.gz

WORKDIR /app

COPY Requirements.txt .
RUN pip install --no-cache-dir -r Requirements.txt

COPY . .

# Render sets PORT. Fall back to 10000 for local docker runs.
# start.sh starts the free Cloudflare WARP tunnel first, then uvicorn.
EXPOSE 10000
CMD ["sh", "/app/deploy/start.sh"]