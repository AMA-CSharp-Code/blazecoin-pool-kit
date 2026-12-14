"""Keeps the merged chains' work current: asks each chain, builds one tree, publishes it. Nothing else."""
import logging
import threading

from . import workset
from .rpc import RpcError, RpcUnreachable

log = logging.getLogger("mmproxy.poller")


class Poller:
    def __init__(self, chains: dict, history, interval: float):
        self._chains = chains
        self._history = history
        self._interval = interval
        self._stop = threading.Event()
        self._state = {name: {"ok": False, "height": 0, "error": "not asked yet"} for name in chains}
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._run, name="mm-poller", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=5)

    def status(self) -> dict:
        with self._lock:
            return {name: dict(state) for name, state in self._state.items()}

    def poll_once(self) -> None:
        works = []
        for name, chain in sorted(self._chains.items()):
            try:
                work = chain.get_work()
            except (RpcError, RpcUnreachable, KeyError, ValueError, TypeError) as e:
                self._note(name, False, 0, str(e)[:200])
                continue
            # Two chains that claim one chain id cannot share a tree. The first by name keeps its place; the
            # other is left out and says why, and every other chain carries on.
            holder = next((w.chain for w in works if w.chain_id == work.chain_id), None)
            if holder is not None:
                self._note(name, False, 0, f"chain id {work.chain_id} is also {holder}'s: they cannot be merged together")
                continue
            works.append(work)
            self._note(name, True, work.height, "")
        try:
            new_set = workset.build(works) if works else None
        except ValueError as e:
            log.error("no merged work is offered: %s", e)
            new_set = None
        current = self._history.current()
        if (new_set.root_display if new_set else None) != (current.root_display if current else None):
            self._history.publish(new_set)

    def _note(self, name, ok, height, error) -> None:
        with self._lock:
            before = self._state[name]
            if before["ok"] != ok or (not ok and before["error"] != error):
                (log.info if ok else log.warning)("%s: %s", name, "giving work" if ok else "no work: " + error)
            self._state[name] = {"ok": ok, "height": height, "error": error}

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.poll_once()
            except Exception:  # noqa: BLE001 - the poller must outlive any one bad answer
                log.exception("a poll failed")
            self._stop.wait(self._interval)
