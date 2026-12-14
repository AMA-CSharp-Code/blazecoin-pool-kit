import struct
import unittest

from mmproxy import auxpow
from tests import helpers


class Slots(unittest.TestCase):
    def test_slots_match_figures_read_from_real_chains(self):
        # Dogecoin (chain id 98) and Dingocoin (50), from the pool's own research into live blocks:
        # both in slot 8 of a 16 slot tree, and apart in a 16,384 slot one.
        self.assertEqual(auxpow.expected_slot(0, 98, 16), 8)
        self.assertEqual(auxpow.expected_slot(0, 50, 16), 8)
        self.assertEqual(auxpow.expected_slot(0, 98, 16384), 7224)
        self.assertEqual(auxpow.expected_slot(0, 50, 16384), 10184)

    def test_a_tree_gives_every_chain_a_slot_of_its_own(self):
        ids = [98, 50, 108, 2840, 49020, 1, 16, 77]
        size, nonce = auxpow.choose_tree(ids)
        slots = [auxpow.expected_slot(nonce, c, size) for c in ids]
        self.assertEqual(len(set(slots)), len(ids))
        self.assertEqual(size & (size - 1), 0)
        self.assertGreaterEqual(size, len(ids))

    def test_one_chain_needs_one_slot(self):
        self.assertEqual(auxpow.choose_tree([98]), (1, 0))

    def test_two_chains_with_one_id_cannot_share_a_tree(self):
        with self.assertRaises(ValueError):
            auxpow.choose_tree([98, 98])


class Trees(unittest.TestCase):
    def test_every_leafs_branch_leads_to_the_root(self):
        leaves = [bytes([i]) * 32 for i in range(8)]
        levels = auxpow.merkle_levels(leaves)
        root = levels[-1][0]
        for index, leaf in enumerate(leaves):
            self.assertEqual(auxpow.root_from_branch(leaf, auxpow.merkle_branch(levels, index), index), root)

    def test_a_tree_of_one_is_its_leaf_with_an_empty_branch(self):
        levels = auxpow.merkle_levels([b"\x07" * 32])
        self.assertEqual(levels[-1][0], b"\x07" * 32)
        self.assertEqual(auxpow.merkle_branch(levels, 0), [])

    def test_a_tree_must_have_a_power_of_two_leaves(self):
        for bad in ([], [bytes(32)] * 3):
            with self.assertRaises(ValueError):
                auxpow.merkle_levels(bad)


class Commitment(unittest.TestCase):
    def test_the_commitment_is_magic_root_as_printed_size_and_nonce(self):
        root = bytes(range(32))
        c = auxpow.commitment(root, 8, 3)
        self.assertEqual(len(c), 44)
        self.assertEqual(c[:4].hex(), "fabe6d6d")
        self.assertEqual(c[4:36], root[::-1])  # the order the node prints, which is what the merged chain looks for
        self.assertEqual(struct.unpack("<II", c[36:]), (8, 3))

    def test_it_is_found_again_in_a_coinbase_script(self):
        root = bytes(range(32))
        script = b"\x02\x10\x27" + b"\x2c" + auxpow.commitment(root, 4, 1) + b"\x04abcd"
        self.assertEqual(auxpow.find_commitment(script), (auxpow.internal_to_display(root), 4, 1))

    def test_no_commitment_two_commitments_or_a_cut_one_is_none(self):
        c = auxpow.commitment(bytes(32), 1, 0)
        self.assertIsNone(auxpow.find_commitment(b"\x03abc"))
        self.assertIsNone(auxpow.find_commitment(c + c))
        self.assertIsNone(auxpow.find_commitment(c[:30]))


