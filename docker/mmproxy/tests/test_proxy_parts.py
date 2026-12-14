import json
import os
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

from mmproxy import auxpow, config, workset
from mmproxy.auxchains import AuxChain, AuxWork
from mmproxy.journal import Journal
from mmproxy.merged import MergedMiner
from mmproxy.poller import Poller
from mmproxy.proxy import add_commitment, make_server
from mmproxy.rpc import RpcClient, RpcError, RpcUnreachable
from tests import helpers

EASY = auxpow.target_from_bits(helpers.EASY_BITS)
HARD = auxpow.target_from_bits(helpers.HARD_BITS)


def work(chain, chain_id, n, target=EASY, height=100):
    return AuxWork(chain, chain_id, (bytes([n]) * 32).hex(), target, height)


class FakeChain:
    def __init__(self, outcomes=None):
        self.submitted = []
        self._outcomes = list(outcomes or [])

    def submit(self, hash_display, proof_hex):
        self.submitted.append((hash_display, proof_hex))
        return self._outcomes.pop(0) if self._outcomes else ("accepted", "")


class TempDir(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = os.path.join(self._tmp.name, "data", "merged.jsonl")


class WorkSets(unittest.TestCase):
    def test_every_chain_sits_in_its_expected_slot_and_its_branch_leads_to_the_root(self):
        works = [work("DOGE", 98, 1), work("DINGO", 50, 2), work("PEP", 63, 3)]
        s = workset.build(works)
        self.assertEqual({p.work.chain for p in s.placed}, {"DOGE", "DINGO", "PEP"})
        root = bytes.fromhex(s.root_display)[::-1]
        for p in s.placed:
            self.assertEqual(p.slot, auxpow.expected_slot(s.nonce, p.work.chain_id, s.size))
            leaf = auxpow.display_to_internal(p.work.hash_display)
            self.assertEqual(auxpow.root_from_branch(leaf, p.branch, p.slot), root)
        self.assertEqual(auxpow.find_commitment(b"\x2c" + s.commitment), (s.root_display, s.size, s.nonce))

    def test_one_chain_alone_commits_to_its_own_hash(self):
        s = workset.build([work("DOGE", 98, 9)])
        self.assertEqual((s.size, s.nonce, s.root_display), (1, 0, (b"\x09" * 32).hex()))
        self.assertEqual(s.placed[0].branch, ())

    def test_no_work_or_a_shared_chain_id_is_refused(self):
        with self.assertRaises(ValueError):
            workset.build([])
        with self.assertRaises(ValueError):
            workset.build([work("A", 98, 1), work("B", 98, 2)])

    def test_history_keeps_recent_sets_by_root_and_forgets_the_oldest(self):
        history = workset.WorkHistory(keep=3)
        sets = [workset.build([work("DOGE", 98, n)]) for n in range(1, 6)]
        for s in sets:
            history.publish(s)
        self.assertIs(history.current(), sets[-1])
        self.assertIsNone(history.find(sets[0].root_display))
        self.assertIs(history.find(sets[2].root_display), sets[2])
        history.publish(None)  # no chain has work: nothing is committed to, the old sets can still be matched
        self.assertIsNone(history.current())
        self.assertIs(history.find(sets[4].root_display), sets[4])


class Journals(TempDir):
    def test_a_proof_is_on_disk_before_its_answer_and_an_answered_one_is_not_handed_in_again(self):
        j = Journal(self.path)
        j.found("DOGE:aa", "DOGE", "aa", "beef", "parent", 7)
        self.assertEqual([r["id"] for r in Journal.unanswered(self.path, 600)], ["DOGE:aa"])
        j.outcome("DOGE:aa", "accepted", "")
        j.found("DOGE:bb", "DOGE", "bb", "f00d", "parent2", 8)
        j.outcome("DOGE:bb", "unknown", "timed out")
        j.found("DOGE:cc", "DOGE", "cc", "cafe", "parent3", 9)
        j.outcome("DOGE:cc", "rejected", "stale")
        j.close()

        pending = Journal.unanswered(self.path, 600)
        self.assertEqual([(r["id"], r["proof"]) for r in pending], [("DOGE:bb", "f00d")])  # no answer is not a no
        self.assertEqual(len(Journal.read(self.path)), 6)

    def test_an_old_proof_is_left_alone_and_a_line_cut_short_is_skipped(self):
        j = Journal(self.path)
        j.found("DOGE:aa", "DOGE", "aa", "beef", "parent", 7)
        j.close()
        self.assertEqual(Journal.unanswered(self.path, 600, now=int(time.time()) + 601), [])
        with open(self.path, "a", encoding="utf-8") as f:
            f.write('{"id":"DOGE:zz","state":"found","chain":"DOGE","hash":"zz","pro')  # the power went here
        self.assertEqual([r["id"] for r in Journal.read(self.path)], ["DOGE:aa"])
        self.assertEqual(Journal.read(os.path.join(self._tmp.name, "nothing-here")), [])

    def test_a_journal_past_its_size_is_put_aside_at_start_up_after_its_unanswered_proofs_are_read(self):
        j = Journal(self.path)
        j.found("DOGE:aa:p", "DOGE", "aa", "beef" * 200, "p", 7)
        j.close()
        pending = Journal.unanswered(self.path, 600)   # read first, as the proxy does at start-up
        Journal(self.path, max_bytes=100).close()
        self.assertEqual([r["id"] for r in pending], ["DOGE:aa:p"])
        self.assertEqual(Journal.read(self.path), [])
        self.assertEqual([r["id"] for r in Journal.read(self.path + ".1")], ["DOGE:aa:p"])
        Journal(self.path, max_bytes=100).close()      # under the size: left where it is
        self.assertTrue(os.path.exists(self.path + ".1"))

    def test_an_answer_is_written_as_one_line_whatever_the_node_said(self):
        j = Journal(self.path)
        j.found("DOGE:aa:p", "DOGE", "aa", "beef", "p", 7)
        j.outcome("DOGE:aa:p", "rejected", "first line\nsecond line\r\n\tthird")
        j.close()
        records = Journal.read(self.path)
        self.assertEqual(len(records), 2)
        self.assertEqual(records[1]["detail"], "first line second line third")

    def test_the_journal_file_is_for_its_owner(self):
        Journal(self.path).close()
        if os.name == "posix":
            self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)
            self.assertEqual(os.stat(os.path.dirname(self.path)).st_mode & 0o777, 0o700)


