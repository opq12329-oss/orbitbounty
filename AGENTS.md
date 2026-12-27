# AGENTS.md

OrbitBounty: policy-guarded agent bounty escrow on Stellar testnet.

Run everything from the repo root:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m unittest discover -s tests   # 20 offline tests, no network
.venv/bin/python -m orbitbounty demo              # live testnet end-to-end (~1 min)
.venv/bin/python -m orbitbounty serve             # dashboard on http://127.0.0.1:8765
```

Notes for agents/judges:
- No environment variables or secrets are required. The demo creates fresh
  testnet keypairs, funds them with Friendbot, and stores secret keys outside
  the repo in `~/.orbitbounty/` (0600). Never commit key files.
- Evidence of the original run: `results/demo-run-20261227T020328Z.json` and
  `results/audit-20261227T020328Z.jsonl`; verify with
  `.venv/bin/python -m orbitbounty verify-audit results/audit-20261227T020328Z.jsonl`.
- Mainnet is blocked by the spending policy unless explicitly enabled in code.
