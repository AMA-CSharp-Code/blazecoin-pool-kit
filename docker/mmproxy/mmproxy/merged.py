"""What happens when the pool finds a Blazecoin block: which merged chains it also wins, and handing in.

It is given a solved parent block (whatever the Blazecoin node goes on to say about it: the work
in it is done either way). It finds the work set the block committed to, checks the block's
proof of work against each merged chain's target, and hands a proof to each chain it meets.
"""
import logging
import threading
from collections import OrderedDict

from . import auxpow

log = logging.getLogger("mmproxy.merged")


class MergedMiner:
    def __init__(self, history, chains: dict, journal, remember: int = 2048):
        self._history = history
        self._chains = chains
        self._journal = journal
        # One proof at a time per chain, and one proof per merged block. A pool can find two parent blocks
        # against the same piece of merged work within a moment, and a node answers "yes" to a second proof
        # of a block it already holds: handed in, that would be written down as a block won that was not.
        self._one_at_a_time = {name: threading.Lock() for name in chains}
        self._won = OrderedDict()
        self._remember = remember

    def _already_won(self, chain: str, hash_display: str) -> bool:
        return (chain, hash_display) in self._won

    def _note_won(self, chain: str, hash_display: str) -> None:
        self._won[(chain, hash_display)] = True
        while len(self._won) > self._remember:
            self._won.popitem(last=False)

    def on_parent_block(self, raw_block: bytes) -> list:
        """Returns one (chain, outcome, detail) per merged chain this block wins. Never raises for a bad block."""
        try:
            parent = auxpow.ParentBlock(raw_block)
        except (ValueError, KeyError, IndexError) as e:
            log.info("a submitted block could not be read (%s): no merged chain is tried", e)
            return []
        found = auxpow.find_commitment(parent.coinbase_script)
        if found is None:
            return []
        root_display, size, nonce = found
        work_set = self._history.find(root_display)
        if work_set is None or (work_set.size, work_set.nonce) != (size, nonce):
            log.info("block %s commits to merged work this proxy did not hand out", auxpow.internal_to_display(parent.hash))
            return []

        pow_value = auxpow.hash_to_int(parent.pow_hash)
        parent_display = auxpow.internal_to_display(parent.hash)
        results = []
        for placed in work_set.placed:
            work = placed.work
            if pow_value > work.target:
                continue
            chain = self._chains.get(work.chain)
            if chain is None:
                continue
            proof = auxpow.serialize_auxpow(parent, placed.branch, placed.slot).hex()
            # One id per proof, so each answer is tied to its own proof.
            entry_id = f"{work.chain}:{work.hash_display}:{parent_display}"
            with self._one_at_a_time[work.chain]:
                if self._already_won(work.chain, work.hash_display):
                    log.info("%s block %d (%s) was already won by an earlier block: not handed in again", work.chain, work.height, work.hash_display)
                    results.append((work.chain, "already-won", ""))
                    continue
                # Written down first: from here the proof survives this process.
                self._journal.found(entry_id, work.chain, work.hash_display, proof, parent_display, work.height)
                outcome, detail = chain.submit(work.hash_display, proof)
                for _ in range(2):
                    # No answer is not a no: the proof is good for seconds only, so it is offered again at once.
                    # (A node that did take it the first time says so, and that is recorded as its answer.)
                    if outcome != "unknown":
                        break
                    outcome, detail = chain.submit(work.hash_display, proof)
                self._journal.outcome(entry_id, outcome, detail)
                if outcome == "accepted":
                    self._note_won(work.chain, work.hash_display)
            log.info("%s block %d (%s): %s %s", work.chain, work.height, work.hash_display, outcome, detail)
            results.append((work.chain, outcome, detail))
        return results

    def resubmit(self, records) -> list:
        """Hands in proofs a previous run wrote down and never got an answer for."""
        results = []
        for record in records:
            chain = self._chains.get(record.get("chain"))
            if chain is None:
                continue
            outcome, detail = chain.submit(record["hash"], record["proof"])
            self._journal.outcome(record["id"], outcome, "after a restart: " + detail)
            log.info("%s %s handed in again after a restart: %s %s", record["chain"], record["hash"], outcome, detail)
            results.append((record["chain"], outcome, detail))
        return results
