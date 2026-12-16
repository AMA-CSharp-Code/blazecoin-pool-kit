"""python -m unittest discover -s tools/tests     (from the kit's folder; no node needed)"""
import json
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_node as c  # noqa: E402

LEGACY = "76a914" + "ab" * 20 + "88ac"


def good_answers(height=4_519_846):
    return {
        "getblockchaininfo": {"chain": "main", "blocks": height, "headers": height, "initialblockdownload": False, "bestblockhash": "aa"},
        "getblockhash": c.GENESIS,
        "getnetworkinfo": {"version": 20200, "subversion": "/Blazecoin:2.2.0/", "connections": 12, "connections_in": 4},
        "getblockheader": {"time": int(time.time()) - 20},
        "getdeploymentinfo": {"deployments": {r: {"height": c.FORK_HEIGHT, "active": False} for r in c.FORK_RULES}},
        "validateaddress": {"isvalid": True, "scriptPubKey": LEGACY},
        "listwallets": ["pool"],
        "getaddressinfo": {"ismine": True},
        "getblocktemplate": {"height": height + 1, "version": 0x20000000, "transactions": [{"fee": 500}], "coinbasevalue": 2_581_250_500,
                             "default_witness_commitment": "6a24aa21a9ed"},
    }


class FakeNode:
    host, port = "127.0.0.1", 55413

    def __init__(self, **changes):
        self.answers = {**good_answers(), **changes}

    def call(self, method, *params, wallet=None):
        answer = self.answers[method]
        if isinstance(answer, Exception):
            raise answer
        return answer


def report(address="Bpool", **changes):
    return list(c.run_checks(FakeNode(**changes), address))


def fails(results):
    return [r.text for r in results if r.level == c.FAIL]