class Merging(TempDir):
    def setUp(self):
        super().setUp()
        self.history = workset.WorkHistory()
        self.journal = Journal(self.path)
        self.addCleanup(self.journal.close)

    def miner(self, works, chains):
        s = workset.build(works)
        self.history.publish(s)
        return s, MergedMiner(self.history, chains, self.journal)

    def test_a_block_that_meets_a_chains_target_is_written_down_then_handed_in_with_a_proof_that_checks_out(self):
        doge, dingo = FakeChain(), FakeChain()
        s, miner = self.miner([work("DOGE", 98, 1), work("DINGO", 50, 2, target=HARD)], {"DOGE": doge, "DINGO": dingo})
        raw = helpers.mined_block(b"\x02\x10\x27\x2c" + s.commitment + b"\x04pool", EASY, extra_txs=[helpers.plain_tx(1)])

        results = miner.on_parent_block(raw)

        self.assertEqual(results, [("DOGE", "accepted", "")])
        self.assertEqual(dingo.submitted, [])  # its target was not met
        hash_display, proof_hex = doge.submitted[0]
        self.assertEqual(hash_display, (b"\x01" * 32).hex())
        # The proof, checked the way a merged chain checks it.
        parent = auxpow.ParentBlock(raw)
        proof = auxpow.Reader(bytes.fromhex(proof_hex))
        proof.take(len(parent.coinbase) + 32)
        coinbase_branch = [proof.take(32) for _ in range(proof.varint())]
        proof.take(4)
        chain_branch = [proof.take(32) for _ in range(proof.varint())]
        chain_index = int.from_bytes(proof.take(4), "little")
        header = proof.take(80)
        self.assertEqual(auxpow.root_from_branch(auxpow.sha256d(parent.coinbase), coinbase_branch, 0), header[36:68])
        root = auxpow.root_from_branch(auxpow.display_to_internal(hash_display), chain_branch, chain_index)
        self.assertEqual(auxpow.find_commitment(parent.coinbase_script), (auxpow.internal_to_display(root), s.size, s.nonce))
        self.assertEqual(chain_index, auxpow.expected_slot(s.nonce, 98, s.size))
        self.assertLessEqual(auxpow.hash_to_int(auxpow.scrypt_pow(header)), EASY)
        # And the journal: found before the answer.
        entry_id = f"DOGE:{hash_display}:{auxpow.internal_to_display(parent.hash)}"
        states = [(r["id"], r["state"]) for r in Journal.read(self.path)]
        self.assertEqual(states, [(entry_id, "found"), (entry_id, "accepted")])

    def test_a_block_found_on_work_from_a_few_seconds_ago_still_counts(self):
        doge = FakeChain()
        old, miner = self.miner([work("DOGE", 98, 1)], {"DOGE": doge})
        self.history.publish(workset.build([work("DOGE", 98, 2)]))  # the chain moved on; the pool had not caught up
        raw = helpers.mined_block(b"\x2c" + old.commitment, EASY)

        self.assertEqual(miner.on_parent_block(raw), [("DOGE", "accepted", "")])
        self.assertEqual(doge.submitted[0][0], (b"\x01" * 32).hex())

    def test_a_block_with_no_commitment_or_one_this_proxy_never_made_or_no_block_at_all_wins_nothing(self):
        doge = FakeChain()
        s, miner = self.miner([work("DOGE", 98, 1)], {"DOGE": doge})
        foreign = auxpow.commitment(b"\x77" * 32, 1, 0)
        wrong_tree = auxpow.commitment(bytes.fromhex(s.root_display)[::-1], 4, 0)
        for script in (b"\x04pool", b"\x2c" + foreign, b"\x2c" + wrong_tree, b"\x2c" + s.commitment + b"\x2c" + s.commitment):
            self.assertEqual(miner.on_parent_block(helpers.mined_block(script, EASY)), [])
        for junk in (b"", b"\x00" * 79, b"not a block at all" * 10):
            self.assertEqual(miner.on_parent_block(junk), [])
        self.assertEqual(doge.submitted, [])
        self.assertEqual(Journal.read(self.path), [])

    def test_a_proxy_that_dies_while_handing_a_proof_in_has_it_on_disk_and_hands_it_in_at_the_next_start(self):
        class Dies:
            def submit(self, hash_display, proof_hex):
                raise KeyboardInterrupt  # the process is gone at this point

        s, miner = self.miner([work("DOGE", 98, 1)], {"DOGE": Dies()})
        raw = helpers.mined_block(b"\x2c" + s.commitment, EASY)
        with self.assertRaises(KeyboardInterrupt):
            miner.on_parent_block(raw)

        pending = Journal.unanswered(self.path, 600)
        self.assertEqual(len(pending), 1)
        doge = FakeChain()
        MergedMiner(self.history, {"DOGE": doge}, self.journal).resubmit(pending)
        self.assertEqual(doge.submitted, [(pending[0]["hash"], pending[0]["proof"])])
        self.assertEqual(Journal.unanswered(self.path, 600), [])

    def test_a_second_block_found_on_merged_work_already_won_is_not_handed_in_or_written_down_as_a_win(self):
        doge = FakeChain()  # like a real node, it would say yes to a second proof of a block it holds
        s, miner = self.miner([work("DOGE", 98, 1)], {"DOGE": doge})
        first = helpers.mined_block(b"\x2c" + s.commitment + b"\x01a", EASY)
        second = helpers.mined_block(b"\x2c" + s.commitment + b"\x01b", EASY)

        self.assertEqual(miner.on_parent_block(first), [("DOGE", "accepted", "")])
        self.assertEqual(miner.on_parent_block(second), [("DOGE", "already-won", "")])

        self.assertEqual(len(doge.submitted), 1)
        records = Journal.read(self.path)
        self.assertEqual([r["state"] for r in records], ["found", "accepted"])
        self.assertEqual(records[0]["parent"], auxpow.internal_to_display(auxpow.ParentBlock(first).hash))

    def test_work_that_was_refused_or_got_no_answer_can_still_be_won_by_a_later_block(self):
        doge = FakeChain([("unknown", "x"), ("unknown", "x"), ("unknown", "x"), ("accepted", "")])
        s, miner = self.miner([work("DOGE", 98, 1)], {"DOGE": doge})
        first = helpers.mined_block(b"\x2c" + s.commitment + b"\x01a", EASY)
        second = helpers.mined_block(b"\x2c" + s.commitment + b"\x01b", EASY)

        self.assertEqual(miner.on_parent_block(first)[0][1], "unknown")
        self.assertEqual(miner.on_parent_block(second), [("DOGE", "accepted", "")])
        ids = {r["id"] for r in Journal.read(self.path)}
        self.assertEqual(len(ids), 2)  # two proofs, two ids: each answer is tied to its own

    def test_two_blocks_at_the_same_moment_are_handed_in_one_after_the_other(self):
        import threading

        order, gate = [], threading.Event()

        class Slow:
            def submit(self, hash_display, proof_hex):
                order.append("in")
                gate.wait(2)
                order.append("out")
                return "accepted", ""

        s, miner = self.miner([work("DOGE", 98, 1)], {"DOGE": Slow()})
        blocks = [helpers.mined_block(b"\x2c" + s.commitment + bytes([1, n]), EASY) for n in (1, 2)]
        threads = [threading.Thread(target=miner.on_parent_block, args=(b,)) for b in blocks]
        for t in threads:
            t.start()
        gate.set()
        for t in threads:
            t.join(10)
        self.assertEqual(order, ["in", "out"])  # the second saw the block won and did not go in

    def test_no_answer_is_offered_again_at_once_and_a_no_is_final(self):
        slow = FakeChain([("unknown", "timed out"), ("unknown", "timed out"), ("accepted", "")])
        s, miner = self.miner([work("DOGE", 98, 1)], {"DOGE": slow})
        raw = helpers.mined_block(b"\x2c" + s.commitment, EASY)
        self.assertEqual(miner.on_parent_block(raw), [("DOGE", "accepted", "")])
        self.assertEqual(len(slow.submitted), 3)

        refused = FakeChain([("rejected", "stale")])
        s, miner = self.miner([work("PEP", 63, 3)], {"PEP": refused})
        self.assertEqual(miner.on_parent_block(helpers.mined_block(b"\x2c" + s.commitment, EASY)), [("PEP", "rejected", "stale")])
        self.assertEqual(len(refused.submitted), 1)

    def test_after_a_restart_unanswered_proofs_are_handed_in_and_their_answers_recorded(self):
        self.journal.found("DOGE:aa", "DOGE", "aa", "beef", "parent", 7)
        self.journal.found("GONE:bb", "GONE", "bb", "f00d", "parent", 7)  # a chain no longer configured
        doge = FakeChain()
        miner = MergedMiner(self.history, {"DOGE": doge}, self.journal)

        results = miner.resubmit(Journal.unanswered(self.path, 600))

        self.assertEqual(results, [("DOGE", "accepted", "")])
        self.assertEqual(doge.submitted, [("aa", "beef")])
        self.assertEqual([r["id"] for r in Journal.unanswered(self.path, 600)], ["GONE:bb"])


