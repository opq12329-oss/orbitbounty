"""Spending-policy guardrails checked before any transaction is signed.

An autonomous agent that can move money needs hard limits that live outside
the agent's own reasoning: a per-bounty cap, a daily cap, an allowlist of
counterparties, and a ban on mainnet unless a human explicitly opts in.
Every check here is pure and unit-tested; nothing signs until they all pass.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation


class PolicyError(ValueError):
    """Raised when a proposed bounty violates the spending policy."""


@dataclass(frozen=True)
class Policy:
    max_per_bounty_xlm: Decimal = Decimal("50")
    max_daily_xlm: Decimal = Decimal("200")
    min_bounty_xlm: Decimal = Decimal("1")
    # Empty allowlist = allow any counterparty (demo mode). Production
    # deployments should pin the worker/verifier accounts they trust.
    allowed_workers: frozenset = field(default_factory=frozenset)
    allowed_verifiers: frozenset = field(default_factory=frozenset)
    allow_mainnet: bool = False

    @classmethod
    def from_dict(cls, data: dict) -> "Policy":
        return cls(
            max_per_bounty_xlm=Decimal(str(data.get("max_per_bounty_xlm", "50"))),
            max_daily_xlm=Decimal(str(data.get("max_daily_xlm", "200"))),
            min_bounty_xlm=Decimal(str(data.get("min_bounty_xlm", "1"))),
            allowed_workers=frozenset(data.get("allowed_workers", [])),
            allowed_verifiers=frozenset(data.get("allowed_verifiers", [])),
            allow_mainnet=bool(data.get("allow_mainnet", False)),
        )


def parse_amount(raw) -> Decimal:
    """Parse an XLM amount, rejecting floats, negatives and excess precision.

    Stellar amounts have at most 7 decimal places (1 stroop = 1e-7 XLM).
    Floats are rejected outright: binary floating point has no place in
    money handling.
    """
    if isinstance(raw, float):
        raise PolicyError("amount must be a string or Decimal, not float")
    try:
        amount = Decimal(str(raw))
    except InvalidOperation as exc:
        raise PolicyError(f"invalid amount: {raw!r}") from exc
    if amount <= 0:
        raise PolicyError("amount must be positive")
    if -amount.as_tuple().exponent > 7:
        raise PolicyError("amount has more than 7 decimal places (below 1 stroop)")
    return amount


def check_bounty(
    policy: Policy,
    *,
    amount,
    worker: str,
    verifier: str,
    spent_today_xlm=Decimal("0"),
    network: str = "testnet",
) -> Decimal:
    """Validate a proposed bounty against the policy. Returns the amount."""
    amount = parse_amount(amount)
    if network == "mainnet" and not policy.allow_mainnet:
        raise PolicyError("mainnet is disabled by policy (allow_mainnet=false)")
    if network not in ("testnet", "mainnet"):
        raise PolicyError(f"unknown network: {network!r}")
    if amount < policy.min_bounty_xlm:
        raise PolicyError(f"bounty {amount} XLM is below minimum {policy.min_bounty_xlm}")
    if amount > policy.max_per_bounty_xlm:
        raise PolicyError(
            f"bounty {amount} XLM exceeds per-bounty cap {policy.max_per_bounty_xlm}"
        )
    spent = parse_amount(spent_today_xlm) if Decimal(str(spent_today_xlm)) else Decimal("0")
    if spent + amount > policy.max_daily_xlm:
        raise PolicyError(
            f"daily cap exceeded: spent {spent} + {amount} > {policy.max_daily_xlm} XLM"
        )
    if policy.allowed_workers and worker not in policy.allowed_workers:
        raise PolicyError(f"worker {worker} is not on the allowlist")
    if policy.allowed_verifiers and verifier not in policy.allowed_verifiers:
        raise PolicyError(f"verifier {verifier} is not on the allowlist")
    if worker == verifier:
        raise PolicyError("worker and verifier must be different accounts")
    return amount