class Checks(unittest.TestCase):
    def one_fail(self, words, **changes):
        found = fails(report(**changes))
        self.assertEqual(len(found), 1, found)
        self.assertIn(words, found[0])

    def test_a_good_node_has_nothing_to_fix(self):
        results = report()
        self.assertEqual([r for r in results if r.level in (c.FAIL, c.WARN)], [])
        self.assertTrue(any("gives work: block 4,519,847, worth 25.812505 BLZ" in r.text for r in results))

    def test_another_coins_node_stops_the_report(self):
        results = report(getblockhash="12a765e31ffd4059bada1e25190f6e98c99d9714d334efa41a195a7e7e04bfe2")
        self.assertEqual(len(results), 1)
        self.assertIn("not a Blazecoin node", results[0].text)

    def test_an_old_version(self):
        self.one_fail("upgrade to 2.2.0", getnetworkinfo={"version": 20106, "subversion": "/Blazecoin:2.1.6/", "connections": 9, "connections_in": 1})

    def test_no_connections(self):
        self.one_fail("no connections", getnetworkinfo={"version": 20200, "subversion": "x", "connections": 0, "connections_in": 0})

    def test_nobody_connecting_in_is_a_warning(self):
        results = report(getnetworkinfo={"version": 20200, "subversion": "x", "connections": 8, "connections_in": 0})
        self.assertEqual([r.level for r in results if "55414 inbound" in r.text], [c.WARN])
        self.assertEqual(fails(results), [])

    def test_still_syncing(self):
        chain = {**good_answers()["getblockchaininfo"], "initialblockdownload": True, "blocks": 10}
        self.assertTrue(any("still syncing: block 10 of 4,519,846" in t for t in fails(report(getblockchaininfo=chain))))

    def test_behind_its_headers(self):
        chain = {**good_answers()["getblockchaininfo"], "headers": 4_519_900}
        self.one_fail("54 blocks behind", getblockchaininfo=chain)

    def test_age_of_the_newest_block(self):
        self.one_fail("lost touch", getblockheader={"time": int(time.time()) - 7300})
        self.one_fail("in the future", getblockheader={"time": int(time.time()) + 1300})
        slow = report(getblockheader={"time": int(time.time()) - 1200})
        self.assertEqual(fails(slow), [])
        self.assertTrue(any(r.level == c.WARN and "20 minutes old" in r.text for r in slow))

    def test_fork_rule_missing_or_at_another_height(self):
        rules = good_answers()["getdeploymentinfo"]["deployments"]
        without = {k: v for k, v in rules.items() if k != "pqminimal"}
        self.one_fail("does not have pqminimal", getdeploymentinfo={"deployments": without})
        self.one_fail("does not have csv", getdeploymentinfo={"deployments": {**rules, "csv": {"height": 1}}})

    def test_fork_in_force(self):
        texts = [r.text for r in c.run_checks(FakeNode(**good_answers(c.FORK_HEIGHT + 5)), "Bpool")]
        self.assertTrue(any("(in force)" in t for t in texts))

    def test_addresses(self):
        self.one_fail("not a valid address", validateaddress={"isvalid": False})
        self.one_fail("not a legacy", validateaddress={"isvalid": True, "scriptPubKey": "5220" + "00" * 32})
        self.assertTrue(any(r.level == c.WARN and "no pool address" in r.text for r in report(address=None)))
        self.assertTrue(any(r.level == c.WARN and "no pool address" in r.text for r in report(address="")))

    def test_the_address_key(self):
        self.assertTrue(any('wallet "pool"' in r.text for r in report()))
        for answer in ({"getaddressinfo": {"ismine": False}}, {"listwallets": []}, {"listwallets": c.RpcError("Method not found")}):
            results = report(**answer)
            self.assertTrue(any(r.level == c.INFO and "in no wallet" in r.text for r in results), answer)
            self.assertEqual(fails(results), [])

    def test_template(self):
        good = good_answers()["getblocktemplate"]
        self.one_fail("25.8125 BLZ, where 25.812505 BLZ is right", getblocktemplate={**good, "coinbasevalue": 2_581_250_000})
        self.one_fail("block version 2", getblocktemplate={**good, "version": 2})
        self.one_fail("gives no work (getblocktemplate): not connected", getblocktemplate=c.RpcError("not connected"))

    def test_a_test_chain_leaves_the_mainnet_checks_out(self):
        chain = {"chain": "regtest", "blocks": 101, "headers": 101, "initialblockdownload": False, "bestblockhash": "aa"}
        results = report(getblockchaininfo=chain, getblockhash="other", getdeploymentinfo=c.RpcError("must not be asked"),
                         getblockheader=c.RpcError("must not be asked"), getblocktemplate={**good_answers()["getblocktemplate"], "coinbasevalue": 50 * c.COIN})
        self.assertEqual(fails(results), [])

    def test_one_failed_check_does_not_stop_the_others(self):
        results = report(getdeploymentinfo=c.RpcError("boom"), getnetworkinfo={})
        self.assertEqual(len(fails(results)), 2)
        self.assertTrue(any("gives work" in r.text for r in results))

    def test_rpc_on_a_public_address(self):
        node = FakeNode()
        node.host = "1.1.1.1"
        self.assertTrue(any("public address" in t for t in fails(c.run_checks(node, "Bpool"))))

    def test_subsidy(self):
        self.assertEqual(c.subsidy(4_519_847), 2_581_250_000)
        self.assertEqual(c.subsidy(5_255_999), 2_581_250_000)
        self.assertEqual(c.subsidy(5_256_000), 1_290_625_000)