class Nodes(unittest.TestCase):
    def test_a_chain_asks_for_work_paying_its_address_and_reads_the_target_from_bits(self):
        node = helpers.FakeNode(lambda m, p: {"hash": "ab" * 32, "chainid": 98, "bits": helpers.EASY_BITS, "height": 31, "target": "ignored"})
        self.addCleanup(node.close)
        chain = AuxChain("DOGE", RpcClient(node.url, "u", "p"), "nAddress")

        w = chain.get_work()

        self.assertEqual((w.chain, w.chain_id, w.hash_display, w.target, w.height), ("DOGE", 98, "ab" * 32, EASY, 31))
        self.assertEqual(node.calls, [("createauxblock", ["nAddress"])])
        self.assertTrue(node.headers[0]["Authorization"].startswith("Basic "))

    def test_a_nodes_answer_is_checked_before_it_is_used(self):
        good = {"hash": "AB" * 32, "chainid": 98, "bits": helpers.EASY_BITS, "height": 31}
        bad = [
            "not an object",
            {**good, "hash": "ab" * 31},
            {**good, "hash": "zz" * 32},
            {**good, "chainid": 70000},
            {**good, "chainid": -1},
            {**good, "bits": "1d80ffff"},   # a negative target
            {**good, "bits": "ff7fffff"},   # more than 256 bits
            {k: v for k, v in good.items() if k != "bits"},
        ]
        answers = iter([good] + bad)
        node = helpers.FakeNode(lambda m, p: next(answers))
        self.addCleanup(node.close)
        chain = AuxChain("DOGE", RpcClient(node.url, "u", "p"), "nAddress")
        self.assertEqual(chain.get_work().hash_display, "ab" * 32)   # upper case from a node is lower case here
        for _ in bad:
            with self.assertRaises((ValueError, KeyError, TypeError)):
                chain.get_work()

    def test_a_target_is_never_more_than_256_bits(self):
        self.assertEqual(auxpow.target_from_bits("2100ffff"), 0)
        self.assertLessEqual(auxpow.target_from_bits("207fffff"), auxpow.MAX_TARGET)
        self.assertEqual(auxpow.target_from_bits("2000ffff"), 0xFFFF << 232)

    def test_a_nodes_words_reach_the_journal_as_one_printable_line(self):
        node = helpers.FakeNode(lambda m, p: RuntimeError("bad\nline\x1b[31m " + "x" * 500))
        self.addCleanup(node.close)
        outcome, detail = AuxChain("DOGE", RpcClient(node.url, "u", "p"), "a").submit("aa", "beef")
        self.assertEqual(outcome, "rejected")
        self.assertNotIn("\n", detail)
        self.assertNotIn("\x1b", detail)
        self.assertLessEqual(len(detail), 300)

    def test_handing_in_tells_accepted_refused_and_no_answer_apart(self):
        answers = iter([True, False, RuntimeError("bad-auxpow")])
        node = helpers.FakeNode(lambda m, p: next(answers))
        self.addCleanup(node.close)
        chain = AuxChain("DOGE", RpcClient(node.url, "u", "p"), "nAddress")
        self.assertEqual(chain.submit("aa", "beef"), ("accepted", ""))
        self.assertEqual(chain.submit("aa", "beef")[0], "rejected")
        outcome, detail = chain.submit("aa", "beef")
        self.assertEqual(outcome, "rejected")
        self.assertIn("bad-auxpow", detail)
        self.assertEqual(node.calls[0], ("submitauxblock", ["aa", "beef"]))

        gone = AuxChain("DOGE", RpcClient("http://127.0.0.1:9", "u", "p", timeout=2), "nAddress")
        self.assertEqual(gone.submit("aa", "beef")[0], "unknown")
        with self.assertRaises(RpcUnreachable):
            gone.get_work()

    def test_a_node_error_is_an_error_and_a_password_is_never_in_it(self):
        node = helpers.FakeNode(lambda m, p: RuntimeError("Method not found"))
        self.addCleanup(node.close)
        with self.assertRaises(RpcError) as raised:
            RpcClient(node.url, "user", "s3cret-pw").call("createauxblock", "x")
        self.assertNotIn("s3cret-pw", str(raised.exception))

    def test_the_poller_publishes_one_tree_for_the_chains_that_answer_and_none_when_none_does(self):
        class Chain:
            def __init__(self, w):
                self.w = w

            def get_work(self):
                if isinstance(self.w, Exception):
                    raise self.w
                return self.w

        doge, dingo = Chain(work("DOGE", 98, 1)), Chain(RpcUnreachable("down"))
        history = workset.WorkHistory()
        poller = Poller({"DOGE": doge, "DINGO": dingo}, history, 1)
        poller.poll_once()
        first = history.current()
        self.assertEqual([p.work.chain for p in first.placed], ["DOGE"])
        self.assertEqual(poller.status()["DINGO"], {"ok": False, "height": 0, "error": "down"})
        poller.poll_once()
        self.assertIs(history.current(), first)  # nothing changed: not published again

        dingo.w = work("DINGO", 50, 2)
        poller.poll_once()
        self.assertEqual({p.work.chain for p in history.current().placed}, {"DOGE", "DINGO"})

        doge.w = dingo.w = RpcUnreachable("down")
        poller.poll_once()
        self.assertIsNone(history.current())
        # Two chains that claim one chain id: the first by name keeps its place, the other says why it is out.
        doge.w, dingo.w = work("DOGE", 98, 1), work("DINGO", 98, 2)
        poller.poll_once()
        self.assertEqual([p.work.chain for p in history.current().placed], ["DINGO"])
        self.assertFalse(poller.status()["DOGE"]["ok"])
        self.assertIn("DINGO", poller.status()["DOGE"]["error"])


