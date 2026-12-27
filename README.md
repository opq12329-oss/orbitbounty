# OrbitBounty — policy-guarded agent bounty escrow on Stellar

**Stellar Hacks: Full Orbit submission.** OrbitBounty lets an AI agent hire
another agent (or a human) for a task and pay in XLM, without either side
having to trust the other — and without the paying agent being able to move
money outside hard, pre-set limits.

## The problem

Agent payments are live on Stellar, but an autonomous agent holding a funded
wallet is a liability: a prompt injection, a bug, or a dishonest counterparty
can drain it, and a worker agent has no guarantee of being paid after doing
the work. OrbitBounty solves both sides with native Stellar multisig — no
smart contract required.

## How it works

1. **Policy first.** Before anything is signed, a spending policy is checked:
   per-bounty cap (default 50 XLM), daily cap (200 XLM, summed from the audit
   log), optional worker/verifier allowlists, and mainnet disabled unless a
   human explicitly opts in. Float amounts are rejected; money is `Decimal`.
2. **Escrow funding.** The sponsor creates a dedicated escrow account funded
   with the bounty plus a reserve buffer. The funding transaction carries the
   SHA-256 of the canonical task spec (title, amount, worker, verifier,
   acceptance criteria) as a **hash memo**, so exactly what was paid for is
   provable from the ledger.
3. **2-of-3 lock.** The escrow account's master key weight is set to 0 and
   three signers are installed — sponsor, worker, verifier — each weight 1,
   thresholds 2. Funds move only with any two signatures:
   - worker + verifier → **release** (work accepted)
   - sponsor + verifier → **refund** (work rejected or expired)
   - sponsor + worker → mutual settlement

   No single party — including the agent operating this software — can move
   the money alone.
4. **Deterministic verification.** The verifier re-checks the deliverable
   against the acceptance criteria committed in the task spec (exact SHA-256,
   required markers, size bounds) and only then co-signs. It never trusts the
   worker's claim.
5. **Tamper-evident audit.** Every transition is appended to a hash-chained
   JSONL audit log recording the on-chain tx hashes. Rewriting history breaks
   the chain; `verify-audit` finds the first broken link, and every entry can
   be cross-checked against Horizon.

## Proof it runs (Stellar testnet, 2026-12-27)

Full end-to-end run, both outcomes. Raw evidence in
[`results/demo-run-20261227T020328Z.json`](results/demo-run-20261227T020328Z.json)
and [`results/audit-20261227T020328Z.jsonl`](results/audit-20261227T020328Z.jsonl).

| Step | Transaction |
|---|---|
| Fund escrow #1 (20 XLM, task-hash memo) | [`3f3c917d…f8ce`](https://stellar.expert/explorer/testnet/tx/3f3c917defbe3b255b3e8d3293eb4a5a5c488b4917ac83d428dda154f241f8ce) |
| Lock escrow #1 (2-of-3, master weight 0) | [`10d95c90…74a0`](https://stellar.expert/explorer/testnet/tx/10d95c90302bfe9ff5b41b2210df2eda2c17f63b40f44eb21bf66279127174a0) |
| Release to worker (worker+verifier) | [`c6b40211…889e`](https://stellar.expert/explorer/testnet/tx/c6b4021122cab0b6662ac2c23a5cde6774293b8a09ea54edce132d45e062889e) |
| Fund escrow #2 (15 XLM) | [`4f1ef9b3…2823`](https://stellar.expert/explorer/testnet/tx/4f1ef9b3f780ef6bc23b068fdc76351f2a9bc6a9c4910ed02640cf20caab2823) |
| Lock escrow #2 (2-of-3) | [`fe61b8e9…3e57c`](https://stellar.expert/explorer/testnet/tx/fe61b8e9d494a09febc51489ef44a68a9738041c7c6b3fe6f5d0a888d2d3e57c) |
| Refund to sponsor after failed verification (sponsor+verifier) | [`5ac899f4…0061`](https://stellar.expert/explorer/testnet/tx/5ac899f4ec8f22b98814566fc60a8e5499ea8f061b2fd12cb290d387997e0061) |

Accounts: sponsor `GBBEJUDVRZJ4Y3ZTYOSOEBRXMGGF5Z62XKZ4K6OETOWNBL6X4KCGH7TT`,
worker `GABRBQHUQX746QATHRLPY65AKFHYNR32DYWKNN7O2QE4WPYOOXETP7BR`,
verifier `GDUEJMNGB7H4OFFOIQ4ALEOEQGPNYE2YPCPT3JI63ZQS2DK6BAONCAXT`,
escrows `GDPWMRCRMM5JDQSWYH6G3KX43ZRODYY4WJZREUOIB3L6UQZ7SYLYAK7W` and
`GCQR7GMDL6T62AYGXBALEJN54BKTOTPISYIUFJJLU5XHDGC5R7EPIQR5`.
Worker balance went 10,000 → 10,020 XLM; the rejected bounty returned to the
sponsor. (Testnet XLM from Friendbot; no real funds.)

## How to run

Requires Python 3.10+. No API keys, no secrets in the repo.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m unittest discover -s tests   # 20 offline tests
.venv/bin/python -m orbitbounty demo              # full testnet end-to-end
.venv/bin/python -m orbitbounty serve             # dashboard: http://127.0.0.1:8765
.venv/bin/python -m orbitbounty verify-audit results/audit-20261227T020328Z.jsonl
.venv/bin/python -m orbitbounty status GABRBQHUQX746QATHRLPY65AKFHYNR32DYWKNN7O2QE4WPYOOXETP7BR
```

The demo generates fresh sponsor/worker/verifier keypairs, funds them via
Friendbot, and runs one accepted and one rejected bounty. Secret keys are
written **outside** the repo to `~/.orbitbounty/` (mode 0600; override with
`ORBITBOUNTY_HOME`) and are never printed. Each run writes its audit log and
summary JSON to `results/`.

## Layout

```
orbitbounty/
  policy.py       spending guardrails (caps, allowlists, mainnet gate)
  stellar_ops.py  escrow create/lock/payout, Horizon submit with retry
  verifier.py     deterministic acceptance checks
  audit.py        hash-chained audit log, task/deliverable hashing
  cli.py          demo / verify-audit / status / serve
  dashboard.py    stdlib-only read-only web dashboard
tests/            20 unit tests (policy, audit tamper detection, verifier)
results/          evidence from the 2026-12-27 testnet run
```

## Honest limitations

- Testnet only as shipped; the policy gate blocks mainnet by default.
- Acceptance criteria are deterministic (hash/markers/size). Judging open-ended
  creative work still needs a human or model-based verifier — the 2-of-3
  design lets you plug one in as the verifier signer.
- Each escrow keeps a 3.5 XLM buffer for the multisig minimum balance
  (2.5 XLM with three signers); the remainder stays in the escrow account and
  can be swept later by any 2 of the 3 signers.
- No expiry automation yet: a refund after deadline is a sponsor+verifier
  transaction, currently triggered manually.

## AI disclosure

This project was built with AI assistance (Muse) during the hackathon
submission period, including code, tests and this README. The demo run above
was executed for real on Stellar testnet; all transaction hashes are
verifiable on Horizon / stellar.expert.

## License

MIT — see [LICENSE](LICENSE).
