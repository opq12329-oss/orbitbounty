"""Tamper-evident, hash-chained audit log (JSON Lines).

Every state transition of a bounty (funded, submitted, verified, released,
refunded) is appended as one JSON line whose hash covers the previous
line's hash. Editing or deleting history breaks the chain, and
``verify_chain`` finds the first broken link. The on-chain transaction
hashes recorded here let anyone cross-check the log against Horizon.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

GENESIS = "0" * 64


def canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def task_hash(spec: dict) -> str:
    """SHA-256 of the canonical task specification.

    The 32-byte digest is bound to the funding transaction as a hash memo,
    so the exact task the sponsor paid for is provable from the ledger.
    """
    return hashlib.sha256(canonical(spec).encode("utf-8")).hexdigest()


def deliverable_hash(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


class AuditLog:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._prev = self._last_hash()

    def _last_hash(self) -> str:
        if not self.path.exists():
            return GENESIS
        last = GENESIS
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                last = json.loads(line)["hash"]
        return last

    def append(self, event: str, **fields) -> dict:
        entry = {
            "ts": int(time.time()),
            "event": event,
            "prev": self._prev,
            **fields,
        }
        entry["hash"] = hashlib.sha256(canonical(entry).encode("utf-8")).hexdigest()
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(canonical(entry) + "\n")
        self._prev = entry["hash"]
        return entry

    def entries(self) -> list:
        if not self.path.exists():
            return []
        return [
            json.loads(line)
            for line in self.path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]


def verify_chain(path) -> tuple:
    """Return (ok, entries_checked, first_bad_index_or_None)."""
    prev = GENESIS
    entries = AuditLog(path).entries()
    for i, entry in enumerate(entries):
        recorded = entry.get("hash")
        body = {k: v for k, v in entry.items() if k != "hash"}
        expect = hashlib.sha256(canonical(body).encode("utf-8")).hexdigest()
        if recorded != expect or entry.get("prev") != prev:
            return False, len(entries), i
        prev = recorded
    return True, len(entries), None


def spent_today(path, now=None) -> str:
    """Sum of bounty amounts funded in the last 24h, from the audit log."""
    from decimal import Decimal

    now = int(time.time()) if now is None else now
    total = Decimal("0")
    for entry in AuditLog(path).entries():
        if entry.get("event") == "bounty_funded" and now - entry["ts"] < 86400:
            total += Decimal(str(entry["amount_xlm"]))
    return str(total)
