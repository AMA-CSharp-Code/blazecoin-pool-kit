"""Puts the parts together and runs them. The only place that knows which part stands behind which."""
import logging
import signal
import sys
import threading

from . import config as config_module
from .auxchains import AuxChain
from .journal import Journal
from .merged import MergedMiner
from .poller import Poller
from .proxy import BlockWork, make_server
from .rpc import RpcClient
from .workset import WorkHistory


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", stream=sys.stdout)
    log = logging.getLogger("mmproxy")
    try:
        cfg = config_module.load()
    except config_module.ConfigError as e:
        log.error("%s", e)
        return 2

    chains = {c.name: AuxChain(c.name, RpcClient(c.rpc_url, c.rpc_user, c.rpc_password), c.payout_address) for c in cfg.chains}
    history = WorkHistory()
    unanswered = Journal.unanswered(cfg.journal_path, cfg.resubmit_max_age)
    journal = Journal(cfg.journal_path)
    miner = MergedMiner(history, chains, journal)
    poller = Poller(chains, history, cfg.poll_seconds)

    def on_block(block_hex: str) -> None:
        try:
            miner.on_parent_block(bytes.fromhex(block_hex))
        except Exception:  # noqa: BLE001 - a merged chain's trouble must never reach the pool
            log.exception("a submitted block could not be handled")

    if unanswered:
        log.info("%d proof(s) from before the restart have no answer on record: handing them in again", len(unanswered))
        miner.resubmit(unanswered)

    blocks = BlockWork(on_block)
    server = make_server(cfg.listen_host, cfg.listen_port, cfg.node_url, history, blocks.start, poller.status)
    # Docker stops a container with SIGTERM: stop taking calls, then close the journal below.
    signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=server.shutdown, daemon=True).start())
    poller.poll_once()
    poller.start()
    log.info("merged mining for %s; passing every call to %s", ", ".join(chains), cfg.node_url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        poller.stop()
        server.server_close()
        blocks.wait(15)  # a proof being handed in is finished before the journal is closed
        journal.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
