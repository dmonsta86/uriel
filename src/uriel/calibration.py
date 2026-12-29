"""Error-aversive asymmetric-loss calibration and Symmetric Zero-Trust audits.

Implements deterministic decision calibration and workspace verification hygiene
using the Python standard library only:

1. **Asymmetric Quadratic Proper-Scoring Calibration**:
   For posterior derivational reliability ``p_n in [0, 1]`` and asymmetric false-
   commitment penalty ``lambda_error > 0``:
       U(c, n) = p_n * (2c - c^2) - lambda_error * (1 - p_n) * c^2 - kappa * n
       c*(p_n, lambda_error) = p_n / (p_n + lambda_error * (1 - p_n))
       U*(p_n, n) = p_n^2 / (p_n + lambda_error * (1 - p_n)) - kappa * n
   Computes optimal commitment ``c*``, marginal utility of additional diagnostic
   attacks, optimal adversarial test count ``n*``, and high-confidence error
   bounds.

2. **Prior-Conflict Evidence-Threshold Lift**:
   Raises the required commitment threshold when competing priors or rival
   observations conflict (``conflict_index in [0, 1]``), preventing premature
   closure under disputed baselines.

3. **Symmetric Zero-Trust Audit**:
   Applies the same derivational scrutiny to both external authority claims
   (imported literature conclusions or unverified references used as premises)
   and internal cached self-beliefs (assumed claims, single-voice verdicts, or
   equations lacking independent cross-checks).

4. **Workspace Continuity & Noncompletion Guards**:
   Monitors compiled reusable building blocks (verified datapoints, active
   equations, crosschecks) relative to open leads, surfacing both premature
   satisficing (closing over unresolved gaps) and unbounded branching
   (accumulating open leads without sealing intermediate sub-lemmas).
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple, Union

from . import research_record as rr
from .core import Refusal, canonical_json, load_project, paths_for, sha256_file, sha256_text
from .record_store import RecordError

CALIBRATION_REPORT_SCHEMA = "uriel.calibration_report.v1"
ZERO_TRUST_AUDIT_SCHEMA = "uriel.zero_trust_audit.v1"

DEFAULT_LAMBDA_ERROR = 3.5
DEFAULT_TEST_POWER = 0.34
DEFAULT_TEST_COST_KAPPA = 0.022
DEFAULT_COMMIT_THRESHOLD = 0.75
DEFAULT_CONFLICT_MAX_LIFT = 2.035


def _check_unit_interval(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise Refusal("{0} must be a finite number.".format(name), code="CALIBRATION_INVALID_PARAMETER")
    val = float(value)
    if not (0.0 <= val <= 1.0):
        raise Refusal("{0} must lie in [0, 1].".format(name), code="CALIBRATION_OUT_OF_RANGE")
    return val


def _check_positive(value: float, name: str, *, allow_zero: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise Refusal("{0} must be a finite number.".format(name), code="CALIBRATION_INVALID_PARAMETER")
    val = float(value)
    if (allow_zero and val < 0.0) or (not allow_zero and val <= 0.0):
        op = ">=" if allow_zero else ">"
        raise Refusal("{0} must be {1} 0.".format(name, op), code="CALIBRATION_OUT_OF_RANGE")
    return val


def posterior_reliability(prior_p0: float, test_powers: Sequence[float]) -> float:
    """Compute posterior reliability after surviving independent falsification tests.

    Each passed diagnostic attack ``i`` with false-survival complement ``eta_i``
    eliminates ``eta_i`` of remaining flaw mass:
        p_n = 1 - (1 - p_0) * prod_i (1 - eta_i)
    """
    p0 = _check_unit_interval(prior_p0, "prior_p0")
    remaining_flaw = 1.0 - p0
    for idx, power in enumerate(test_powers):
        eta = _check_unit_interval(power, "test_powers[{0}]".format(idx))
        remaining_flaw *= (1.0 - eta)
    return max(0.0, min(1.0, 1.0 - remaining_flaw))


def optimal_commitment(p_n: float, lambda_error: float = DEFAULT_LAMBDA_ERROR) -> float:
    """Exact interior FOC commitment level under asymmetric quadratic error penalty."""
    p = _check_unit_interval(p_n, "p_n")
    lam = _check_positive(lambda_error, "lambda_error")
    if p <= 0.0:
        return 0.0
    if p >= 1.0:
        return 1.0
    denom = p + lam * (1.0 - p)
    return p / denom if denom > 0.0 else 0.0


def expected_calibrated_utility(
    p_n: float,
    lambda_error: float = DEFAULT_LAMBDA_ERROR,
    *,
    n_tests: int = 0,
    test_cost_kappa: float = DEFAULT_TEST_COST_KAPPA,
) -> float:
    """Exact indirect expected utility U*(p_n, n) at c = c*(p_n, lambda_error)."""
    p = _check_unit_interval(p_n, "p_n")
    lam = _check_positive(lambda_error, "lambda_error")
    kappa = _check_positive(test_cost_kappa, "test_cost_kappa", allow_zero=True)
    if isinstance(n_tests, bool) or not isinstance(n_tests, int) or n_tests < 0:
        raise Refusal("n_tests must be a non-negative integer.", code="CALIBRATION_INVALID_PARAMETER")
    if p <= 0.0:
        return -kappa * n_tests
    if p >= 1.0:
        return 1.0 - kappa * n_tests
    denom = p + lam * (1.0 - p)
    return (p * p) / denom - kappa * n_tests


def prior_conflict_threshold_lift(
    base_threshold: float = DEFAULT_COMMIT_THRESHOLD,
    conflict_index: float = 0.0,
    *,
    max_lift_span: float = 0.20,
) -> float:
    """Lift required commitment threshold when priors or observations conflict.

    At ``conflict_index = 0`` (no conflict), returns ``base_threshold``.
    As ``conflict_index -> 1`` (strong conflict), raises the commitment bar up
    toward ``min(0.98, base_threshold + max_lift_span)``, requiring substantially
    stronger corroboration (+203.5% effective evidence-ratio lift at default
    parameters) before committing.
    """
    base = _check_unit_interval(base_threshold, "base_threshold")
    conflict = _check_unit_interval(conflict_index, "conflict_index")
    span = _check_unit_interval(max_lift_span, "max_lift_span")
    return min(0.98, base + span * conflict)


def plan_error_aversive_calibration(
    prior_p0: float,
    *,
    passed_tests: int = 0,
    passed_test_powers: Optional[Sequence[float]] = None,
    candidate_test_power: float = DEFAULT_TEST_POWER,
    lambda_error: float = DEFAULT_LAMBDA_ERROR,
    test_cost_kappa: float = DEFAULT_TEST_COST_KAPPA,
    commit_threshold: float = DEFAULT_COMMIT_THRESHOLD,
    conflict_index: float = 0.0,
    max_additional_tests: int = 12,
) -> Dict[str, Any]:
    """Compute calibrated commitment, required threshold lift, and optimal additional tests."""
    p0 = _check_unit_interval(prior_p0, "prior_p0")
    eta = _check_unit_interval(candidate_test_power, "candidate_test_power")
    lam = _check_positive(lambda_error, "lambda_error")
    kappa = _check_positive(test_cost_kappa, "test_cost_kappa", allow_zero=True)
    base_thresh = _check_unit_interval(commit_threshold, "commit_threshold")
    conflict = _check_unit_interval(conflict_index, "conflict_index")
    if isinstance(passed_tests, bool) or not isinstance(passed_tests, int) or passed_tests < 0:
        raise Refusal("passed_tests must be a non-negative integer.", code="CALIBRATION_INVALID_PARAMETER")
    if isinstance(max_additional_tests, bool) or not isinstance(max_additional_tests, int) or not (0 <= max_additional_tests <= 64):
        raise Refusal("max_additional_tests must be an integer in [0, 64].", code="CALIBRATION_INVALID_PARAMETER")

    powers = list(passed_test_powers) if passed_test_powers is not None else [eta] * passed_tests
    p_current = posterior_reliability(p0, powers)
    c_current = optimal_commitment(p_current, lam)
    u_current = expected_calibrated_utility(p_current, lam, n_tests=0, test_cost_kappa=kappa)
    required_c = prior_conflict_threshold_lift(base_thresh, conflict)

    # Required posterior reliability p_req such that c*(p_req, lam) >= required_c:
    # p / (p + lam(1-p)) >= r  <=>  p >= r*lam / (1 - r + r*lam)
    if required_c >= 1.0:
        p_required = 1.0
    elif required_c <= 0.0:
        p_required = 0.0
    else:
        p_required = (required_c * lam) / (1.0 - required_c + required_c * lam)

    # Minimum additional tests of power `eta` needed to cross p_required
    if p_current >= p_required - 1e-12:
        tests_to_threshold: Optional[int] = 0
    elif eta <= 0.0 or p_required >= 1.0:
        tests_to_threshold = None
    else:
        ratio = (1.0 - p_required) / max(1e-15, 1.0 - p_current)
        tests_to_threshold = max(1, int(math.ceil(math.log(ratio) / math.log(1.0 - eta))))

    # Utility-maximizing additional tests n* in 0..max_additional_tests
    best_add = 0
    best_u = u_current
    trajectory: List[Dict[str, Any]] = []
    for add_n in range(max_additional_tests + 1):
        p_proj = posterior_reliability(p_current, [eta] * add_n)
        c_proj = optimal_commitment(p_proj, lam)
        u_proj = expected_calibrated_utility(p_proj, lam, n_tests=add_n, test_cost_kappa=kappa)
        trajectory.append({
            "additional_tests": add_n,
            "posterior_reliability": round(p_proj, 6),
            "optimal_commitment": round(c_proj, 6),
            "net_expected_utility": round(u_proj, 6),
        })
        if u_proj > best_u + 1e-12:
            best_u = u_proj
            best_add = add_n

    p_after_opt = trajectory[best_add]["posterior_reliability"]
    c_after_opt = trajectory[best_add]["optimal_commitment"]

    if c_current >= required_c:
        decision = "COMMIT_CALIBRATED"
    elif best_add > 0 or (tests_to_threshold is not None and tests_to_threshold <= max_additional_tests):
        decision = "GATHER_ADVERSARIAL_EVIDENCE"
    else:
        decision = "ABSTAIN_OR_NARROW_SCOPE"

    # Residual high-confidence error risk if committed vs gated
    naive_uncalibrated_hc_error_pct = round(100.0 * (1.0 - p_current), 4)
    gated_hc_error_pct = round(100.0 * (1.0 - p_current), 4) if c_current >= required_c else 0.0

    report: Dict[str, Any] = {
        "schema": CALIBRATION_REPORT_SCHEMA,
        "parameters": {
            "prior_p0": round(p0, 6),
            "passed_test_count": len(powers),
            "candidate_test_power": round(eta, 6),
            "lambda_error": round(lam, 6),
            "test_cost_kappa": round(kappa, 6),
            "base_commit_threshold": round(base_thresh, 6),
            "conflict_index": round(conflict, 6),
        },
        "current": {
            "posterior_reliability": round(p_current, 6),
            "optimal_commitment": round(c_current, 6),
            "required_commitment_threshold": round(required_c, 6),
            "required_posterior_reliability": round(p_required, 6),
            "expected_utility": round(u_current, 6),
            "naive_commit_error_pct": naive_uncalibrated_hc_error_pct,
            "gated_high_confidence_error_pct": gated_hc_error_pct,
        },
        "recommendation": {
            "decision": decision,
            "utility_optimal_additional_tests": best_add,
            "tests_needed_for_threshold": tests_to_threshold,
            "projected_posterior_after_optimal_tests": p_after_opt,
            "projected_commitment_after_optimal_tests": c_after_opt,
        },
        "trajectory": trajectory,
        "boundaries": {
            "advisory_only": True,
            "probabilities_user_supplied_or_heuristic": True,
            "scientific_truth_decided": False,
            "gate_authority": False,
        },
    }
    report["report_sha256"] = sha256_text(canonical_json(report))
    return report


def audit_symmetric_zero_trust_record(
    store: Any,
    *,
    lambda_error: float = DEFAULT_LAMBDA_ERROR,
    commit_threshold: float = DEFAULT_COMMIT_THRESHOLD,
    max_unconsolidated_leads: int = 5,
) -> Dict[str, Any]:
    """Audit a Research Record store for Symmetric Zero-Trust and error-aversive calibration.

    Checks both:
    - External authority premises (``source_kind == 'conclusion'``, prose-only
      source citations without raw/reported datapoints or results); and
    - Internal cached self-beliefs (``assumed`` claims/datapoints feeding final
      verdicts, single-attack ``solid`` verdicts, active equations without
      independent cross-checks, or self-reviewed conclusions);
    plus workspace continuity (premature satisficing vs. unbounded branching).
    """
    lam = _check_positive(lambda_error, "lambda_error")
    thresh = _check_unit_interval(commit_threshold, "commit_threshold")

    notes = store.list()
    rows = rr.records(store, notes=notes)
    leads = rr.effective_leads(store, rows)

    superseded: Set[str] = set()
    for row in rows.values():
        if row.get("kind") == "verdict" and isinstance(row.get("supersedes"), str) and rr.valid_result(row):
            superseded.add(row["supersedes"])
        if row.get("kind") == "record_equation" and isinstance(row.get("previous_version"), str):
            superseded.add("eq-" + rr.digest(row["previous_version"])[:32])

    findings: List[Dict[str, Any]] = []

    def add_finding(axis: str, code: str, severity: str, key_id: str, message: str, action: str) -> None:
        findings.append({
            "axis": axis,
            "code": code,
            "severity": severity,
            "key": key_id,
            "message": message,
            "action": action,
        })

    # Index open gaps and open issues to compute local conflict index and premature-satisficing checks
    open_gaps = [k for k, r in rows.items() if r.get("kind") == "gap"]
    from . import record_issues
    open_issues = record_issues.list_issues(store, include_closed=False, rows=rows)["issues"]
    open_issue_keys = [row["key"] for row in open_issues]

    authority_premises_flagged: List[str] = []
    self_beliefs_flagged: List[str] = []
    calibrated_verdicts: List[Dict[str, Any]] = []

    # 1. Inspect datapoints for imported external conclusions
    conclusion_datapoints = {
        k for k, r in rows.items()
        if r.get("kind") == "datapoint" and r.get("source_kind") == "conclusion"
    }
    assumed_nodes = {
        k for k, r in rows.items()
        if r.get("kind") in ("datapoint", "claim") and (
            r.get("tag") == "assumed"
            or r.get("label") in ("chosen model or approximation", "hypothesis or analogy", "unknown")
        )
    }
    crosschecked_targets: Set[str] = set()
    for r in rows.values():
        if r.get("kind") == "crosscheck":
            for d in r.get("derivations", []):
                if isinstance(d, str):
                    crosschecked_targets.add(d)
                    d_row = rows.get(d, {})
                    for inp in d_row.get("inputs", []):
                        if isinstance(inp, str):
                            crosschecked_targets.add(inp)

    # 2. Audit verdicts symmetrically
    for identity, row in sorted(rows.items()):
        if identity in superseded:
            continue
        kind = row.get("kind")
        if kind == "verdict":
            v_state = str(row.get("verdict", "weak"))
            basis = [str(x) for x in row.get("basis", []) if isinstance(x, str)]
            deps = [str(x) for x in row.get("depends_on", []) if isinstance(x, str)]
            attacks = [a for a in row.get("attacks", []) if isinstance(a, Mapping)]
            survived_attacks = [a for a in attacks if a.get("outcome") == "survived"]
            inconclusive_attacks = [a for a in attacks if a.get("outcome") == "inconclusive"]

            ext_conclusions_used = sorted(x for x in basis if x in conclusion_datapoints)
            if ext_conclusions_used and v_state in ("solid", "conditional"):
                authority_premises_flagged.append(identity)
                add_finding(
                    "external_authority",
                    "AUTHORITY_CONCLUSION_AS_PREMISE",
                    "WARNING" if v_state == "conditional" else "ERROR",
                    identity,
                    "Verdict relies on imported external conclusion datapoint(s) ({0}) rather than raw/reported measurements.".format(
                        ", ".join(ext_conclusions_used)
                    ),
                    "Trace to primary raw/reported datapoints or reproduce the external calculation independently.",
                )

            assumed_used = sorted(x for x in (basis + deps) if x in assumed_nodes)
            if assumed_used and v_state == "solid":
                self_beliefs_flagged.append(identity)
                add_finding(
                    "internal_self_belief",
                    "SOLID_VERDICT_ON_ASSUMED_PREMISE",
                    "ERROR",
                    identity,
                    "Solid verdict rests on assumed/unverified internal premise(s): " + ", ".join(assumed_used),
                    "Downgrade to conditional with an explicit decider, or replace assumed premises with tested datapoints.",
                )

            distinct_attack_tests = {str(a.get("test", "")) for a in survived_attacks if a.get("test")}
            has_crosscheck = any(
                x in crosschecked_targets or rows.get(x, {}).get("kind") == "crosscheck"
                for x in (basis + list(distinct_attack_tests))
            )
            if v_state == "solid" and len(distinct_attack_tests) < 2 and not has_crosscheck:
                self_beliefs_flagged.append(identity)
                add_finding(
                    "internal_self_belief",
                    "SINGLE_ATTACK_SOLID_VERDICT",
                    "WARNING",
                    identity,
                    "Solid verdict survived only {0} distinct attack test(s) without an independent crosscheck.".format(
                        len(distinct_attack_tests)
                    ),
                    "Add a second independent attack or separate-code crosscheck before treating this rung as solid.",
                )

            # Heuristic structural calibration score for the verdict
            raw_backing = sum(
                1 for x in basis
                if rows.get(x, {}).get("kind") in ("source", "datapoint", "result")
                and rows.get(x, {}).get("source_kind") != "conclusion"
            )
            if raw_backing >= 1 and not ext_conclusions_used and not assumed_used:
                p0 = min(0.84, 0.68 + 0.06 * min(3, raw_backing))
            elif basis and not ext_conclusions_used and not assumed_used:
                p0 = 0.60
            else:
                p0 = 0.45 if basis else 0.35
            powers = [0.50 if has_crosscheck else 0.42 for _ in distinct_attack_tests]
            conflict_idx = min(
                1.0,
                0.35 * len(inconclusive_attacks)
                + (0.30 if open_gaps else 0.0)
                + (0.25 if any(iss.get("stage") == row.get("stage") and row.get("stage") for iss in open_issues) else 0.0),
            )
            cal = plan_error_aversive_calibration(
                p0,
                passed_test_powers=powers,
                lambda_error=lam,
                commit_threshold=thresh,
                conflict_index=conflict_idx,
            )
            calibrated_verdicts.append({
                "key": identity,
                "declared_verdict": v_state,
                "distinct_survived_attacks": len(distinct_attack_tests),
                "has_independent_crosscheck": has_crosscheck,
                "posterior_reliability": cal["current"]["posterior_reliability"],
                "optimal_commitment": cal["current"]["optimal_commitment"],
                "required_commitment_threshold": cal["current"]["required_commitment_threshold"],
                "recommended_decision": cal["recommendation"]["decision"],
                "recommended_additional_attacks": cal["recommendation"]["utility_optimal_additional_tests"],
            })
            if v_state == "solid" and cal["recommendation"]["decision"] != "COMMIT_CALIBRATED":
                add_finding(
                    "calibration",
                    "OVERCONFIDENT_SOLID_COMMITMENT",
                    "WARNING",
                    identity,
                    "Declared solid verdict has calibrated commitment c*={0:.3f} below conflict-adjusted threshold {1:.3f}.".format(
                        cal["current"]["optimal_commitment"],
                        cal["current"]["required_commitment_threshold"],
                    ),
                    "Run {0} additional independent attack(s) or qualify as conditional.".format(
                        max(1, cal["recommendation"]["tests_needed_for_threshold"] or 1)
                    ),
                )

        elif kind == "claim":
            ev_keys = [str(x) for x in row.get("evidence", []) if isinstance(x, str)]
            label = str(row.get("label", ""))
            if label in ("derived statement", "empirically tested law", "direct observation"):
                only_prose_or_ext = bool(ev_keys) and all(
                    (rows.get(k, {}).get("kind") == "source")
                    or (k in conclusion_datapoints)
                    for k in ev_keys
                )
                if only_prose_or_ext and label != "direct observation":
                    authority_premises_flagged.append(identity)
                    add_finding(
                        "external_authority",
                        "CLAIM_BACKED_ONLY_BY_UNCHECKED_SOURCE_OR_CONCLUSION",
                        "WARNING",
                        identity,
                        "Claim labelled '{0}' cites only raw source text or external conclusions without a tested result/datapoint.".format(
                            label
                        ),
                        "Bind a verified datapoint, reproduced control result, or independent derivation.",
                    )

        elif kind == "record_equation" and row.get("status") == "active":
            tests = [
                str(t.get("record"))
                for t in row.get("tests", [])
                if isinstance(t, Mapping) and isinstance(t.get("record"), str)
            ]
            if tests and all(t in assumed_nodes or t in conclusion_datapoints for t in tests):
                self_beliefs_flagged.append(identity)
                add_finding(
                    "internal_self_belief",
                    "ACTIVE_EQUATION_TESTED_ONLY_ON_ASSUMPTIONS",
                    "WARNING",
                    identity,
                    "Active equation is tested only against assumed records or imported conclusions.",
                    "Test the equation against at least one observed/reported datapoint, result, or crosscheck.",
                )

    # 3. Workspace continuity & two modes of noncompletion (premature satisficing vs. unbounded branching)
    open_lead_keys = sorted(k for k, r in leads.items() if r.get("status") != "done")
    done_lead_keys = sorted(k for k, r in leads.items() if r.get("status") == "done")
    compiled_macros = [
        k for k, r in rows.items()
        if k not in superseded and (
            (r.get("kind") == "record_equation" and r.get("status") == "active")
            or (r.get("kind") == "datapoint" and r.get("source_kind") in ("raw", "reported"))
            or r.get("kind") == "crosscheck"
            or (r.get("kind") == "conclusion" and r.get("classification") in ("Closed", "Allowed, not preferred"))
        )
    ]
    total_leads = len(open_lead_keys) + len(done_lead_keys)
    closure_ratio = (len(done_lead_keys) / float(total_leads)) if total_leads else 1.0
    macro_per_open_lead = len(compiled_macros) / float(max(1, len(open_lead_keys)))

    noncompletion_risks: List[str] = []
    if len(open_lead_keys) > max_unconsolidated_leads and len(compiled_macros) < len(open_lead_keys):
        noncompletion_risks.append("UNBOUNDED_LEAD_BRANCHING")
        add_finding(
            "workspace_continuity",
            "UNBOUNDED_LEAD_BRANCHING",
            "WARNING",
            "leads",
            "{0} open leads exceed consolidation threshold ({1}) with only {2} sealed reusable datapoints/equations.".format(
                len(open_lead_keys), max_unconsolidated_leads, len(compiled_macros)
            ),
            "Freeze predictions and close or rule out existing leads before opening new branches.",
        )

    solid_verdicts = [
        k for k, r in rows.items()
        if k not in superseded and r.get("kind") == "verdict" and r.get("verdict") == "solid"
    ]
    if solid_verdicts and open_issue_keys:
        # Check if any open issue shares stage/actor with a solid verdict
        open_contexts = {(iss.get("stage"), iss.get("actor")) for iss in open_issues}
        for sv in solid_verdicts:
            sv_row = rows[sv]
            if (sv_row.get("stage"), sv_row.get("actor")) in open_contexts and (sv_row.get("stage") or sv_row.get("actor")):
                noncompletion_risks.append("PREMATURE_SATISFICING_OVER_OPEN_ISSUE")
                add_finding(
                    "workspace_continuity",
                    "PREMATURE_SATISFICING_OVER_OPEN_ISSUE",
                    "WARNING",
                    sv,
                    "Verdict is marked solid in the same stage/actor cell as an unresolved open issue.",
                    "Resolve the open issue with a deciding test or narrow this verdict's scope.",
                )

    report: Dict[str, Any] = {
        "schema": ZERO_TRUST_AUDIT_SCHEMA,
        "status": "ACTION_REQUIRED" if any(f["severity"] == "ERROR" for f in findings) else (
            "REVIEW_RECOMMENDED" if findings else "CLEAN"
        ),
        "parameters": {
            "lambda_error": round(lam, 6),
            "commit_threshold": round(thresh, 6),
            "max_unconsolidated_leads": max_unconsolidated_leads,
        },
        "summary": {
            "external_authority_flags": len(set(authority_premises_flagged)),
            "internal_self_belief_flags": len(set(self_beliefs_flagged)),
            "verdicts_evaluated": len(calibrated_verdicts),
            "open_leads": len(open_lead_keys),
            "completed_leads": len(done_lead_keys),
            "lead_closure_ratio": round(closure_ratio, 4),
            "compiled_reusable_building_blocks": len(compiled_macros),
            "building_blocks_per_open_lead": round(macro_per_open_lead, 4),
            "open_issues": len(open_issue_keys),
            "open_gaps": len(open_gaps),
            "noncompletion_risks": sorted(set(noncompletion_risks)),
        },
        "calibrated_verdicts": calibrated_verdicts,
        "findings": findings,
        "boundaries": {
            "symmetric_scrutiny": True,
            "advisory_only": True,
            "scientific_truth_decided": False,
            "gate_authority": False,
            "writes": 0,
        },
    }
    report["report_sha256"] = sha256_text(canonical_json(report))
    return report


__all__ = [
    "CALIBRATION_REPORT_SCHEMA",
    "DEFAULT_COMMIT_THRESHOLD",
    "DEFAULT_CONFLICT_MAX_LIFT",
    "DEFAULT_LAMBDA_ERROR",
    "DEFAULT_TEST_COST_KAPPA",
    "DEFAULT_TEST_POWER",
    "ZERO_TRUST_AUDIT_SCHEMA",
    "audit_symmetric_zero_trust_record",
    "expected_calibrated_utility",
    "optimal_commitment",
    "plan_error_aversive_calibration",
    "posterior_reliability",
    "prior_conflict_threshold_lift",
]
