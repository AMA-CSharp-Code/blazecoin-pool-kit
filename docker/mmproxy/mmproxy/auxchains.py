"""One merged chain's node: ask it for work, hand it a proof. It decides nothing."""
from dataclasses import dataclass

from . import auxpow
from .rpc import RpcError, RpcUnreachable


def one_line(text: str) -> str:
    """A node's words, made safe for a log and a journal: one line, printable, not long."""
    return "".join(c if c.isprintable() else " " for c in text)[:300]


@dataclass(frozen=True)
class AuxWork:
    chain: str
    chain_id: int
    hash_display: str  # the merged chain's block hash, as its node printed it
    target: int
    height: int


class AuxChain:
    def __init__(self, name: str, rpc, payout_address: str):
        self.name = name
        self._rpc = rpc
        self._address = payout_address

    def get_work(self) -> AuxWork:
        """A new block of this chain to be proven, paying the configured address. Raises when the node cannot give one."""
        answer = self._rpc.call("createauxblock", self._address)
        # A node's answer is checked here, so that one chain's bad answer costs that chain alone.
        if not isinstance(answer, dict):
            raise ValueError("createauxblock did not return an object")
        hash_display = str(answer["hash"]).lower()
        if len(hash_display) != 64 or any(c not in "0123456789abcdef" for c in hash_display):
            raise ValueError("createauxblock returned a hash that is not 64 hex characters")
        chain_id = int(answer["chainid"])
        if not 0 <= chain_id <= 0xFFFF:
            raise ValueError(f"createauxblock returned chain id {chain_id}: a chain id is 16 bits")
        target = auxpow.target_from_bits(str(answer["bits"]))
        if target <= 0:
            raise ValueError("createauxblock returned bits that give no target")
        return AuxWork(chain=self.name, chain_id=chain_id, hash_display=hash_display, target=target, height=int(answer.get("height", 0)))

    def submit(self, hash_display: str, proof_hex: str) -> tuple:
        """Hands a proof in. Returns (outcome, detail): accepted, rejected (the node said no) or unknown (no answer)."""
        try:
            accepted = self._rpc.call("submitauxblock", hash_display, proof_hex)
        except RpcError as e:
            return "rejected", one_line(str(e))
        except RpcUnreachable as e:
            return "unknown", one_line(str(e))
        return ("accepted", "") if accepted else ("rejected", "the node returned false: stale work or an invalid proof")
