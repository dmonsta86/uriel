"""Tests for error-aversive asymmetric-loss calibration and Symmetric Zero-Trust audits."""
from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from uriel import calibration as cal
from uriel import research_record as rr
from uriel.cli import main
from uriel.core import Refusal
from uriel.record_store import Folder, digest


class ErrorAversiveCalibrationTests(unittest.TestCase):
    def test_exact_asymmetric_quadratic_foc_and_monotonicity(self) -> None:
        # At lambda = 1 (symmetric Brier scoring), c*(p, 1) == p
        for p in (0.0, 0.25, 0.5, 0.75, 1.0):
            self.assertAlmostEqual(cal.optimal_commitment(p, 1.0), p, places=9)

        # At lambda = 3.5, c*(0.70, 3.5) = 0.70 / (0.70 + 3.5 * 0.30) = 0.70 / 1.75 = 0.40
        self.assertAlmostEqual(cal.optimal_commitment(0.70, 3.5), 0.40, places=9)
        self.assertLess(cal.optimal_commitment(0.70, 5.0), cal.optimal_commitment(0.70, 2.0))

        # Indirect utility matches U(c*, 0) = p^2 / (p + lambda*(1-p))
        p_val, lam = 0.80, 3.5
        c_star = cal.optimal_commitment(p_val, lam)
        direct_u = p_val * (2.0 * c_star - c_star ** 2) - lam * (1.0 - p_val) * (c_star ** 2)
        self.assertAlmostEqual(cal.expected_calibrated_utility(p_val, lam), direct_u, places=9)

    def test_conflict_lift_and_optimal_test_stopping(self) -> None:
        low_conflict = cal.plan_error_aversive_calibration(
            0.72, passed_tests=0, candidate_test_power=0.35, lambda_error=3.5, conflict_index=0.0
        )
        high_conflict = cal.plan_error_aversive_calibration(
            0.72, passed_tests=0, candidate_test_power=0.35, lambda_error=3.5, conflict_index=0.9
        )
        self.assertGreater(
            high_conflict["current"]["required_commitment_threshold"],
            low_conflict["current"]["required_commitment_threshold"],
        )
        self.assertGreaterEqual(
            high_conflict["recommendation"]["tests_needed_for_threshold"],
            low_conflict["recommendation"]["tests_needed_for_threshold"],
        )
        self.assertEqual(low_conflict["recommendation"]["decision"], "GATHER_ADVERSARIAL_EVIDENCE")
        self.assertEqual(low_conflict["current"]["gated_high_confidence_error_pct"], 0.0)

        # After 6 strong passed tests, posterior crosses commitment threshold -> COMMIT_CALIBRATED
        well_tested = cal.plan_error_aversive_calibration(
            0.75, passed_tests=6, candidate_test_power=0.40, lambda_error=3.5, conflict_index=0.0
        )
        self.assertEqual(well_tested["recommendation"]["decision"], "COMMIT_CALIBRATED")
        self.assertGreaterEqual(well_tested["current"]["optimal_commitment"], 0.75)

    def test_invalid_calibration_parameters_refuse_cleanly(self) -> None:
        for bad_kwargs in (
            {"prior_p0": -0.1},
            {"prior_p0": 1.2},
            {"prior_p0": 0.5, "lambda_error": 0.0},
            {"prior_p0": 0.5, "test_cost_kappa": -0.01},
            {"prior_p0": 0.5, "passed_tests": -1},
            {"prior_p0": True},
        ):
            with self.subTest(bad_kwargs=bad_kwargs), self.assertRaises(Refusal):
                cal.plan_error_aversive_calibration(**bad_kwargs)


class SymmetricZeroTrustRecordTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.folder = self.root / "record"
        self.store = Folder(self.folder)
        rr.initialize(self.store, "zt-demo", "Does the mechanism hold without unverified authority or self-cache?\n", "evidence-neutral")
        rr.add_record(self.store, "paper-src", {
            "kind": "source",
            "provenance": "Synthetic external summary",
            "original_text": "Prior authors concluded the effect is universal.",
            "sha256": digest("Prior authors concluded the effect is universal."),
        })
        rr.add_record(self.store, "raw-src", {
            "kind": "source",
            "provenance": "Synthetic raw measurement table",
            "original_text": "trial,delta\n1,2.4\n2,2.5\n",
            "sha256": digest("trial,delta\n1,2.4\n2,2.5\n"),
        })

    def test_symmetric_zero_trust_flags_both_external_conclusions_and_internal_assumptions(self) -> None:
        rr.add_record(self.store, "ext-conc-dp", {
            "kind": "datapoint",
            "statement": "External review claimed universal transfer.",
            "source": "paper-src",
            "locator": "line 1",
            "value": "universal",
            "unit": "qualitative",
            "uncertainty": "unstated",
            "tag": "assumed",
            "source_kind": "conclusion",
            "processing": [],
        })
        rr.add_record(self.store, "v-on-authority", {
            "kind": "verdict",
            "target": "paper-src",
            "verdict": "solid",
            "scope": "Synthetic test",
            "reason": "Adopted external conclusion and internal assumption without raw test.",
            "basis": ["ext-conc-dp"],
            "attacks": [{"test": "ext-conc-dp", "outcome": "survived", "reason": "Quoted review"}],
        })
        for idx in range(6):
            rr.add_record(self.store, f"open-lead-{idx}", {
                "kind": "lead",
                "idea": f"Unconsolidated branch {idx}",
                "status": "idea",
                "owner": "researcher",
            })

        audit = cal.audit_symmetric_zero_trust_record(self.store, max_unconsolidated_leads=4)
        codes = {f["code"] for f in audit["findings"]}
        self.assertEqual(audit["status"], "ACTION_REQUIRED")
        self.assertIn("AUTHORITY_CONCLUSION_AS_PREMISE", codes)
        self.assertIn("SOLID_VERDICT_ON_ASSUMED_PREMISE", codes)
        self.assertIn("SINGLE_ATTACK_SOLID_VERDICT", codes)
        self.assertIn("OVERCONFIDENT_SOLID_COMMITMENT", codes)
        self.assertIn("UNBOUNDED_LEAD_BRANCHING", codes)
        self.assertGreaterEqual(audit["summary"]["external_authority_flags"], 1)
        self.assertGreaterEqual(audit["summary"]["internal_self_belief_flags"], 1)

    def test_cli_calibrate_parametric_and_record_zero_trust(self) -> None:
        buf1 = io.StringIO()
        with contextlib.redirect_stdout(buf1):
            rc1 = main(["--json", "calibrate", "--prior", "0.70", "--passed-tests", "1", "--lambda-error", "3.5"])
        self.assertEqual(rc1, 0)
        res1 = json.loads(buf1.getvalue())["result"]
        self.assertEqual(res1["schema"], "uriel.calibration_report.v1")

        buf2 = io.StringIO()
        with contextlib.redirect_stdout(buf2):
            rc2 = main(["--json", "record", "zero-trust", "--folder", str(self.folder)])
        self.assertEqual(rc2, 0)
        res2 = json.loads(buf2.getvalue())["result"]
        self.assertEqual(res2["schema"], "uriel.zero_trust_audit.v1")
        self.assertEqual(res2["status"], "CLEAN")


if __name__ == "__main__":
    unittest.main()
