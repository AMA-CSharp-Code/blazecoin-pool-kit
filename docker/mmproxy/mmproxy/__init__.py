"""The Blazecoin pool kit's merged-mining proxy. One job per module:

  auxpow.py     pure functions: hashes, the chain merkle tree, the coinbase commitment, the proof
  rpc.py        one JSON-RPC call to one node
  auxchains.py  one merged chain's node: ask for work, hand a proof in
  workset.py    the work of every merged chain at one moment, and the sets recently handed out
  journal.py    the only part that writes to disk: every proof, before and after it is handed in
  merged.py     what happens when a Blazecoin block is found: which chains it wins, and handing in
  proxy.py      the HTTP front: passes every call to the Blazecoin node, and calls the two hooks
  config.py     reads the settings and says plainly what is wrong with them
"""
