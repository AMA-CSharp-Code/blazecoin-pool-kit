#!/usr/bin/env python3
"""Checks that a Blazecoin node is ready for a pool. It asks the node questions and changes nothing.

    python3 check_node.py --address B...                      log in with the node's cookie file
    python3 check_node.py --miningcore-config config.json     the login and the address your pool itself uses
    BLZ_RPC_USER=... BLZ_RPC_PASSWORD=... python3 check_node.py --url http://10.0.0.5:55413 --address B...

Python 3.9 or later, standard library only. A password is never taken on the command line (other users of the
machine could read it there) and never printed. docs/check-node.md explains each line of the report.

Exit code: 0 ready (there may be warnings), 1 something must be fixed, 2 the checks could not be run.
"""
import argparse
import base64
import http.client
import ipaddress
import json
import os
import re
import socket
import sys
import time
from collections import namedtuple
from pathlib import Path
from urllib.parse import quote, urlsplit

# ---- What is true of Blazecoin mainnet -----------------------------------------------------------------------------

GENESIS = "5d871c1b6ea542c2bb8a3b3ac70028a591bbf81369e90c2446c1a2bbfb89459b"
DEFAULT_PORT = 55413
MIN_VERSION = 20200               # 2.2.0, as getnetworkinfo numbers it
FORK_HEIGHT = 4_750_000
FORK_RULES = ("bip65", "bip66", "csv", "pqminimal")
BLOCK_SECONDS = 30
COIN = 100_000_000
BASE_SUBSIDY = 413 * COIN
HALVING_INTERVAL = 1_051_200
MATURITY = 30

OK, WARN, FAIL, INFO = "OK", "WARN", "FAIL", "INFO"
Result = namedtuple("Result", "level text")


def subsidy(height: int) -> int:
    """The block reward in satoshis, from block 100 on."""
    halvings = height // HALVING_INTERVAL
    return BASE_SUBSIDY >> halvings if halvings < 64 else 0


def blz(satoshis: int) -> str:
    return f"{satoshis / COIN:,.8f}".rstrip("0").rstrip(".") + " BLZ"


def printable(text) -> str:
    """Words that came from a node or a file, made safe to print: one line, not long."""
    return "".join(c if c.isprintable() else " " for c in str(text))[:300]


# ---- Talking to the node -------------------------------------------------------------------------------------------

class SetupError(Exception):
    """The checks cannot be run: no login, no answer, not a node."""


class RpcError(Exception):
    """The node answered a call with an error."""


class Node:
    """The node's RPC, held to a list of calls that only read."""

    READ_ONLY = frozenset({
        "getblockchaininfo", "getblockhash", "getblockheader", "getblocktemplate", "getdeploymentinfo",
        "getnetworkinfo", "validateaddress", "listwallets", "getaddressinfo",
    })

    def __init__(self, url: str, user: str, password: str, timeout: float = 30):
        parts = urlsplit(url)
        try:
            port = parts.port or DEFAULT_PORT
        except ValueError:
            raise SetupError("the address given is not valid: its port is not a number") from None
        if parts.scheme != "http" or not parts.hostname:
            raise SetupError("the address must look like http://127.0.0.1:55413")
        if parts.username or parts.password:
            raise SetupError("do not put the login in the address: use the cookie file, the pool's config or BLZ_RPC_USER and BLZ_RPC_PASSWORD")
        self.host, self.port = parts.hostname, port
        self._auth = "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()
        self._timeout = timeout

    def call(self, method: str, *params, wallet: str = None):
        if method not in self.READ_ONLY:
            raise ValueError(f"{method} is not on the list of read-only calls")
        path = "/" if wallet is None else "/wallet/" + quote(wallet, safe="")
        body = json.dumps({"jsonrpc": "1.0", "id": "check-node", "method": method, "params": list(params)})
        connection = http.client.HTTPConnection(self.host, self.port, timeout=self._timeout)
        try:
            connection.request("POST", path, body, {"Authorization": self._auth, "Content-Type": "application/json"})
            response = connection.getresponse()
            status, raw = response.status, response.read()
        except (OSError, http.client.HTTPException) as e:
            raise SetupError(f"no answer from {self.host}:{self.port} ({printable(e) or type(e).__name__}): is the node running, "
                             "and does it allow RPC from this machine?") from None
        finally:
            connection.close()
        if status == 401:
            raise SetupError("the node refused the login: wrong user or password (or the cookie of another node)")
        if status == 403:
            raise SetupError("the node refuses RPC from this machine: rpcallowip in blazecoin.conf does not include it")
        try:
            answer = json.loads(raw)
            error, result = answer.get("error"), answer.get("result")
        except (ValueError, AttributeError):
            raise SetupError(f"{self.host}:{self.port} answered (HTTP {status}), but not as a Blazecoin node does") from None
        if error:
            message = error.get("message") if isinstance(error, dict) else error
            if isinstance(error, dict) and error.get("code") == -28:
                raise SetupError(f"the node is still starting up ({printable(message)}): try again in a minute")
            raise RpcError(printable(message))
        return result