class Proxying(unittest.TestCase):
    def setUp(self):
        self.template = {"version": 536870912, "height": 12, "coinbaseaux": {}, "coinbasevalue": 2581250000}
        self.node = helpers.FakeNode(lambda m, p: dict(self.template) if m == "getblocktemplate" else RuntimeError("bad-block") if m == "submitblock" and p[0] == "00" else None if m == "submitblock" else {"blocks": 11})
        self.addCleanup(self.node.close)
        self.history = workset.WorkHistory()
        self.blocks = []
        self.seen = threading.Event()

        def on_block(block_hex):
            self.blocks.append(block_hex)
            self.seen.set()

        self.server = make_server("127.0.0.1", 0, self.node.url, self.history, on_block, lambda: {"DOGE": {"ok": True, "height": 5, "error": ""}})
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def post(self, payload, path="/", headers=None, raw=None):
        data = raw if raw is not None else json.dumps(payload).encode()
        request = urllib.request.Request(self.url + path, data=data, headers={"Authorization": "Basic dTpw", **(headers or {})})
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_every_call_goes_to_the_node_with_the_callers_own_credentials_and_comes_back_unchanged(self):
        code, reply = self.post({"id": 7, "method": "getblockchaininfo", "params": []}, path="/wallet/pool")
        self.assertEqual((code, reply), (200, {"result": {"blocks": 11}, "error": None, "id": 7}))
        self.assertEqual(self.node.calls, [("getblockchaininfo", [])])
        self.assertEqual(self.node.headers[0]["Authorization"], "Basic dTpw")

    def test_a_block_template_gains_the_commitment_only_while_there_is_merged_work(self):
        code, reply = self.post({"id": 1, "method": "getblocktemplate", "params": [{"rules": ["segwit"]}]})
        self.assertEqual(reply["result"], self.template)  # no merged chain has work: untouched

        s = workset.build([work("DOGE", 98, 1)])
        self.history.publish(s)
        code, reply = self.post({"id": 1, "method": "getblocktemplate", "params": [{"rules": ["segwit"]}]})
        self.assertEqual(reply["result"]["coinbaseaux"], {"flags": s.commitment.hex()})
        self.assertEqual({k: v for k, v in reply["result"].items() if k != "coinbaseaux"}, {k: v for k, v in self.template.items() if k != "coinbaseaux"})

    def test_in_a_batch_only_the_template_is_touched(self):
        s = workset.build([work("DOGE", 98, 1)])
        self.history.publish(s)
        code, reply = self.post([{"id": "a", "method": "getblockchaininfo", "params": []}, {"id": "b", "method": "getblocktemplate", "params": []}])
        by_id = {r["id"]: r["result"] for r in reply}
        self.assertEqual(by_id["a"], {"blocks": 11})
        self.assertEqual(by_id["b"]["coinbaseaux"]["flags"], s.commitment.hex())

    def test_flags_the_node_already_gave_are_kept_after_the_commitment(self):
        s = workset.build([work("DOGE", 98, 1)])
        template = {"coinbaseaux": {"flags": "0a0b"}}
        add_commitment(template, s)
        self.assertEqual(template["coinbaseaux"]["flags"], s.commitment.hex() + "0a0b")
        for not_a_template in (None, "text", 5, []):
            add_commitment(not_a_template, s)  # left alone, no error

    def test_a_submitted_block_gets_the_nodes_own_answer_and_is_then_passed_on_whatever_that_answer_was(self):
        code, reply = self.post({"id": 3, "method": "submitblock", "params": ["abcd"]})
        self.assertEqual((code, reply["result"], reply["error"]), (200, None, None))
        self.assertTrue(self.seen.wait(5))
        self.assertEqual(self.blocks, ["abcd"])

        self.seen.clear()
        code, reply = self.post({"id": 4, "method": "submitblock", "params": ["00"]})  # the node refuses this one
        self.assertEqual(code, 500)
        self.assertIn("bad-block", reply["error"]["message"])
        self.assertTrue(self.seen.wait(5))
        self.assertEqual(self.blocks, ["abcd", "00"])

    def test_a_caller_the_node_turns_away_gets_nothing_done_for_it(self):
        # The node refuses the credentials: the block is not tried against any merged chain.
        import http.server

        class Refusing(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(401)
                self.send_header("Content-Length", "0")
                self.end_headers()

        node = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Refusing)
        threading.Thread(target=node.serve_forever, daemon=True).start()
        self.addCleanup(node.server_close)
        self.addCleanup(node.shutdown)
        seen = []
        server = make_server("127.0.0.1", 0, f"http://127.0.0.1:{node.server_address[1]}", self.history, seen.append, dict)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        request = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}", data=b'{"id":1,"method":"submitblock","params":["abcd"]}')
        with self.assertRaises(urllib.error.HTTPError) as raised:
            urllib.request.urlopen(request, timeout=10)
        self.assertEqual(raised.exception.code, 401)
        time.sleep(0.3)
        self.assertEqual(seen, [])

    def test_a_request_line_that_is_not_a_path_is_refused(self):
        import socket

        # A request line naming another server is never turned into a call to it, or to the node.
        with socket.create_connection(self.server.server_address, timeout=10) as sock:
            sock.sendall(b"POST http://elsewhere.example/ HTTP/1.1\r\nHost: x\r\nContent-Length: 2\r\n\r\n{}")
            self.assertIn(b" 400 ", sock.recv(200))
        self.assertEqual(self.node.calls, [])

    def test_what_is_not_json_goes_through_and_what_is_too_large_does_not(self):
        code, reply = self.post(None, raw=json.dumps({"id": 1, "method": "ping"}).encode())
        self.assertEqual(code, 200)
        request = urllib.request.Request(self.url, data=b"x", headers={"Content-Length": str(17 * 1024 * 1024)}, method="POST")
        with self.assertRaises((urllib.error.HTTPError, ConnectionError, urllib.error.URLError)) as raised:
            urllib.request.urlopen(request, timeout=10)
        if isinstance(raised.exception, urllib.error.HTTPError):
            self.assertEqual(raised.exception.code, 413)

    def test_a_node_that_is_down_is_a_plain_error_to_the_pool(self):
        server = make_server("127.0.0.1", 0, "http://127.0.0.1:9", self.history, lambda b: None, dict)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        request = urllib.request.Request(f"http://127.0.0.1:{server.server_address[1]}", data=b'{"id":1,"method":"getblocktemplate"}')
        with self.assertRaises(urllib.error.HTTPError) as raised:
            urllib.request.urlopen(request, timeout=30)
        self.assertEqual(raised.exception.code, 502)

    def test_the_status_page_names_chains_and_the_tree_and_nothing_else(self):
        s = workset.build([work("DOGE", 98, 1)])
        self.history.publish(s)
        with urllib.request.urlopen(self.url + "/mm/status", timeout=10) as response:
            status = json.loads(response.read())
        self.assertEqual(status, {"chains": {"DOGE": {"ok": True, "height": 5, "error": ""}}, "committing": True, "root": s.root_display, "tree": {"size": 1, "nonce": 0}})
        with self.assertRaises(urllib.error.HTTPError) as raised:
            urllib.request.urlopen(self.url + "/anything-else", timeout=10)
        self.assertEqual(raised.exception.code, 404)


