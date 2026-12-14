"""Merged mining as pure functions: no network, no disk, no clock.

Byte order, once: a hash a node prints is the reverse of the 32 bytes it hashes and stores.
Here "internal" means the stored bytes and "display" the printed hex. Merkle trees are built
over internal bytes. The commitment in the coinbase carries the chain merkle root in DISPLAY
order (the merged chain reverses its own root before it searches the coinbase for it).
"""
import hashlib
import struct

MAGIC = bytes.fromhex("fabe6d6d")
ZERO = bytes(32)
MAX_TARGET = (1 << 256) - 1
MAX_TREE_SIZE = 1 << 11  # far more slots than any pool has chains; a bound on the search below


def sha256d(data: bytes) -> bytes:
    return hashlib.sha256(hashlib.sha256(data).digest()).digest()


def scrypt_pow(header80: bytes) -> bytes:
    """The scrypt proof-of-work hash of an 80 byte header (N=1024, r=1, p=1), internal order."""
    if len(header80) != 80:
        raise ValueError("a block header is 80 bytes")
    return hashlib.scrypt(header80, salt=header80, n=1024, r=1, p=1, dklen=32)


def hash_to_int(internal: bytes) -> int:
    return int.from_bytes(internal, "little")


def target_from_bits(bits_hex: str) -> int:
    """The target a compact 'bits' value stands for. Negative or malformed values give 0 (nothing meets it)."""
    bits = int(bits_hex, 16)
    exponent, mantissa = bits >> 24, bits & 0x007FFFFF
    if bits & 0x00800000:
        return 0
    if exponent <= 3:
        return mantissa >> (8 * (3 - exponent))
    if exponent > 32:
        return 0  # more than 256 bits: not a target any chain can mean
    return min(mantissa << (8 * (exponent - 3)), MAX_TARGET)


def display_to_internal(hex_hash: str) -> bytes:
    raw = bytes.fromhex(hex_hash)
    if len(raw) != 32:
        raise ValueError("a hash is 32 bytes")
    return raw[::-1]


def internal_to_display(internal: bytes) -> str:
    return internal[::-1].hex()


# ---------------------------------------------------------------- the chain merkle tree


def expected_slot(nonce: int, chain_id: int, size: int) -> int:
    """Where a chain's hash must sit in a tree of `size` leaves: the rule every merged chain checks."""
    rand = nonce & 0xFFFFFFFF
    rand = (rand * 1103515245 + 12345) & 0xFFFFFFFF
    rand = (rand + chain_id) & 0xFFFFFFFF
    rand = (rand * 1103515245 + 12345) & 0xFFFFFFFF
    return rand % size


def choose_tree(chain_ids) -> tuple:
    """The smallest (size, nonce) that gives every chain a slot of its own. Size is a power of two."""
    ids = list(chain_ids)
    if len(set(ids)) != len(ids):
        raise ValueError("two merged chains have the same chain id: they cannot share one tree")
    size = 1
    while size < len(ids):
        size *= 2
    while size <= MAX_TREE_SIZE:
        for nonce in range(256):
            if len({expected_slot(nonce, c, size) for c in ids}) == len(ids):
                return size, nonce
        size *= 2
    raise ValueError("no merkle tree places these chain ids in slots of their own")


def merkle_levels(leaves) -> list:
    """Every level of the tree, leaves first. The number of leaves is a power of two."""
    level = list(leaves)
    if not level or len(level) & (len(level) - 1):
        raise ValueError("the number of leaves must be a power of two")
    levels = [level]
    while len(level) > 1:
        level = [sha256d(level[i] + level[i + 1]) for i in range(0, len(level), 2)]
        levels.append(level)
    return levels


def merkle_branch(levels, index: int) -> list:
    """The hashes that take the leaf at `index` up to the root."""
    branch = []
    for level in levels[:-1]:
        branch.append(level[index ^ 1])
        index >>= 1
    return branch


def root_from_branch(leaf: bytes, branch, index: int) -> bytes:
    node = leaf
    for sibling in branch:
        node = sha256d(sibling + node) if index & 1 else sha256d(node + sibling)
        index >>= 1
    return node


def commitment(root_internal: bytes, size: int, nonce: int) -> bytes:
    """The 44 bytes that go into the parent block's coinbase script."""
    return MAGIC + root_internal[::-1] + struct.pack("<II", size, nonce)