# ---- Where the login comes from ------------------------------------------------------------------------------------

Login = namedtuple("Login", "url user password address source")


def default_datadirs() -> list:
    """Where the node keeps its data when it is not told otherwise, in the order it looks."""
    if sys.platform == "win32":
        return [Path(os.environ[v]) / "BlazecoinV2.0" for v in ("APPDATA", "LOCALAPPDATA") if os.environ.get(v)]
    if sys.platform == "darwin":
        return [Path.home() / "Library/Application Support/BlazecoinV2.0"]
    return [Path.home() / ".blazecoinv2.0"]


def login_from_cookie(datadirs) -> Login:
    for folder in datadirs:
        try:
            user, _, password = (Path(folder) / ".cookie").read_text(encoding="utf-8").strip().partition(":")
        except FileNotFoundError:
            continue
        except OSError as e:
            raise SetupError(f"the cookie file in {folder} cannot be read ({e.strerror}): run this as the node's user") from None
        return Login(None, user, password, None, f"the cookie in {folder}")
    raise SetupError("no login found. Use --datadir with the node's data folder (the node must be running), --miningcore-config, "
                     "or set BLZ_RPC_USER and BLZ_RPC_PASSWORD. Looked for a cookie file in: " + ", ".join(map(str, datadirs)))


def login_from_miningcore(path: str, pool_id: str) -> Login:
    """The login and address a Miningcore pool uses: the checks then test what the pool will really do."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            pools = json.load(f)["pools"]
        matching = [p for p in pools if (p["id"] == pool_id if pool_id else p.get("coin") == "blazecoin")]
        if len(matching) != 1:
            wanted = f'with the id "{pool_id}"' if pool_id else 'with "coin": "blazecoin"'
            raise SetupError(f"{path} has {len(matching)} pools {wanted}; choose one with --pool")
        daemon = matching[0]["daemons"][0]
        return Login(f"http://{daemon['host']}:{int(daemon['port'])}", str(daemon["user"]), str(daemon["password"]),
                     matching[0].get("address"), f"{path}, pool {printable(matching[0].get('id'))}")
    except OSError as e:
        raise SetupError(f"{path} cannot be read ({e.strerror})") from None
    except ValueError as e:
        raise SetupError(f"{path} is not plain JSON ({printable(e)}); if it has comments, use the cookie or the environment instead") from None
    except (KeyError, IndexError, TypeError):
        raise SetupError(f"{path} does not look like a Miningcore config: it needs pools, each with its daemons") from None


def find_login(args, env) -> Login:
    if args.miningcore_config:
        return login_from_miningcore(args.miningcore_config, args.pool)
    if args.datadir:
        return login_from_cookie([args.datadir])
    if env.get("BLZ_RPC_USER") and env.get("BLZ_RPC_PASSWORD"):
        return Login(None, env["BLZ_RPC_USER"], env["BLZ_RPC_PASSWORD"], None, "BLZ_RPC_USER and BLZ_RPC_PASSWORD")
    return login_from_cookie(default_datadirs())


# ---- The checks: each takes the node and what is known so far, and yields results -----------------------------------

class Facts:
    """What every check may use: the chain as the node reported it, and the pool's address."""

    def __init__(self, chain: dict, address: str = None):
        self.main = chain["chain"] == "main"
        self.chain = chain
        self.height = int(chain["blocks"])
        self.address = address or None


