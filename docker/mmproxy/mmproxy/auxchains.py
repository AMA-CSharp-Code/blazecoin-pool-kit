"""One merged chain's node: ask it for work, hand it a proof. It decides nothing."""
from dataclasses import dataclass

from . import auxpow
from .rpc import RpcError, RpcUnreachable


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
        return AuxWork(
            chain=self.name,
            chain_id=int(answer["chainid"]),
            hash_display=str(answer["hash"]),
            target=auxpow.target_from_bits(str(answer["bits"])),
            height=int(answer.get("height", 0)),
        )

    def submit(self, hash_display: str, proof_hex: str) -> tuple:
        """Hands a proof in. Returns (outcome, detail): accepted, rejected (the node said no) or unknown (no answer)."""
        try:
            accepted = self._rpc.call("submitauxblock", hash_display, proof_hex)
        except RpcError as e:
            return "rejected", str(e)
        except RpcUnreachable as e:
            return "unknown", str(e)
        return ("accepted", "") if accepted else ("rejected", "the node returned false: stale work or an invalid proof")
