"""Deterministic acceptance checks a verifier agent runs before co-signing.

The verifier never trusts the worker's claim. It re-checks the deliverable
against the acceptance criteria committed in the task spec (the same spec
whose hash is in the funding transaction memo) and only then co-signs the
release. Supported criteria are deliberately simple and auditable:

  * ``sha256``        -- deliverable must hash to an exact expected value
                         (committed-answer tasks, data deliveries)
  * ``contains_all``  -- deliverable text must contain every marker string
  * ``min_bytes`` / ``max_bytes`` -- size bounds
"""
from __future__ import annotations

from .audit import deliverable_hash


def check_deliverable(spec: dict, content: bytes) -> dict:
    criteria = spec.get("acceptance", {})
    checks = []

    if "sha256" in criteria:
        actual = deliverable_hash(content)
        checks.append({
            "check": "sha256",
            "pass": actual == criteria["sha256"],
            "detail": f"expected {criteria['sha256'][:16]}..., got {actual[:16]}...",
        })
    if "contains_all" in criteria:
        text = content.decode("utf-8", errors="replace")
        missing = [m for m in criteria["contains_all"] if m not in text]
        checks.append({
            "check": "contains_all",
            "pass": not missing,
            "detail": "all markers present" if not missing else f"missing: {missing}",
        })
    if "min_bytes" in criteria:
        checks.append({
            "check": "min_bytes",
            "pass": len(content) >= int(criteria["min_bytes"]),
            "detail": f"{len(content)} bytes (min {criteria['min_bytes']})",
        })
    if "max_bytes" in criteria:
        checks.append({
            "check": "max_bytes",
            "pass": len(content) <= int(criteria["max_bytes"]),
            "detail": f"{len(content)} bytes (max {criteria['max_bytes']})",
        })
    if not checks:
        checks.append({"check": "criteria_present", "pass": False,
                       "detail": "task spec has no acceptance criteria"})
    return {
        "accepted": all(c["pass"] for c in checks),
        "checks": checks,
        "deliverable_sha256": deliverable_hash(content),
    }
