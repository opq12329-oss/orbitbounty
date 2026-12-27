"""Stellar testnet operations for OrbitBounty escrow.

Escrow model (native Stellar multisig, no smart contract needed):
  * The sponsor creates a dedicated escrow account funded with the bounty
    plus a small reserve buffer. The funding transaction carries the task
    spec hash as a hash memo.
  * The escrow account's master key weight is set to 0 and three signers
    are installed -- sponsor, worker, verifier -- each weight 1, with
    low/medium/high thresholds of 2.
  * Funds can therefore move only with any 2 of the 3 signatures:
      worker + verifier  -> release (work accepted)
      sponsor + verifier -> refund  (work rejected / expired)
      sponsor + worker   -> mutual settlement
    No single party, including the sponsor who funded it and the agent
    operating this software, can move the money alone.
"""
from __future__ import annotations

import json
import os
import time
import urllib.request
from decimal import Decimal
from pathlib import Path

from stellar_sdk import Asset, Keypair, Network, Server, Signer, TransactionBuilder

HORIZON_TESTNET = "https://horizon-testnet.stellar.org"
FRIENDBOT = "https://friendbot.stellar.org"
EXPLORER_TX = "https://stellar.expert/explorer/testnet/tx/{hash}"
EXPLORER_ACCOUNT = "https://stellar.expert/explorer/testnet/account/{account}"

# Extra XLM kept in escrow above the bounty. The minimum balance is
# (2 + number of extra signers) * 0.5 XLM = 2.5 XLM with 3 signers, so
# the buffer must exceed that plus the payout fee, or the release payment
# fails with op_underfunded.
ESCROW_BUFFER_XLM = Decimal("3.5")


class StellarError(RuntimeError):
    pass


def server() -> Server:
    return Server(HORIZON_TESTNET)


def friendbot_fund(public_key: str, timeout: int = 30) -> dict:
    url = f"{FRIENDBOT}?addr={public_key}"
    req = urllib.request.Request(url, headers={"User-Agent": "orbitbounty/0.1"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as exc:  # friendbot returns 400 if already funded
        raise StellarError(f"friendbot funding failed for {public_key}: {exc}") from exc


def wait_for_account(srv: Server, public_key: str, attempts: int = 20) -> dict:
    last = None
    for _ in range(attempts):
        try:
            return srv.accounts().account_id(public_key).call()
        except Exception as exc:  # not yet visible on Horizon
            last = exc
            time.sleep(1.5)
    raise StellarError(f"account {public_key} not visible on Horizon: {last}")


def balance_xlm(srv: Server, public_key: str) -> Decimal:
    data = srv.accounts().account_id(public_key).call()
    for bal in data["balances"]:
        if bal["asset_type"] == "native":
            return Decimal(bal["balance"])
    return Decimal("0")


def _submit(srv: Server, tx, attempts: int = 4) -> str:
    """Submit with retry. A Horizon read-timeout does not mean the
    transaction failed: check by hash before resubmitting the same
    envelope (same sequence number, so a duplicate cannot double-spend).
    """
    tx_hash = tx.hash_hex()
    last_exc = None
    for attempt in range(attempts):
        try:
            resp = srv.submit_transaction(tx)
            return resp["hash"]
        except Exception as exc:
            last_exc = exc
            if "tx_failed" in str(exc) or "op_" in str(exc):
                break  # deterministic failure; retrying cannot help
            # Did it land despite the error?
            for _ in range(6):
                try:
                    data = srv.transactions().transaction(tx_hash).call()
                    if data.get("successful"):
                        return tx_hash
                    break
                except Exception:
                    time.sleep(2)
            if attempt < attempts - 1:
                time.sleep(3 * (attempt + 1))
    raise StellarError(f"submit failed after {attempts} attempts "
                       f"(tx {tx_hash}): {last_exc}")


def create_escrow(srv, sponsor: Keypair, escrow: Keypair, amount: Decimal,
                  task_hash_hex: str) -> str:
    """Sponsor creates + funds the escrow account. Returns tx hash."""
    account = srv.load_account(sponsor.public_key)
    tx = (
        TransactionBuilder(account, Network.TESTNET_NETWORK_PASSPHRASE, base_fee=1000)
        .append_create_account_op(
            destination=escrow.public_key,
            starting_balance=str(amount + ESCROW_BUFFER_XLM),
        )
        .add_hash_memo(bytes.fromhex(task_hash_hex))
        .set_timeout(180)
        .build()
    )
    tx.sign(sponsor)
    return _submit(srv, tx)


def lock_escrow(srv, escrow: Keypair, sponsor_pk: str, worker_pk: str,
                verifier_pk: str) -> str:
    """Install 2-of-3 signers and disable the escrow master key."""
    account = srv.load_account(escrow.public_key)
    builder = TransactionBuilder(
        account, Network.TESTNET_NETWORK_PASSPHRASE, base_fee=1000
    )
    for pk in (sponsor_pk, worker_pk, verifier_pk):
        builder.append_set_options_op(signer=Signer.ed25519_public_key(pk, 1))
    builder.append_set_options_op(
        master_weight=0, low_threshold=2, med_threshold=2, high_threshold=2
    )
    tx = builder.set_timeout(180).build()
    tx.sign(escrow)  # last use of the escrow master key
    return _submit(srv, tx)


def escrow_signers(srv, escrow_pk: str) -> dict:
    data = srv.accounts().account_id(escrow_pk).call()
    return {
        "thresholds": data["thresholds"],
        "signers": [
            {"key": s["key"], "weight": s["weight"]} for s in data["signers"]
        ],
    }


def pay_from_escrow(srv, escrow_pk: str, destination_pk: str, amount: Decimal,
                    memo_hash_hex: str, signers: list) -> str:
    """Move funds out of escrow; needs 2 of the 3 installed signers."""
    if len(signers) < 2:
        raise StellarError("escrow release/refund requires at least 2 signers")
    account = srv.load_account(escrow_pk)
    tx = (
        TransactionBuilder(account, Network.TESTNET_NETWORK_PASSPHRASE, base_fee=1000)
        .append_payment_op(destination=destination_pk, asset=Asset.native(),
                           amount=str(amount))
        .add_hash_memo(bytes.fromhex(memo_hash_hex))
        .set_timeout(180)
        .build()
    )
    for kp in signers:
        tx.sign(kp)
    return _submit(srv, tx)


def verify_tx(srv, tx_hash: str) -> dict:
    data = srv.transactions().transaction(tx_hash).call()
    return {
        "hash": data["hash"],
        "successful": data["successful"],
        "ledger": data["ledger"],
        "created_at": data["created_at"],
        "source_account": data["source_account"],
        "memo_type": data.get("memo_type"),
        "memo": data.get("memo"),
        "explorer": EXPLORER_TX.format(hash=tx_hash),
    }


# ---------------------------------------------------------------- keystore
def keystore_path() -> Path:
    home = os.environ.get("ORBITBOUNTY_HOME", str(Path.home() / ".orbitbounty"))
    return Path(home)


def save_keys(name: str, keys: dict) -> Path:
    """Persist secret keys outside the repo, owner-only (0600)."""
    directory = keystore_path()
    directory.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(directory, 0o700)
    except OSError:
        pass
    path = directory / f"{name}.json"
    payload = {role: kp.secret for role, kp in keys.items()}
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(payload, fh)
    os.chmod(path, 0o600)
    return path
