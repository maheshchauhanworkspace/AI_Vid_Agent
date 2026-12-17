#!/bin/sh
# Start the web server. On a server whose address YouTube blocks (Render),
# first start a free Cloudflare WARP tunnel and point YT_PROXY at it, so the
# YouTube download leaves from a Cloudflare address instead.
# Set WARP=off to skip the tunnel. YT_PROXY in the env wins over the tunnel.
set -u

APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
WARP_DIR="/tmp/warp"
WARP_PORT="25344"
WARP_STATE="/tmp/warp_state"
# Cloudflare WARP endpoints, in order. "default" uses the hostname from wgcf.
WARP_ENDPOINTS="default 162.159.192.1:2408 162.159.193.1:2408 188.114.96.1:2408"

echo_state() {
    echo "$1" > "$WARP_STATE"
    echo "[warp] $1"
}

start_warp() {
    if [ -n "${YT_PROXY:-}" ]; then
        echo_state "off: YT_PROXY is set"
        return
    fi
    if [ "${WARP:-}" = "off" ]; then
        echo_state "off: WARP=off"
        return
    fi
    if ! command -v wireproxy >/dev/null 2>&1 || ! command -v wgcf >/dev/null 2>&1; then
        echo_state "off: no warp binaries"
        return
    fi

    mkdir -p "$WARP_DIR"
    cd "$WARP_DIR" || return
    if ! wgcf register --accept-tos >"$WARP_DIR/wgcf.log" 2>&1 \
        || ! wgcf generate >>"$WARP_DIR/wgcf.log" 2>&1; then
        echo "[warp] wgcf failed:"
        tail -3 "$WARP_DIR/wgcf.log"
        echo_state "down: wgcf failed"
        cd "$APP_DIR" || true
        return
    fi

    for ep in $WARP_ENDPOINTS; do
        if [ "$ep" = "default" ]; then
            cp wgcf-profile.conf proxy.conf
        else
            sed "s|^Endpoint = .*|Endpoint = $ep|" wgcf-profile.conf > proxy.conf
        fi
        printf '\n[Socks5]\nBindAddress = 127.0.0.1:%s\n' "$WARP_PORT" >> proxy.conf
        wireproxy -c proxy.conf >"$WARP_DIR/wireproxy.log" 2>&1 &
        wp_pid=$!
        sleep 4
        if ! python3 "$APP_DIR/deploy/warp_probe.py" "$WARP_PORT"; then
            sleep 3
        fi
        if python3 "$APP_DIR/deploy/warp_probe.py" "$WARP_PORT"; then
            YT_PROXY="socks5://127.0.0.1:$WARP_PORT"
            export YT_PROXY
            echo_state "up: $ep"
            cd "$APP_DIR" || true
            return
        fi
        echo "[warp] $ep failed"
        kill "$wp_pid" 2>/dev/null
        wait "$wp_pid" 2>/dev/null
    done

    echo "[warp] no endpoint connected:"
    tail -3 "$WARP_DIR/wireproxy.log"
    tail -3 "$WARP_DIR/wireproxy.log" > /tmp/warp_detail 2>/dev/null || true
    echo_state "down: no endpoint connected"
    cd "$APP_DIR" || true
}

start_warp

exec uvicorn main:app --host 0.0.0.0 --port "${PORT:-10000}"
