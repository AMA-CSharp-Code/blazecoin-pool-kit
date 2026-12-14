"""The work of every merged chain at one moment, as one tree, and the sets recently handed out."""
import threading
from collections import OrderedDict
from dataclasses import dataclass

from . import auxpow


@dataclass(frozen=True)
class Placed:
    work: object  # AuxWork
    slot: int
    branch: tuple


@dataclass(frozen=True)
class WorkSet:
    """One tree: what goes into the coinbase, and where each chain's hash sits in it."""

    root_display: str
    size: int
    nonce: int
    placed: tuple

    @property
    def commitment(self) -> bytes:
        return auxpow.commitment(bytes.fromhex(self.root_display)[::-1], self.size, self.nonce)


def build(works) -> WorkSet:
    """One tree over the given chains' work. Raises ValueError when there is none or they cannot share a tree."""
    works = sorted(works, key=lambda w: w.chain)
    if not works:
        raise ValueError("no merged chain has work")
    size, nonce = auxpow.choose_tree([w.chain_id for w in works])
    leaves = [auxpow.ZERO] * size
    slots = {}
    for work in works:
        slot = auxpow.expected_slot(nonce, work.chain_id, size)
        leaves[slot] = auxpow.display_to_internal(work.hash_display)
        slots[work.chain] = slot
    levels = auxpow.merkle_levels(leaves)
    placed = tuple(Placed(w, slots[w.chain], tuple(auxpow.merkle_branch(levels, slots[w.chain]))) for w in works)
    return WorkSet(auxpow.internal_to_display(levels[-1][0]), size, nonce, placed)


class WorkHistory:
    """The sets handed to the pool lately, by root. A block found now may carry a set from a few seconds ago."""

    def __init__(self, keep: int = 512):
        self._keep = keep
        self._sets = OrderedDict()
        self._current = None
        self._lock = threading.Lock()

    def publish(self, work_set) -> None:
        with self._lock:
            self._current = work_set
            if work_set is not None:
                self._sets[work_set.root_display] = work_set
                self._sets.move_to_end(work_set.root_display)
                while len(self._sets) > self._keep:
                    self._sets.popitem(last=False)

    def current(self):
        with self._lock:
            return self._current

    def find(self, root_display: str):
        with self._lock:
            return self._sets.get(root_display)