class Logins(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def config(self, *pools):
        path = self.folder / "config.json"
        path.write_text(json.dumps({"pools": list(pools)}), encoding="utf-8")
        return str(path)

    @staticmethod
    def pool(pool_id="blz", coin="blazecoin"):
        return {"id": pool_id, "coin": coin, "address": "Bpool", "daemons": [{"host": "10.0.0.5", "port": 55413, "user": "u", "password": "secret"}]}

    def test_cookie(self):
        (self.folder / ".cookie").write_text("__cookie__:abc:def\n", encoding="utf-8")
        login = c.login_from_cookie([self.folder / "absent", self.folder])
        self.assertEqual((login.user, login.password), ("__cookie__", "abc:def"))
        with self.assertRaises(c.SetupError):
            c.login_from_cookie([self.folder / "absent"])

    def test_miningcore(self):
        login = c.login_from_miningcore(self.config(self.pool("ltc", "litecoin"), self.pool()), None)
        self.assertEqual((login.url, login.user, login.password, login.address), ("http://10.0.0.5:55413", "u", "secret", "Bpool"))
        self.assertNotIn("secret", login.source)

    def test_miningcore_that_cannot_be_used(self):
        for path in (self.config(), self.config(self.pool("a"), self.pool("b")), self.config({"id": "blz", "coin": "blazecoin"}), str(self.folder / "none.json")):
            with self.assertRaises(c.SetupError):
                c.login_from_miningcore(path, None)
        self.assertEqual(c.login_from_miningcore(self.config(self.pool("a"), self.pool("b")), "b").user, "u")
        (self.folder / "config.json").write_text("{ // a comment\n}", encoding="utf-8")
        with self.assertRaisesRegex(c.SetupError, "not plain JSON"):
            c.login_from_miningcore(str(self.folder / "config.json"), None)

    def test_environment(self):
        login = c.find_login(c.parse([]), {"BLZ_RPC_USER": "u", "BLZ_RPC_PASSWORD": "secret"})
        self.assertEqual((login.user, login.password), ("u", "secret"))
        self.assertNotIn("secret", login.source)


class Server(BaseHTTPRequestHandler):
    status, raw, seen = 200, None, []

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).seen.append((self.path, request["method"], self.headers["Authorization"]))
        raw = self.raw if self.raw is not None else json.dumps({"result": good_answers()[request["method"]], "error": None}).encode()
        self.send_response(self.status)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):
        pass


class OverHttp(unittest.TestCase):
    def setUp(self):
        Server.status, Server.raw, Server.seen = 200, None, []
        self.server = HTTPServer(("127.0.0.1", 0), Server)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def run_main(self, *extra):
        lines = []
        code = c.main(["--url", self.url, "--address", "Bpool", *extra], {"BLZ_RPC_USER": "u", "BLZ_RPC_PASSWORD": "topsecret"}, lines.append)
        return code, "\n".join(lines)

    def test_ready(self):
        code, text = self.run_main()
        self.assertEqual(code, 0, text)
        self.assertTrue(text.endswith("READY"))
        self.assertNotIn("topsecret", text)
        self.assertIn(("/wallet/pool", "getaddressinfo"), [s[:2] for s in Server.seen])
        self.assertLessEqual({s[1] for s in Server.seen}, c.Node.READ_ONLY)

    def test_answers_that_end_the_run(self):
        starting = json.dumps({"result": None, "error": {"code": -28, "message": "Loading block index"}}).encode()
        for status, raw, words in ((401, b"", "refused the login"), (403, b"", "rpcallowip"), (200, b"<html>", "not as a Blazecoin node"),
                                   (500, starting, "still starting up"), (200, b"[]", "not as a Blazecoin node")):
            Server.status, Server.raw = status, raw
            code, text = self.run_main()
            self.assertEqual(code, 2, text)
            self.assertIn(words, text)

    def test_nobody_there(self):
        self.url = "http://127.0.0.1:1"
        code, text = self.run_main()
        self.assertEqual(code, 2)
        self.assertIn("is the node running", text)

    def test_only_reading_calls_are_made(self):
        node = c.Node(self.url, "u", "p")
        for method in ("sendtoaddress", "stop", "submitblock", "generatetoaddress", "dumpprivkey"):
            with self.assertRaises(ValueError):
                node.call(method)
        self.assertEqual(Server.seen, [])

    def test_bad_addresses_for_the_node(self):
        for url in ("127.0.0.1:55413", "https://127.0.0.1", "http://u:p@127.0.0.1:55413", "http://127.0.0.1:abc"):
            with self.assertRaises(c.SetupError):
                c.Node(url, "u", "p")


if __name__ == "__main__":
    unittest.main()
