"""One JSON-RPC call to one node, and nothing else."""
import base64
import json
import urllib.error
import urllib.request


class RpcError(Exception):
    """The node answered, and its answer was an error."""

    def __init__(self, code, message):
        super().__init__(f"{message} (code {code})")
        self.code = code


class RpcUnreachable(Exception):
    """No usable answer: the node is down, slow, or not a node."""


class RpcClient:
    def __init__(self, url: str, user: str, password: str, timeout: float = 15.0):
        self._url = url
        self._auth = "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()
        self._timeout = timeout

    def call(self, method: str, *params):
        body = json.dumps({"jsonrpc": "1.0", "id": "mmproxy", "method": method, "params": list(params)}).encode()
        request = urllib.request.Request(self._url, data=body, headers={"Content-Type": "application/json", "Authorization": self._auth})
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                text = response.read()
        except urllib.error.HTTPError as e:
            text = e.read()  # a node sends its JSON error with a 404 or 500
        except (urllib.error.URLError, OSError) as e:
            raise RpcUnreachable(f"{method}: {getattr(e, 'reason', e)}") from None
        try:
            answer = json.loads(text)
        except ValueError:
            raise RpcUnreachable(f"{method}: the answer was not JSON") from None
        if not isinstance(answer, dict):
            raise RpcUnreachable(f"{method}: the answer was not a JSON-RPC reply")
        if answer.get("error"):
            error = answer["error"]
            raise RpcError(error.get("code"), error.get("message"))
        return answer.get("result")
