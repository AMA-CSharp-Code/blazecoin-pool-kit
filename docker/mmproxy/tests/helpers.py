"""Blocks and nodes made up for the tests. No network beyond this machine's loopback."""
import json
import struct
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from mmproxy import auxpow

EASY_BITS = "207fffff"  # regtest: nearly every hash meets it
HARD_BITS = "1b00ffff"  # nothing a test mines by chance meets it


def coinbase(script: bytes, value: int = 50_0000_0000) -> bytes:
    return (struct.pack("<i", 1) + b"\x01" + bytes(32) + b"\xff\xff\xff\xff" + auxpow.varint(len(script)) + script + b"\xff\xff\xff\xff"
            + b"\x01" + struct.pack("<q", value) + b"\x01\x51" + bytes(4))


def plain_tx(n: int) -> bytes:
    return (struct.pack("<i", 2) + b"\x01" + bytes([n]) * 32 + struct.pack("<I", 0) + b"\x00" + b"\xff\xff\xff\xff"
            + b"\x01" + struct.pack("<q", 1000 + n) + b"\x01\x51" + bytes(4))


def block(txs, nonce: int = 0, bits: str = EASY_BITS, version: int = 0x20000000) -> bytes:
    txids = [auxpow.sha256d(t) for t in txs]
    level = list(txids)
    while len(level) > 1:
        if len(level) & 1:
            level.append(level[-1])
        level = [auxpow.sha256d(level[i] + level[i + 1]) for i in range(0, len(level), 2)]
    header = struct.pack("<i", version) + bytes(32) + level[0] + struct.pack("<I", 1_800_000_000) + bytes.fromhex(bits)[::-1] + struct.pack("<I", nonce)
    return header + auxpow.varint(len(txs)) + b"".join(txs)


def mined_block(script: bytes, target: int, extra_txs=()) -> bytes:
    """A block whose scrypt hash meets `target` (kept easy in the tests, so this takes a few tries at most)."""
    for nonce in range(100_000):
        raw = block([coinbase(script), *extra_txs], nonce=nonce)
        if auxpow.hash_to_int(auxpow.scrypt_pow(raw[:80])) <= target:
            return raw
    raise AssertionError("no nonce met the test target")


class FakeNode:
    """An HTTP JSON-RPC node for the tests: answers from a function, remembers what it was asked."""

    def __init__(self, answer):
        self.calls = []
        self.headers = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.headers.append(dict(self.headers))
                many = body if isinstance(body, list) else [body]
                replies, code = [], 200
                for request in many:
                    outer.calls.append((request["method"], request.get("params", [])))
                    result = answer(request["method"], request.get("params", []))
                    if isinstance(result, Exception):
                        replies.append({"result": None, "error": {"code": -1, "message": str(result)}, "id": request.get("id")})
                        code = 500
                    else:
                        replies.append({"result": result, "error": None, "id": request.get("id")})
                data = json.dumps(replies if isinstance(body, list) else replies[0]).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
