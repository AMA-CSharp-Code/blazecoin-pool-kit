"""Reads the proxy's settings and says plainly what is wrong with them. It builds nothing."""
import json
import os
from dataclasses import dataclass
from urllib.parse import urlsplit


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class ChainConfig:
    name: str
    rpc_url: str
    rpc_user: str
    rpc_password: str
    payout_address: str


@dataclass(frozen=True)
class Config:
    listen_host: str
    listen_port: int
    node_url: str
    chains: tuple
    journal_path: str
    poll_seconds: float
    resubmit_max_age: int


def _text(mapping, key, where):
    value = mapping.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f'{where}: "{key}" is missing')
    return value.strip()


def _http_url(value, where):
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ConfigError(f"{where}: {value!r} is not an http address")
    if parts.username or parts.password:
        raise ConfigError(f"{where}: put the user and password in their own settings, not in the address")
    return value


def _payout_address(entry, where):
    """The address a merged chain's rewards are paid to: given outright, or read from a file (the regtest test's node writes one)."""
    if "payoutAddressFile" in entry:
        path = _text(entry, "payoutAddressFile", where)
        try:
            with open(path, encoding="utf-8") as f:
                address = f.read().strip()
        except OSError:
            raise ConfigError(f"{where}: the address file {path} cannot be read") from None
        if not address:
            raise ConfigError(f"{where}: the address file {path} is empty")
        return address
    return _text(entry, "payoutAddress", where)


def load(env=None) -> Config:
    env = os.environ if env is None else env
    path = env.get("MM_CHAINS_FILE", "/config/aux-chains.json")
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    except FileNotFoundError:
        raise ConfigError(f"no merged-chain list at {path}") from None
    except ValueError as e:
        raise ConfigError(f"{path} is not valid JSON: {e}") from None
    entries = raw.get("chains") if isinstance(raw, dict) else None
    if not isinstance(entries, list) or not entries:
        raise ConfigError(f'{path}: "chains" must list at least one merged chain')

    chains, seen = [], set()
    for i, entry in enumerate(entries):
        where = f"{path}, chain {i + 1}"
        if not isinstance(entry, dict):
            raise ConfigError(f"{where}: not an object")
        name = _text(entry, "name", where)
        if name in seen:
            raise ConfigError(f"{where}: two chains are named {name}")
        seen.add(name)
        # A password can be given in the file or, better, as the name of an environment variable.
        password = entry.get("rpcPassword")
        if "rpcPasswordEnv" in entry:
            password = env.get(str(entry["rpcPasswordEnv"]), "")
        if not isinstance(password, str) or not password:
            raise ConfigError(f'{where}: no RPC password ("rpcPassword", or "rpcPasswordEnv" naming an environment variable that is set)')
        chains.append(ChainConfig(name, _http_url(_text(entry, "rpcUrl", where), where), _text(entry, "rpcUser", where), password,
                                  _payout_address(entry, where)))

    def number(key, default, low, high, kind=float):
        try:
            value = kind(env.get(key, default))
        except ValueError:
            raise ConfigError(f"{key} is not a number") from None
        if not low <= value <= high:
            raise ConfigError(f"{key} must be between {low} and {high}")
        return value

    return Config(
        listen_host=env.get("MM_LISTEN_HOST", "0.0.0.0"),
        listen_port=number("MM_LISTEN_PORT", "55413", 1, 65535, int),
        node_url=_http_url(env.get("MM_NODE_URL", "http://node:55413"), "MM_NODE_URL"),
        chains=tuple(chains),
        journal_path=env.get("MM_JOURNAL", "/data/merged-blocks.jsonl"),
        poll_seconds=number("MM_POLL_SECONDS", "2", 0.2, 60),
        resubmit_max_age=number("MM_RESUBMIT_MAX_AGE", "600", 0, 86400, int),
    )