def check_chain(node, facts):
    if not facts.main:
        yield Result(WARN, f"this node is on {printable(facts.chain['chain'])}, a test chain: the checks that only mean something on mainnet are left out")
        return
    if node.call("getblockhash", 0) != GENESIS:
        yield Result(FAIL, "this is not a Blazecoin node: its first block is another coin's. Check the port in your pool's config")
        return
    yield Result(OK, "Blazecoin mainnet")


def check_version(node, facts):
    info = node.call("getnetworkinfo")
    version, name = int(info["version"]), printable(info["subversion"])
    if version < MIN_VERSION:
        yield Result(FAIL, f"version {name}: upgrade to 2.2.0 or later, which every pool needs before block {FORK_HEIGHT:,}")
    else:
        yield Result(OK, f"version {name}")
    peers = int(info["connections"])
    inbound = int(info.get("connections_in", 0))
    if peers == 0:
        yield Result(FAIL, "no connections to other nodes: blocks you find would go nowhere")
    elif peers < 4:
        yield Result(WARN, f"only {peers} connection(s) to other nodes: a few more make it surer that your blocks spread quickly")
    else:
        yield Result(OK, f"{peers} connections to other nodes")
    if facts.main and peers and not inbound:
        yield Result(WARN, "nobody has connected to this node from outside: open P2P port 55414 inbound so your blocks spread quickly "
                           "(ignore this if the node has only just started)")


def check_synced(node, facts):
    blocks, headers = facts.height, int(facts.chain["headers"])
    if facts.chain["initialblockdownload"]:
        yield Result(FAIL, f"still syncing: block {blocks:,} of {headers:,}. Wait for it to finish before you point a pool at it")
        return
    if headers - blocks > 2:
        yield Result(FAIL, f"{headers - blocks:,} blocks behind the headers it knows ({blocks:,} of {headers:,})")
        return
    if facts.main:
        age = int(time.time() - int(node.call("getblockheader", facts.chain["bestblockhash"])["time"]))
        if age > 3600:
            yield Result(FAIL, f"the newest block is {age // 60} minutes old: the node has lost touch with the network, or this machine's clock is wrong")
            return
        if age < -600:
            yield Result(FAIL, f"the newest block is {-age // 60} minutes in the future: this machine's clock is slow")
            return
        if age > 900:
            yield Result(WARN, f"the newest block is {age // 60} minutes old. Blocks can be slow for a while after a large miner leaves; run this again soon")
    yield Result(OK, f"synced to block {blocks:,}")


def check_fork(node, facts):
    if not facts.main:
        return
    rules = node.call("getdeploymentinfo")["deployments"]
    missing = [r for r in FORK_RULES if r not in rules or rules[r].get("height") != FORK_HEIGHT]
    left = FORK_HEIGHT - facts.height
    when = f"about {left * BLOCK_SECONDS / 86400:,.0f} days away" if left > 0 else "in force"
    if missing:
        yield Result(FAIL, f"not ready for the soft fork at block {FORK_HEIGHT:,} ({when}): this node does not have {', '.join(missing)} at that height. Upgrade it")
    else:
        yield Result(OK, f"ready for the soft fork at block {FORK_HEIGHT:,} ({when})")


def check_address(node, facts):
    if facts.address is None:
        yield Result(WARN, "no pool address given: add --address to check it")
        return
    address = printable(facts.address)
    answer = node.call("validateaddress", facts.address)
    if not answer.get("isvalid"):
        yield Result(FAIL, f"the pool address {address} is not a valid address on this chain")
        return
    if not re.fullmatch(r"76a914[0-9a-f]{40}88ac", answer.get("scriptPubKey", "")):
        yield Result(FAIL, f"the pool address {address} is valid, but not a legacy B... address, and pool software builds its block reward for those only. "
                           'Get one with: getnewaddress "pool" legacy')
        return
    yield Result(OK, f"the pool address {address} is a legacy address, as pool software needs")
    try:
        wallets = node.call("listwallets")
        owner = next((w for w in wallets if node.call("getaddressinfo", facts.address, wallet=w).get("ismine")), None)
    except RpcError:
        wallets, owner = [], None   # a node built or started without a wallet
    if owner is not None:
        yield Result(INFO, f'its key is in this node\'s wallet "{printable(owner)}": this node can send payouts')
    else:
        yield Result(INFO, "its key is in no wallet loaded on this node: right for a second region or a pool that pays by other means, "
                           "wrong for the node your pool sends payouts from")


