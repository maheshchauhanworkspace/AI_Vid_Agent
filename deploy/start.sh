#!/bin/sh
# Start the web server. On a server whose address YouTube blocks (Render),
# first open a free Cloudflare WARP tunnel (usque, MASQUE protocol) and point
# YT_PROXY at it, so the YouTube download leaves from a Cloudflare address.
# Set WARP=off to skip the tunnel. YT_PROXY in the env wins over the tunnel.
set -u

APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
TUNNEL_DIR="/tmp/warp"
TUNNEL_PORT="25344"
STATE_FILE="/tmp/warp_state"
LOG_FILE="/tmp/warp/usque.log"
PROBE_LOG="/tmp/warp/probe.log"

save_state() {
    echo "$1" > "$STATE_FILE"
    echo "[warp] $1"
}

save_detail() {
    {
        tail -12 "$LOG_FILE" 2>/dev/null
        echo "-- probe --"
        cat "$PROBE_LOG" 2>/dev/null
    } > /tmp/warp_detail
}

start_tunnel() {
    if [ -n "${YT_PROXY:-}" ]; then
        save_state "off: YT_PROXY is set"
        return
    fi
    if [ "${WARP:-}" = "off" ]; then
        save_state "off: WARP=off"
        return
    fi
    if ! command -v usque >/dev/null 2>&1; then
        save_state "off: no usque binary"
        return
    fi

    mkdir -p "$TUNNEL_DIR"
    cd "$TUNNEL_DIR" || return
    if ! usque register --accept-tos -n videomind > "$LOG_FILE" 2>&1; then
        echo "[warp] usque register failed:"
        tail -3 "$LOG_FILE"
        save_detail
        save_state "down: register failed"
        cd "$APP_DIR" || true
        return
    fi

    # First try QUIC (UDP 443), then HTTP/2 over TCP (--http2).
    for mode in quic http2; do
        if [ "$mode" = "http2" ]; then
            usque socks -c config.json -b 127.0.0.1 -p "$TUNNEL_PORT" --http2 >> "$LOG_FILE" 2>&1 &
        else
            usque socks -c config.json -b 127.0.0.1 -p "$TUNNEL_PORT" >> "$LOG_FILE" 2>&1 &
        fi
        pid=$!
        sleep 5
        if ! python3 "$APP_DIR/deploy/warp_probe.py" "$TUNNEL_PORT" "$PROBE_LOG"; then
            sleep 4
        fi
        if python3 "$APP_DIR/deploy/warp_probe.py" "$TUNNEL_PORT" "$PROBE_LOG"; then
            YT_PROXY="socks5://127.0.0.1:$TUNNEL_PORT"
            export YT_PROXY
            save_state "up: $mode"
            cd "$APP_DIR" || true
            return
        fi
        echo "[warp] $mode failed"
        save_detail
        kill "$pid" 2>/dev/null
        wait "$pid" 2>/dev/null
    done

    echo "[warp] tunnel did not connect:"
    tail -3 "$LOG_FILE"
    save_detail
    save_state "down: no tunnel"
    cd "$APP_DIR" || true
}

start_tunnel

exec uvicorn main:app --host 0.0.0.0 --port "${PORT:-10000}"
