"""Check that the local Cloudflare WARP tunnel (SOCKS5 proxy) carries traffic.

Usage: python3 deploy/warp_probe.py [port] [trace_file]
Exit code 0 when the tunnel reaches Cloudflare and the reply says warp=on.
The trace file gets one short line per step, for debugging on the server.
"""
import socket
import ssl
import sys
import time

TRACE = []


def note(text: str) -> None:
    TRACE.append(text)


def recv_exact(sock, count: int) -> bytes:
    data = b""
    while len(data) < count:
        part = sock.recv(count - len(data))
        if not part:
            break
        data += part
    return data


def probe(port: int, timeout: float = 8.0) -> bool:
    try:
        sock = socket.create_connection(("127.0.0.1", port), timeout=timeout)
    except OSError as exc:
        note(f"connect failed: {exc}")
        return False
    try:
        sock.settimeout(timeout)
        # SOCKS5 greeting: no auth.
        sock.sendall(b"\x05\x01\x00")
        greeting = recv_exact(sock, 2)
        note(f"greeting reply: {greeting.hex()}")
        if greeting != b"\x05\x00":
            return False
        # CONNECT www.cloudflare.com:443 (domain name, resolved inside the tunnel).
        host = b"www.cloudflare.com"
        sock.sendall(b"\x05\x01\x00\x03" + bytes([len(host)]) + host + (443).to_bytes(2, "big"))
        reply = recv_exact(sock, 4)
        note(f"connect reply: {reply.hex()}")
        if len(reply) < 2 or reply[1] != 0:
            return False
        if reply[3] == 1:
            recv_exact(sock, 6)
        elif reply[3] == 3:
            size = recv_exact(sock, 1)
            if size:
                recv_exact(sock, size[0] + 2)
        elif reply[3] == 4:
            recv_exact(sock, 18)

        ctx = ssl.create_default_context()
        tls = ctx.wrap_socket(sock, server_hostname="www.cloudflare.com")
        try:
            tls.sendall(
                b"GET /cdn-cgi/trace HTTP/1.1\r\n"
                b"Host: www.cloudflare.com\r\n"
                b"Connection: close\r\n\r\n"
            )
            data = b""
            deadline = time.time() + timeout
            while len(data) < 8192 and time.time() < deadline:
                try:
                    part = tls.recv(1024)
                except socket.timeout:
                    break
                if not part:
                    break
                data += part
                if b"warp=on" in data or b"warp=off" in data or b"warp=plus" in data:
                    break
        finally:
            tls.close()
        status = data.split(b"\r\n", 1)[0][:60]
        note(f"status: {status!r} bytes={len(data)}")
        return b"warp=on" in data or b"warp=plus" in data
    except OSError as exc:
        note(f"error: {type(exc).__name__}: {exc}")
        return False
    finally:
        sock.close()


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 25344
    ok = probe(port)
    if len(sys.argv) > 2:
        note(f"result: {ok}")
        try:
            with open(sys.argv[2], "w") as fh:
                fh.write("\n".join(TRACE) + "\n")
        except OSError:
            pass
    sys.exit(0 if ok else 1)