def check_template(node, facts):
    started = time.monotonic()
    try:
        template = node.call("getblocktemplate", {"rules": ["segwit"]})
    except RpcError as e:
        yield Result(FAIL, f"the node gives no work (getblocktemplate): {e}")
        return
    took = time.monotonic() - started
    height = int(template["height"])
    problems = []
    if int(template["version"]) < 4:
        problems.append(f"block version {template['version']}, and 4 or above is needed from block {FORK_HEIGHT:,}")
    if facts.main:
        expected = subsidy(height) + sum(int(tx.get("fee", 0)) for tx in template["transactions"])
        if int(template["coinbasevalue"]) != expected:
            problems.append(f"a reward of {blz(int(template['coinbasevalue']))}, where {blz(expected)} is right")
    if problems:
        yield Result(FAIL, f"work for block {height:,} looks wrong: " + "; ".join(problems))
        return
    yield Result(OK, f"gives work: block {height:,}, worth {blz(int(template['coinbasevalue']))}")
    if took > 1:
        yield Result(WARN, f"the template took {took:.1f} s: pool software asks about twice a second, so look at the disk and the load on this machine")


def check_exposure(node, facts):
    """What can be told from here only: whether the RPC was reached over an address the internet can reach."""
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(node.host, node.port, type=socket.SOCK_STREAM)}
    except OSError:
        return
    if any(ipaddress.ip_address(a.split("%")[0]).is_global for a in addresses):
        yield Result(FAIL, f"RPC answers on {node.host}, a public address: anyone can try to log in. Bind it to 127.0.0.1 or a private address and firewall port {node.port}")


def check_reminders(node, facts):
    yield Result(INFO, f"a block reward can be spent after {MATURITY} confirmations; pool software that waits for more is fine")


CHECKS = (check_chain, check_version, check_synced, check_fork, check_address, check_template, check_exposure, check_reminders)


def run_checks(node, address=None, checks=CHECKS):
    """Every result, in order. A check the node answers with an error is reported as failed; the others still run."""
    facts = Facts(node.call("getblockchaininfo"), address)
    for check in checks:
        name = check.__name__[len("check_"):]
        try:
            for result in check(node, facts):
                yield result
                if check is check_chain and result.level == FAIL:
                    return   # another coin's node: nothing else it says matters
        except RpcError as e:
            yield Result(FAIL, f"the {name} check got an error from the node: {e}")
        except (KeyError, TypeError, ValueError) as e:
            yield Result(FAIL, f"the {name} check got an answer it does not understand ({type(e).__name__}: {printable(e)})")


# ---- The command ---------------------------------------------------------------------------------------------------

def parse(argv):
    parser = argparse.ArgumentParser(description="Checks that a Blazecoin node is ready for a pool. Reads only; changes nothing.")
    parser.add_argument("--url", help=f"the node's RPC address (default http://127.0.0.1:{DEFAULT_PORT}, or the one in the pool's config)")
    parser.add_argument("--address", help="the pool address to check (default: the one in the pool's config)")
    parser.add_argument("--datadir", help="the node's data folder, to log in with its cookie file")
    parser.add_argument("--miningcore-config", metavar="FILE", help="take the login, node address and pool address from this Miningcore config")
    parser.add_argument("--pool", metavar="ID", help="which pool in that config (default: the one whose coin is blazecoin)")
    return parser.parse_args(argv)


def main(argv=None, env=None, out=print) -> int:
    args = parse(argv)
    try:
        login = find_login(args, os.environ if env is None else env)
        node = Node(args.url or login.url or f"http://127.0.0.1:{DEFAULT_PORT}", login.user, login.password)
        out(f"Checking the node at {node.host}:{node.port}, logged in with {login.source}\n")
        levels = []
        for result in run_checks(node, args.address or login.address):
            levels.append(result.level)
            out(f"{result.level:<5} {result.text}")
    except SetupError as e:
        out(f"The checks could not be run: {e}")
        return 2
    except RpcError as e:
        out(f"The checks could not be run: the node answered with an error: {e}")
        return 2
    failed, warned = levels.count(FAIL), levels.count(WARN)
    if failed:
        out(f"\nNOT READY: {failed} to fix" + (f", {warned} warning(s)" if warned else ""))
        return 1
    out("\nREADY" + (f", with {warned} warning(s)" if warned else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
