"""Tiny stdlib dashboard: renders the latest demo run + audit trail.

No web framework, no build step: `python -m orbitbounty serve` then open
http://127.0.0.1:8765 . Read-only; it never touches secret keys.
"""
from __future__ import annotations

import html
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

RESULTS = Path(__file__).resolve().parent.parent / "results"


def _latest(pattern):
    files = sorted(RESULTS.glob(pattern))
    return files[-1] if files else None


def render() -> str:
    run_file = _latest("demo-run-*.json")
    if not run_file:
        body = "<p>No demo run yet. Run <code>python -m orbitbounty demo</code>.</p>"
        return f"<!doctype html><title>OrbitBounty</title><h1>OrbitBounty</h1>{body}"
    run = json.loads(run_file.read_text(encoding="utf-8"))
    rows = []
    for b in run["bounties"]:
        rows.append(
            "<tr>"
            f"<td>{html.escape(b['title'])}</td>"
            f"<td>{html.escape(b['amount_xlm'])} XLM</td>"
            f"<td>{html.escape(b['outcome'])}</td>"
            f"<td><a href='{html.escape(b['explorer_payout'])}'>payout tx</a></td>"
            f"<td><code>{html.escape(b['escrow'][:12])}...</code></td>"
            "</tr>"
        )
    accounts = "".join(
        f"<li>{html.escape(role)}: <code>{html.escape(pk)}</code> "
        f"({html.escape(run['balances_xlm'].get(role, '?'))} XLM)</li>"
        for role, pk in run["accounts"].items()
    )
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><title>OrbitBounty</title>
<style>body{{font-family:system-ui;margin:2rem;max-width:60rem}}
table{{border-collapse:collapse}}td,th{{border:1px solid #ccc;padding:.4rem .6rem}}</style>
</head><body>
<h1>OrbitBounty — agent bounty escrow on Stellar testnet</h1>
<p>Run {html.escape(run['run_id'])} · audit chain
{'OK' if run['audit_chain_ok'] else 'BROKEN'} ({html.escape(run['audit_log'])})</p>
<h2>Accounts</h2><ul>{accounts}</ul>
<h2>Bounties</h2>
<table><tr><th>Task</th><th>Amount</th><th>Outcome</th><th>Proof</th><th>Escrow</th></tr>
{''.join(rows)}</table>
<p>Release needs worker+verifier signatures; refund needs sponsor+verifier.
No single party can move escrowed funds alone.</p>
</body></html>"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        payload = render().encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_args):
        pass


def serve(port: int = 8765):
    print(f"OrbitBounty dashboard: http://127.0.0.1:{port}")
    HTTPServer(("127.0.0.1", port), Handler).serve_forever()
