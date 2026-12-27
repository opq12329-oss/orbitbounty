"""OrbitBounty command line.

  python -m orbitbounty demo            full testnet end-to-end demo
  python -m orbitbounty verify-audit F  check the hash-chained audit log
  python -m orbitbounty status ACCOUNT  show a testnet account balance
  python -m orbitbounty serve           local dashboard on :8765
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from decimal import Decimal
from pathlib import Path

from stellar_sdk import Keypair

from . import stellar_ops as ops
from .audit import AuditLog, spent_today, task_hash, verify_chain
from .policy import Policy, PolicyError, check_bounty
from .verifier import check_deliverable

RESULTS = Path(__file__).resolve().parent.parent / "results"


def _log(msg):
    print(msg, flush=True)


def run_bounty(srv, audit, policy, keys, *, title, amount, deliverable: bytes,
               acceptance: dict, expect_accept: bool) -> dict:
    sponsor, worker, verifier = keys["sponsor"], keys["worker"], keys["verifier"]
    escrow = Keypair.random()
    spec = {
        "title": title,
        "amount_xlm": str(amount),
        "worker": worker.public_key,
        "verifier": verifier.public_key,
        "acceptance": acceptance,
        "network": "testnet",
    }
    th = task_hash(spec)
    check_bounty(
        policy, amount=amount, worker=worker.public_key,
        verifier=verifier.public_key,
        spent_today_xlm=Decimal(spent_today(audit.path)), network="testnet",
    )
    _log(f"\n== Bounty: {title} ({amount} XLM) ==")
    _log(f"task spec sha256 : {th}")
    _log(f"escrow account   : {escrow.public_key}")

    fund_tx = ops.create_escrow(srv, sponsor, escrow, amount, th)
    _log(f"fund escrow tx   : {fund_tx}")
    ops.wait_for_account(srv, escrow.public_key)
    lock_tx = ops.lock_escrow(srv, escrow, sponsor.public_key,
                              worker.public_key, verifier.public_key)
    _log(f"lock 2-of-3 tx   : {lock_tx}")
    signers = ops.escrow_signers(srv, escrow.public_key)
    _log(f"escrow thresholds: {signers['thresholds']} "
         f"signers={[(s['key'][:6], s['weight']) for s in signers['signers']]}")
    audit.append("bounty_funded", title=title, amount_xlm=str(amount),
                 escrow=escrow.public_key, task_hash=th,
                 fund_tx=fund_tx, lock_tx=lock_tx)

    verdict = check_deliverable(spec, deliverable)
    for c in verdict["checks"]:
        _log(f"verifier check   : {c['check']}: {'PASS' if c['pass'] else 'FAIL'}"
             f" ({c['detail']})")
    audit.append("deliverable_checked", title=title,
                 deliverable_sha256=verdict["deliverable_sha256"],
                 accepted=verdict["accepted"], checks=verdict["checks"])
    assert verdict["accepted"] == expect_accept, "unexpected verifier verdict"

    if verdict["accepted"]:
        pay_tx = ops.pay_from_escrow(
            srv, escrow.public_key, worker.public_key, amount,
            verdict["deliverable_sha256"], signers=[worker, verifier])
        event, dest = "bounty_released", worker.public_key
        _log(f"release tx       : {pay_tx}  (worker+verifier)")
    else:
        pay_tx = ops.pay_from_escrow(
            srv, escrow.public_key, sponsor.public_key, amount,
            verdict["deliverable_sha256"], signers=[sponsor, verifier])
        event, dest = "bounty_refunded", sponsor.public_key
        _log(f"refund tx        : {pay_tx}  (sponsor+verifier)")
    audit.append(event, title=title, amount_xlm=str(amount),
                 escrow=escrow.public_key, destination=dest, tx=pay_tx)
    info = ops.verify_tx(srv, pay_tx)
    _log(f"verified on-chain: successful={info['successful']} "
         f"ledger={info['ledger']} {info['explorer']}")
    return {
        "title": title, "amount_xlm": str(amount), "task_hash": th,
        "escrow": escrow.public_key, "fund_tx": fund_tx, "lock_tx": lock_tx,
        "payout_tx": pay_tx, "outcome": event,
        "deliverable_sha256": verdict["deliverable_sha256"],
        "explorer_payout": info["explorer"],
    }


def cmd_demo(_args) -> int:
    srv = ops.server()
    run_id = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    RESULTS.mkdir(parents=True, exist_ok=True)
    audit = AuditLog(RESULTS / f"audit-{run_id}.jsonl")
    policy = Policy()  # 50 XLM/bounty, 200 XLM/day, testnet only

    keys = {role: Keypair.random() for role in ("sponsor", "worker", "verifier")}
    key_path = ops.save_keys(f"demo-{run_id}", keys)
    _log(f"secret keys saved outside repo: {key_path} (mode 0600, never printed)")
    for role, kp in keys.items():
        _log(f"{role:9s}: {kp.public_key}")
        ops.friendbot_fund(kp.public_key)
        ops.wait_for_account(srv, kp.public_key)
    _log("friendbot funded sponsor/worker/verifier on testnet")

    good = (b"# Stellar agent payments brief\n"
            b"Escrow release requires worker+verifier signatures.\n"
            b"Task hash is bound in the funding memo.\n")
    bad = b"trust me, the work is done\n"

    results = [
        run_bounty(
            srv, audit, policy, keys,
            title="Write a brief on agent escrow payments",
            amount=Decimal("20"), deliverable=good,
            acceptance={"contains_all": ["worker+verifier", "funding memo"],
                        "min_bytes": 80},
            expect_accept=True),
        run_bounty(
            srv, audit, policy, keys,
            title="Write a brief on agent escrow payments (retry)",
            amount=Decimal("15"), deliverable=bad,
            acceptance={"contains_all": ["worker+verifier", "funding memo"],
                        "min_bytes": 80},
            expect_accept=False),
    ]

    _log("\n== Final balances (testnet XLM) ==")
    balances = {}
    for role, kp in keys.items():
        balances[role] = str(ops.balance_xlm(srv, kp.public_key))
        _log(f"{role:9s}: {balances[role]}")
    for r in results:
        escrow_bal = str(ops.balance_xlm(srv, r["escrow"]))
        balances[f"escrow:{r['escrow']}"] = escrow_bal
        _log(f"escrow ({r['outcome']}): {escrow_bal} (reserve buffer remains)")

    ok, n, bad_idx = verify_chain(audit.path)
    _log(f"\naudit chain: {'OK' if ok else f'BROKEN at {bad_idx}'} "
         f"({n} entries, {audit.path.name})")
    summary = {
        "run_id": run_id, "network": "testnet",
        "accounts": {r: kp.public_key for r, kp in keys.items()},
        "bounties": results, "balances_xlm": balances,
        "audit_log": audit.path.name, "audit_chain_ok": ok,
    }
    out = RESULTS / f"demo-run-{run_id}.json"
    out.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    _log(f"summary written: {out}")
    return 0 if ok else 1


def cmd_verify_audit(args) -> int:
    ok, n, bad_idx = verify_chain(args.file)
    print(f"{'OK' if ok else f'BROKEN at entry {bad_idx}'}: {n} entries in {args.file}")
    return 0 if ok else 1


def cmd_status(args) -> int:
    srv = ops.server()
    print(f"{args.account}: {ops.balance_xlm(srv, args.account)} XLM (testnet)")
    print(ops.EXPLORER_ACCOUNT.format(account=args.account))
    return 0


def cmd_serve(args) -> int:
    from .dashboard import serve
    serve(port=args.port)
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="orbitbounty")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo", help="run the full testnet demo")
    p = sub.add_parser("verify-audit"); p.add_argument("file")
    p = sub.add_parser("status"); p.add_argument("account")
    p = sub.add_parser("serve"); p.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    try:
        return {"demo": cmd_demo, "verify-audit": cmd_verify_audit,
                "status": cmd_status, "serve": cmd_serve}[args.cmd](args)
    except PolicyError as exc:
        print(f"policy rejected: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