class Targets(unittest.TestCase):
    def test_bits_become_targets(self):
        self.assertEqual(auxpow.target_from_bits("1d00ffff"), 0xFFFF << 208)
        self.assertEqual(auxpow.target_from_bits("207fffff"), 0x7FFFFF << 232)
        self.assertEqual(auxpow.target_from_bits("03123456"), 0x123456)
        self.assertEqual(auxpow.target_from_bits("01120000"), 0x12)
        self.assertEqual(auxpow.target_from_bits("1d80ffff"), 0)  # the sign bit: nothing meets it

    def test_scrypt_is_the_litecoin_family_one(self):
        # scrypt(N=1024, r=1, p=1) of 80 zero bytes, salted with itself: the known vector of this function.
        self.assertEqual(auxpow.scrypt_pow(bytes(80)).hex(), "161d0876f3b93b1048cda1bdeaa7332ee210f7131b42013cb43913a6553a4b69")
        with self.assertRaises(ValueError):
            auxpow.scrypt_pow(bytes(79))


class Blocks(unittest.TestCase):
    def test_a_parent_block_gives_its_coinbase_and_the_branch_to_its_merkle_root(self):
        for extra in (0, 1, 2, 3, 6):
            raw = helpers.block([helpers.coinbase(b"\x01\x05")] + [helpers.plain_tx(i + 1) for i in range(extra)])
            parent = auxpow.ParentBlock(raw)
            self.assertEqual(parent.coinbase, helpers.coinbase(b"\x01\x05"))
            self.assertEqual(parent.coinbase_script, b"\x01\x05")
            self.assertEqual(auxpow.root_from_branch(auxpow.sha256d(parent.coinbase), parent.coinbase_branch, 0), raw[36:68])
            self.assertEqual(parent.hash, auxpow.sha256d(raw[:80]))

    def test_a_block_that_is_cut_short_or_does_not_match_its_header_is_refused(self):
        raw = helpers.block([helpers.coinbase(b"\x01\x05"), helpers.plain_tx(1)])
        for bad in (raw[:79], raw[:120], raw[:-1], raw[:80] + b"\x00"):
            with self.assertRaises(ValueError):
                auxpow.ParentBlock(bad)
        tampered = bytearray(raw)
        tampered[-6] ^= 1  # inside the last transaction: the merkle root no longer fits
        with self.assertRaises(ValueError):
            auxpow.ParentBlock(bytes(tampered))

    def test_witness_data_is_left_out_of_the_coinbase(self):
        script = b"\x01\x05"
        legacy = helpers.coinbase(script)
        with_witness = legacy[:4] + b"\x00\x01" + legacy[4:-4] + b"\x01\x20" + bytes(32) + legacy[-4:]
        raw = helpers.block([legacy])  # the header commits to the transaction without its witness
        raw = raw[:81] + with_witness
        self.assertEqual(auxpow.ParentBlock(raw).coinbase, legacy)

    def test_the_proof_is_laid_out_as_a_merged_chain_reads_it(self):
        raw = helpers.block([helpers.coinbase(b"\x01\x05"), helpers.plain_tx(1), helpers.plain_tx(2)])
        parent = auxpow.ParentBlock(raw)
        chain_branch = [b"\x11" * 32, b"\x22" * 32]
        proof = auxpow.serialize_auxpow(parent, chain_branch, 2)

        r = auxpow.Reader(proof)
        self.assertEqual(r.take(len(parent.coinbase)), parent.coinbase)
        self.assertEqual(r.take(32), parent.hash)
        self.assertEqual(r.varint(), len(parent.coinbase_branch))
        self.assertEqual([r.take(32) for _ in parent.coinbase_branch], parent.coinbase_branch)
        self.assertEqual(struct.unpack("<i", r.take(4))[0], 0)
        self.assertEqual(r.varint(), 2)
        self.assertEqual([r.take(32), r.take(32)], chain_branch)
        self.assertEqual(struct.unpack("<i", r.take(4))[0], 2)
        self.assertEqual(r.take(80), raw[:80])
        self.assertEqual(r.at, len(proof))


if __name__ == "__main__":
    unittest.main()
