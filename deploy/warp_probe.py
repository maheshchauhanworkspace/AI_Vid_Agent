"""Check that the local Cloudflare WARP tunnel (wireproxy SOCKS5) carries traffic.

Usage: python3 deploy/warp_probe.py [port]
Exit code 0 when the tunnel reaches Cloudflare and the reply says warp=on.
"""
import socket
import sys


def probe(port: int, timeout: float = 4.0) -> bool:
    try:
        sock = socket.create_connection(("127.0.0.1", port), timeout=timeout)
    except OSError:
        return False
    try:
        sock.settimeout(timeout)
        # SOCKS5 greeting: no auth.
        sock.sendall(b"\x05\x01\x00")
        if sock.recv(2) != b"\x05\x00":
            return False
        # CONNECT 1.1.1.1:80
        sock.sendall(b"\x05\x01\x00\x01" + socket.inet_aton("1.1.1.1") + (80).to_bytes(2, "big"))
        reply = sock.recv(10)
        if len(reply) < 2 or reply[1] != 0:
            return False
        sock.sendall(b"GET /cdn-cgi/trace HTTP/1.0\r\nHost: www.cloudflare.com\r\n\r\n")
        data = b""
        while b"\r\n\r\n" not in data and len(data) < 4096:
            part = sock.recv(1024)
            if not part:
                break
            data += part
        return b"warp=on" in data
    except OSError:
        return False
    finally:
        sock.close()


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 25344
    sys.exit(0 if probe(port) else 1)
