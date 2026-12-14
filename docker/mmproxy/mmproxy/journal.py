"""The journal: the only part of the proxy that writes to disk.

A proof is worth a block reward for a few seconds. It is written down BEFORE it is handed to the
merged chain's node, and the node's answer is written after, so a proxy that dies in between
finds the proof on its next start and hands it in again (a node that already has the block says
so; nothing is counted twice). Lines are only ever added, each one flushed to the disk. A line
cut short by a crash is skipped on reading, never guessed at. The file is kept to a size: when
it passes the limit at start-up it is put aside as "<name>.1" (one older file is kept) and a new
one begun, after the unanswered proofs have been read from it.
"""
import json
import os
import threading
import time


MAX_BYTES = 64 * 1024 * 1024


def _flush_folder(folder: str) -> None:
    """Makes a new or renamed file's entry in its folder durable, where the system lets a folder be flushed."""
    try:
        handle = os.open(folder, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(handle)
    except OSError:
        pass
    finally:
        os.close(handle)


class Journal:
    def __init__(self, path: str, max_bytes: int = MAX_BYTES):
        self._path = path
        self._lock = threading.Lock()
        folder = os.path.dirname(os.path.abspath(path))
        os.makedirs(folder, mode=0o700, exist_ok=True)
        try:
            if os.path.getsize(path) > max_bytes:
                os.replace(path, path + ".1")
        except OSError:
            pass  # no journal yet
        self._file = open(path, "a", encoding="utf-8")  # noqa: SIM115 - held open for the life of the proxy
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        _flush_folder(folder)

    def _append(self, record: dict) -> None:
        line = json.dumps(record, separators=(",", ":"), sort_keys=True)
        with self._lock:
            self._file.write(line + "\n")
            self._file.flush()
            os.fsync(self._file.fileno())

    def found(self, entry_id: str, chain: str, hash_display: str, proof_hex: str, parent_hash: str, height: int) -> None:
        self._append({"t": int(time.time()), "id": entry_id, "state": "found", "chain": chain, "hash": hash_display,
                      "proof": proof_hex, "parent": parent_hash, "height": height})

    def outcome(self, entry_id: str, outcome: str, detail: str) -> None:
        self._append({"t": int(time.time()), "id": entry_id, "state": outcome, "detail": " ".join(detail.split())[:300]})

    def close(self) -> None:
        with self._lock:
            self._file.close()

    @staticmethod
    def read(path: str) -> list:
        """Every whole record, oldest first."""
        records = []
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    if not line.endswith("\n"):
                        break  # the last line was cut short: it was never finished
                    try:
                        record = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(record, dict) and "id" in record and "state" in record:
                        records.append(record)
        except FileNotFoundError:
            pass
        return records

    @staticmethod
    def unanswered(path: str, max_age_seconds: int, now=None) -> list:
        """Proofs written down with no settled answer after them: 'found' only, or 'unknown' last."""
        now = int(time.time()) if now is None else now
        found, last = {}, {}
        for record in Journal.read(path):
            if record["state"] == "found":
                found[record["id"]] = record
            last[record["id"]] = record["state"]
        return [r for i, r in found.items() if last[i] in ("found", "unknown") and now - int(r.get("t", 0)) <= max_age_seconds]
