import json
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from orbitbounty.audit import AuditLog, spent_today, task_hash, verify_chain
from orbitbounty.policy import Policy, PolicyError, check_bounty, parse_amount
from orbitbounty.verifier import check_deliverable

W = "GWORKER" + "A" * 49
V = "GVERIFIER" + "B" * 47


class TestPolicy(unittest.TestCase):
    def setUp(self):
        self.policy = Policy()

    def test_valid_bounty(self):
        amt = check_bounty(self.policy, amount="20", worker=W, verifier=V)
        self.assertEqual(amt, Decimal("20"))

    def test_per_bounty_cap(self):
        with self.assertRaises(PolicyError):
            check_bounty(self.policy, amount="51", worker=W, verifier=V)

    def test_daily_cap(self):
        with self.assertRaises(PolicyError):
            check_bounty(self.policy, amount="20", worker=W, verifier=V,
                         spent_today_xlm=Decimal("190"))

    def test_below_minimum(self):
        with self.assertRaises(PolicyError):
            check_bounty(self.policy, amount="0.5", worker=W, verifier=V)

    def test_mainnet_blocked_by_default(self):
        with self.assertRaises(PolicyError):
            check_bounty(self.policy, amount="20", worker=W, verifier=V,
                         network="mainnet")

    def test_mainnet_allowed_only_when_opted_in(self):
        amt = check_bounty(Policy(allow_mainnet=True), amount="20",
                           worker=W, verifier=V, network="mainnet")
        self.assertEqual(amt, Decimal("20"))

    def test_allowlist(self):
        policy = Policy(allowed_workers=frozenset({W}))
        check_bounty(policy, amount="20", worker=W, verifier=V)
        with self.assertRaises(PolicyError):
            check_bounty(policy, amount="20", worker="GOTHER" + "C" * 50,
                         verifier=V)

    def test_worker_must_differ_from_verifier(self):
        with self.assertRaises(PolicyError):
            check_bounty(self.policy, amount="20", worker=W, verifier=W)

    def test_float_amount_rejected(self):
        with self.assertRaises(PolicyError):
            parse_amount(1.5)

    def test_sub_stroop_rejected(self):
        with self.assertRaises(PolicyError):
            parse_amount("0.00000001")

    def test_negative_rejected(self):
        with self.assertRaises(PolicyError):
            parse_amount("-5")


class TestAudit(unittest.TestCase):
    def test_chain_verifies(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "audit.jsonl"
            log = AuditLog(path)
            log.append("bounty_funded", amount_xlm="20", tx="abc")
            log.append("bounty_released", amount_xlm="20", tx="def")
            ok, n, bad = verify_chain(path)
            self.assertTrue(ok)
            self.assertEqual(n, 2)
            self.assertIsNone(bad)

    def test_tamper_detected(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "audit.jsonl"
            log = AuditLog(path)
            log.append("bounty_funded", amount_xlm="20")
            log.append("bounty_released", amount_xlm="20")
            lines = path.read_text().splitlines()
            entry = json.loads(lines[0])
            entry["amount_xlm"] = "9999"  # rewrite history
            lines[0] = json.dumps(entry, sort_keys=True)
            path.write_text("\n".join(lines) + "\n")
            ok, _n, bad = verify_chain(path)
            self.assertFalse(ok)
            self.assertEqual(bad, 0)

    def test_task_hash_is_canonical(self):
        a = task_hash({"b": 1, "a": 2})
        b = task_hash({"a": 2, "b": 1})
        self.assertEqual(a, b)
        self.assertEqual(len(a), 64)

    def test_spent_today(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "audit.jsonl"
            log = AuditLog(path)
            log.append("bounty_funded", amount_xlm="20")
            log.append("bounty_funded", amount_xlm="15")
            log.append("bounty_released", amount_xlm="20")
            self.assertEqual(Decimal(spent_today(path)), Decimal("35"))


class TestVerifier(unittest.TestCase):
    def test_accepts_matching_deliverable(self):
        spec = {"acceptance": {"contains_all": ["alpha", "beta"],
                               "min_bytes": 10}}
        verdict = check_deliverable(spec, b"alpha and beta, long enough")
        self.assertTrue(verdict["accepted"])

    def test_rejects_missing_marker(self):
        spec = {"acceptance": {"contains_all": ["alpha", "beta"]}}
        verdict = check_deliverable(spec, b"alpha only")
        self.assertFalse(verdict["accepted"])

    def test_exact_hash_criterion(self):
        import hashlib
        content = b"the answer is 42"
        spec = {"acceptance": {"sha256": hashlib.sha256(content).hexdigest()}}
        self.assertTrue(check_deliverable(spec, content)["accepted"])
        self.assertFalse(check_deliverable(spec, b"the answer is 43")["accepted"])

    def test_no_criteria_never_accepts(self):
        self.assertFalse(check_deliverable({}, b"anything")["accepted"])


class TestDashboard(unittest.TestCase):
    def test_render_without_run(self):
        from orbitbounty import dashboard
        html = dashboard.render()
        self.assertIn("OrbitBounty", html)


if __name__ == "__main__":
    unittest.main()