class Background(unittest.TestCase):
    def test_blocks_in_flight_are_bounded_and_are_waited_for_before_the_proxy_stops(self):
        from mmproxy.proxy import BlockWork

        release, done = threading.Event(), []

        def handle(block_hex):
            release.wait(5)
            done.append(block_hex)

        work_ = BlockWork(handle, limit=2)
        self.assertTrue(work_.start("a"))
        self.assertTrue(work_.start("b"))
        self.assertFalse(work_.start("c"))     # past the limit: dropped, and said so in the log
        release.set()
        work_.wait(5)
        self.assertEqual(sorted(done), ["a", "b"])
        self.assertTrue(work_.start("d"))      # room again once the others have finished
        work_.wait(5)
        self.assertEqual(sorted(done), ["a", "b", "d"])


class Settings(TempDir):
    def write(self, content):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(content if isinstance(content, str) else json.dumps(content))
        return {"MM_CHAINS_FILE": self.path, "DOGE_PW": "from-env"}

    def test_a_complete_file_loads_and_a_password_can_come_from_the_environment(self):
        env = self.write({"chains": [
            {"name": "DOGE", "rpcUrl": "http://doge:22555", "rpcUser": "u", "rpcPasswordEnv": "DOGE_PW", "payoutAddress": "D123"},
            {"name": "PEP", "rpcUrl": "http://pep:33873", "rpcUser": "u", "rpcPassword": "in-file", "payoutAddress": "P123"}]})
        cfg = config.load(env)
        self.assertEqual([(c.name, c.rpc_password) for c in cfg.chains], [("DOGE", "from-env"), ("PEP", "in-file")])
        self.assertEqual((cfg.listen_port, cfg.node_url, cfg.poll_seconds), (55413, "http://node:55413", 2.0))

    def test_each_thing_wrong_is_named(self):
        good = {"name": "DOGE", "rpcUrl": "http://doge:22555", "rpcUser": "u", "rpcPassword": "p", "payoutAddress": "D123"}
        cases = [
            ("not json", "not valid JSON"),
            ({"chains": []}, "at least one"),
            ({"chains": [{**good, "name": ""}]}, '"name"'),
            ({"chains": [good, good]}, "two chains"),
            ({"chains": [{**good, "rpcUrl": "doge:22555"}]}, "not an http address"),
            ({"chains": [{**good, "rpcUrl": "http://u:p@doge:22555"}]}, "own settings"),
            ({"chains": [{k: v for k, v in good.items() if k != "rpcPassword"}]}, "no RPC password"),
            ({"chains": [{**good, "rpcPasswordEnv": "NOT_SET"}]}, "no RPC password"),
            ({"chains": [{**good, "payoutAddress": " "}]}, '"payoutAddress"'),
        ]
        for content, expected in cases:
            with self.assertRaises(config.ConfigError) as raised:
                config.load(self.write(content))
            self.assertIn(expected, str(raised.exception))
        with self.assertRaises(config.ConfigError):
            config.load({"MM_CHAINS_FILE": os.path.join(self._tmp.name, "missing.json")})
        for key, value in (("MM_LISTEN_PORT", "0"), ("MM_POLL_SECONDS", "fast"), ("MM_NODE_URL", "node:55413")):
            with self.assertRaises(config.ConfigError):
                config.load({**self.write({"chains": [good]}), key: value})


if __name__ == "__main__":
    unittest.main()