def find_commitment(coinbase_script: bytes):
    """(root in display hex, size, nonce) from a coinbase script, or None when it carries no commitment."""
    at = coinbase_script.find(MAGIC)
    if at < 0 or coinbase_script.find(MAGIC, at + 1) >= 0:
        return None  # none, or more than one: a merged chain refuses both
    body = coinbase_script[at + 4 : at + 44]
    if len(body) != 40:
        return None
    size, nonce = struct.unpack("<II", body[32:])
    return body[:32].hex(), size, nonce


# ---------------------------------------------------------------- reading a parent block


class Reader:
    def __init__(self, data: bytes):
        self.data, self.at = data, 0

    def take(self, n: int) -> bytes:
        if n < 0 or self.at + n > len(self.data):
            raise ValueError("the block ends before it should")
        out = self.data[self.at : self.at + n]
        self.at += n
        return out

    def varint(self) -> int:
        first = self.take(1)[0]
        if first < 0xFD:
            return first
        width = {0xFD: 2, 0xFE: 4, 0xFF: 8}[first]
        return int.from_bytes(self.take(width), "little")


def varint(n: int) -> bytes:
    if n < 0xFD:
        return bytes([n])
    if n <= 0xFFFF:
        return b"\xfd" + n.to_bytes(2, "little")
    if n <= 0xFFFFFFFF:
        return b"\xfe" + n.to_bytes(4, "little")
    return b"\xff" + n.to_bytes(8, "little")


def read_tx(reader: Reader) -> tuple:
    """One transaction off a block: (bytes without witness data, script of its first input)."""
    start = reader.at
    version = reader.take(4)
    marker = reader.data[reader.at : reader.at + 2]
    segwit = len(marker) == 2 and marker[0] == 0 and marker[1] != 0
    if segwit:
        reader.take(2)
    body_start = reader.at
    first_script = b""
    inputs = reader.varint()
    for i in range(inputs):
        reader.take(36)
        script = reader.take(reader.varint())
        if i == 0:
            first_script = script
        reader.take(4)
    for _ in range(reader.varint()):
        reader.take(8)
        reader.take(reader.varint())
    body_end = reader.at
    if segwit:
        for _ in range(inputs):
            for _ in range(reader.varint()):
                reader.take(reader.varint())
    locktime = reader.take(4)
    if not segwit:
        return reader.data[start : reader.at], first_script
    return version + reader.data[body_start:body_end] + locktime, first_script


class ParentBlock:
    """What a merged chain needs from a solved parent block. Raises ValueError on anything malformed."""

    def __init__(self, raw: bytes):
        reader = Reader(raw)
        self.header = reader.take(80)
        count = reader.varint()
        if count < 1 or count > 1_000_000:
            raise ValueError("a block has at least a coinbase")
        txs = [read_tx(reader) for _ in range(count)]
        self.coinbase, self.coinbase_script = txs[0]
        txids = [sha256d(tx) for tx, _ in txs]
        if self._root(txids) != self.header[36:68]:
            raise ValueError("the transactions do not hash to the header's merkle root")
        self.coinbase_branch = self._branch_of_first(txids)
        self.hash = sha256d(self.header)
        self.pow_hash = scrypt_pow(self.header)

    @staticmethod
    def _root(txids) -> bytes:
        level = list(txids)
        while len(level) > 1:
            if len(level) & 1:
                level.append(level[-1])
            level = [sha256d(level[i] + level[i + 1]) for i in range(0, len(level), 2)]
        return level[0]

    @staticmethod
    def _branch_of_first(txids) -> list:
        branch, level = [], list(txids)
        while len(level) > 1:
            if len(level) & 1:
                level.append(level[-1])
            branch.append(level[1])
            level = [sha256d(level[i] + level[i + 1]) for i in range(0, len(level), 2)]
        return branch


def serialize_auxpow(parent: ParentBlock, chain_branch, chain_index: int) -> bytes:
    """The proof a merged chain's node takes with submitauxblock."""
    out = bytearray()
    out += parent.coinbase
    out += parent.hash
    out += varint(len(parent.coinbase_branch)) + b"".join(parent.coinbase_branch)
    out += struct.pack("<i", 0)  # the coinbase is the first transaction
    out += varint(len(chain_branch)) + b"".join(chain_branch)
    out += struct.pack("<i", chain_index)
    out += parent.header
    return bytes(out)
