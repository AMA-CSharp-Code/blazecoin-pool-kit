"""The HTTP front. Every call goes to the Blazecoin node unchanged, with the caller's own credentials.

Two calls are looked at on the way back:
  getblocktemplate  the merged chains' commitment is added to "coinbaseaux", which pool software
                    copies into the coinbase of the block it builds
  submitblock       the block is handed to the merged-mining part AFTER the node's answer has been
                    sent back: the pool is never kept waiting, and never sees a merged chain's trouble
The proxy holds no credentials for the Blazecoin node and answers nothing by itself.
"""
import json
import logging
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

log = logging.getLogger("mmproxy.proxy")

MAX_BODY = 16 * 1024 * 1024  # a full block in hex is 8 MB at most: twice that, and still a limit
FORWARD_TIMEOUT = 120
IDLE_TIMEOUT = 300           # a connection that says nothing for this long is closed
MAX_BLOCKS_IN_FLIGHT = 32


class BlockWork:
    """Runs the merged-mining side of each submitted block on its own thread, and can wait for them all.

    Not daemon threads: a proof being handed in when the proxy is told to stop is finished first.
    The number in flight is bounded; past that a block is dropped with a line in the log, because
    a pool does not find blocks by the dozen in a moment and something that does is not a pool.
    """

    def __init__(self, handle, limit: int = MAX_BLOCKS_IN_FLIGHT):
        self._handle = handle
        self._limit = limit
        self._threads = set()
        self._lock = threading.Lock()

    def start(self, block_hex: str) -> bool:
        with self._lock:
            self._threads = {t for t in self._threads if t.is_alive()}
            if len(self._threads) >= self._limit:
                log.warning("%d submitted blocks are still being handled: this one is not tried against the merged chains", self._limit)
                return False
            thread = threading.Thread(target=self._handle, args=(block_hex,), name="mm-block")
            self._threads.add(thread)
        thread.start()
        return True

    def wait(self, timeout: float) -> None:
        with self._lock:
            threads = list(self._threads)
        for thread in threads:
            thread.join(timeout)


def add_commitment(template, work_set) -> None:
    """Puts the commitment first in the template's coinbase flags. A template that is not one is left alone."""
    if not isinstance(template, dict) or work_set is None:
        return
    aux = template.get("coinbaseaux")
    if not isinstance(aux, dict):
        aux = {}
    existing = aux.get("flags") if isinstance(aux.get("flags"), str) else ""
    aux["flags"] = work_set.commitment.hex() + existing
    template["coinbaseaux"] = aux


def block_hexes(requests) -> list:
    out = []
    for request in requests:
        if isinstance(request, dict) and request.get("method") == "submitblock":
            params = request.get("params")
            if isinstance(params, list) and params and isinstance(params[0], str):
                out.append(params[0])
    return out


def make_handler(node_url: str, history, on_block, status):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "mmproxy"
        sys_version = ""
        timeout = IDLE_TIMEOUT

        def log_message(self, fmt, *args):  # the default writes every request to stderr
            pass

        def _send(self, code: int, body: bytes, content_type: str = "application/json") -> None:
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/mm/status":
                current = history.current()
                body = {"chains": status(), "committing": current is not None,
                        "root": current.root_display if current else None,
                        "tree": {"size": current.size, "nonce": current.nonce} if current else None}
                self._send(200, json.dumps(body).encode())
            else:
                self._send(404, b'{"error":"not found"}')

        def do_POST(self):
            if not self.path.startswith("/") or self.path.startswith("//"):
                self.close_connection = True
                self._send(400, b'{"error":"the request line must name a path"}')
                return
            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                self._send(411, b'{"error":"a Content-Length is needed"}')
                return
            if length < 0 or length > MAX_BODY:
                self.close_connection = True
                self._send(413, b'{"error":"request too large"}')
                return
            body = self.rfile.read(length)

            try:
                parsed = json.loads(body)
            except ValueError:
                parsed = None
            requests = parsed if isinstance(parsed, list) else [parsed]
            wants_template = any(isinstance(r, dict) and r.get("method") == "getblocktemplate" for r in requests)
            blocks = block_hexes(requests)

            headers = {"Content-Type": self.headers.get("Content-Type", "application/json")}
            if self.headers.get("Authorization"):
                headers["Authorization"] = self.headers["Authorization"]
            forward = urllib.request.Request(node_url.rstrip("/") + self.path, data=body, headers=headers)
            try:
                with urllib.request.urlopen(forward, timeout=FORWARD_TIMEOUT) as response:
                    code, answer = response.status, response.read()
            except urllib.error.HTTPError as e:
                code, answer = e.code, e.read()
            except (urllib.error.URLError, OSError) as e:
                log.warning("the Blazecoin node did not answer: %s", getattr(e, "reason", e))
                self._send(502, json.dumps({"result": None, "error": {"code": -32000, "message": "the Blazecoin node did not answer"}, "id": None}).encode())
                return

            if wants_template and code == 200:
                answer = self._with_commitment(answer, parsed)
            self._send(code, answer)

            # After the pool has its answer. The work in a submitted block is done whatever the node said of the
            # block. But a caller the node turned away for its credentials gets nothing done on its behalf.
            if code not in (401, 403):
                for block_hex in blocks:
                    on_block(block_hex)

        @staticmethod
        def _with_commitment(answer: bytes, request) -> bytes:
            work_set = history.current()
            if work_set is None:
                return answer
            try:
                reply = json.loads(answer)
            except ValueError:
                return answer
            requests = request if isinstance(request, list) else [request]
            replies = reply if isinstance(reply, list) else [reply]
            template_ids = {r.get("id") for r in requests if isinstance(r, dict) and r.get("method") == "getblocktemplate"}
            for one in replies:
                if isinstance(one, dict) and one.get("id") in template_ids and not one.get("error"):
                    add_commitment(one.get("result"), work_set)
            return json.dumps(reply).encode()

    return Handler


def make_server(host: str, port: int, node_url: str, history, on_block, status) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), make_handler(node_url, history, on_block, status))
    server.daemon_threads = True
    return server
