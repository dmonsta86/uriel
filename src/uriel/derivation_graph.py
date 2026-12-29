"""Multi-route derivation graphs, selective belief revision, and reserve audits.

Models the explicit dependency and derivation structure of a research record or
Uriel project without claiming scientific truth or granting Gate authority:

1. **Multi-route derivation DAG**: represents how claims, conclusions,
   equations, crosschecks, and verdicts depend on upstream sources, datapoints,
   predictions, and intermediate rungs. A derived node may declare multiple
   independent conjunctive routes (``routes: [["a", "b"], ["c", "d"]]``) in
   addition to single-route dependencies.
2. **Oracle-free selective belief revision**: evaluates the exact downstream
   blast radius of withdrawing or invalidating one or more premises under two
   complementary deterministic rules:
   - ``strict`` (exact certification): marks a derived node invalidated only
     when every declared route is present and hits a proven-broken premise
     (zero false invalidations on intact routes);
   - ``surviving`` (surviving-route falsification and rerouting): retains a
     derived node as ``REROUTED`` whenever at least one complete, byte-verified
     independent route survives, and marks it ``INVALIDATED`` when zero
     surviving routes remain.
3. **Topological percolation reserve & minimum-cut analysis**: identifies
   single-point-of-failure premises (minimum cut size 1), computes route
   multiplicity ``R``, and evaluates closed-form two-round percolation
   solvability under premise attrition.
4. **Relational fan-in & Dual-Shield workspace hygiene**: flags single-step
   conjunctive fan-in above the relational-interference ceiling
   (``max_fan_in``, default 10), enforces physical-receipt verification on leaf
   sources/artifacts, surfaces unreferenced or superseded workspace clutter
   (Shield 1), and identifies high-centrality verified hubs (Shield 2).
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple, Union

from . import research_record as rr
from .core import Refusal, canonical_json, load_project, paths_for, sha256_file, sha256_text
from .record_store import SECTIONS, RecordError, canonical, digest, note_body, parse_structured

DERIVATION_GRAPH_SCHEMA = "uriel.derivation_graph.v1"
SELECTIVE_REVISION_SCHEMA = "uriel.selective_revision.v1"
DEFAULT_MAX_FAN_IN = 10
REVISION_POLICIES = ("strict", "surviving", "both")

LEAF_KINDS = frozenset({"source", "prediction", "artifact"})
TERMINAL_KINDS = frozenset({"claim", "conclusion", "verdict"})
DERIVED_KINDS = frozenset({
    "datapoint",
    "result",
    "derivation",
    "crosscheck",
    "record_equation",
    "causal-link",
    "conclusion",
    "verdict",
    "claim",
})


def _clean_routes(raw_routes: Sequence[Sequence[str]], self_key: str) -> List[List[str]]:
    cleaned: List[List[str]] = []
    seen: Set[Tuple[str, ...]] = set()
    for route in raw_routes:
        items: List[str] = []
        for item in route:
            token = str(item).strip()
            if token and token != self_key and token not in items:
                items.append(token)
        if items:
            signature = tuple(items)
            if signature not in seen:
                seen.add(signature)
                cleaned.append(items)
    return cleaned


def validate_declared_routes(raw: Any, *, allow_key_fn: Optional[Any] = None) -> List[List[str]]:
    """Validate an optional ``routes`` field (non-empty list of non-empty string lists)."""
    if not isinstance(raw, list) or not raw:
        raise RecordError("routes must be a non-empty list of derivation routes.")
    normalized: List[List[str]] = []
    seen: Set[Tuple[str, ...]] = set()
    for route in raw:
        if not isinstance(route, list) or not route:
            raise RecordError("Each derivation route must be a non-empty list of record keys.")
        members: List[str] = []
        for item in route:
            if not isinstance(item, str) or not item.strip():
                raise RecordError("Each premise in a derivation route must be a non-empty record key.")
            if allow_key_fn is not None:
                allow_key_fn(item)
            if item in members:
                raise RecordError("Duplicate premise key within a single derivation route: " + item)
            members.append(item)
        sig = tuple(members)
        if sig in seen:
            raise RecordError("Duplicate derivation route declared.")
        seen.add(sig)
        normalized.append(members)
    return normalized


def percolation_solvability(
    unit_loss: float,
    route_multiplicity: int,
    *,
    rule_access: float = 1.0,
    rounds: int = 2,
) -> float:
    """Closed-form multi-route percolation solvability after synchronous recovery rounds.

    For survival rate ``s = 1 - unit_loss``, rule-access factor ``alpha``, and
    ``R`` binary derivation routes per step:
        p_{t+1} = s + (1 - s) * alpha * (1 - (1 - p_t^2)^R)
        solvability = 1 - (1 - p_rounds^2)^R
    """
    if not (0.0 <= unit_loss <= 1.0):
        raise ValueError("unit_loss must lie in [0, 1].")
    if route_multiplicity < 1:
        return 0.0
    if not (0.0 <= rule_access <= 1.0):
        raise ValueError("rule_access must lie in [0, 1].")
    if rounds < 0:
        raise ValueError("rounds must be non-negative.")
    s = 1.0 - float(unit_loss)
    p = s
    r_val = int(route_multiplicity)
    for _ in range(rounds):
        p = s + (1.0 - s) * float(rule_access) * (1.0 - ((1.0 - p * p) ** r_val))
    return max(0.0, min(1.0, 1.0 - ((1.0 - p * p) ** r_val)))


def critical_loss_cliff(
    route_multiplicity: int,
    *,
    threshold: float = 0.50,
    rule_access: float = 1.0,
    rounds: int = 2,
    steps: int = 2000,
) -> float:
    """Return the maximum premise-loss fraction keeping percolation solvability >= threshold."""
    if route_multiplicity < 1:
        return 0.0
    best = 0.0
    for idx in range(steps + 1):
        loss = idx / float(steps)
        if percolation_solvability(loss, route_multiplicity, rule_access=rule_access, rounds=rounds) >= threshold:
            best = loss
        else:
            break
    return round(best, 4)


def _topological_sort(nodes: Mapping[str, Mapping[str, Any]]) -> Tuple[List[str], List[List[str]]]:
    """Return (topological_order, detected_cycles) with parents before dependents."""
    parents_of: Dict[str, Set[str]] = {}
    dependents_of: Dict[str, Set[str]] = {k: set() for k in nodes}
    for node_id, spec in nodes.items():
        pars: Set[str] = set()
        for route in spec.get("routes", []):
            for prem in route:
                if prem in nodes and prem != node_id:
                    pars.add(prem)
                    dependents_of[prem].add(node_id)
        parents_of[node_id] = pars

    in_degree = {k: len(parents_of[k]) for k in nodes}
    ready = sorted(k for k, deg in in_degree.items() if deg == 0)
    order: List[str] = []
    while ready:
        current = ready.pop(0)
        order.append(current)
        for child in sorted(dependents_of[current]):
            in_degree[child] -= 1
            if in_degree[child] == 0:
                ready.append(child)
        ready.sort()

    cycles: List[List[str]] = []
    remaining = sorted(set(nodes) - set(order))
    if remaining:
        visited_global: Set[str] = set()
        for start in remaining:
            if start in visited_global:
                continue
            path: List[str] = []
            on_path: Set[str] = set()

            def dfs(curr: str) -> None:
                visited_global.add(curr)
                path.append(curr)
                on_path.add(curr)
                for par in sorted(parents_of.get(curr, ())):
                    if par not in remaining:
                        continue
                    if par in on_path:
                        idx = path.index(par)
                        cyc = path[idx:] + [par]
                        if cyc not in cycles:
                            cycles.append(cyc)
                    elif par not in visited_global:
                        dfs(par)
                path.pop()
                on_path.remove(curr)

            dfs(start)
        order.extend(remaining)
    return order, cycles


def build_derivation_dag(raw_nodes: Mapping[str, Mapping[str, Any]]) -> Dict[str, Any]:
    """Normalize a mapping of node specifications into an inspectable derivation DAG."""
    nodes: Dict[str, Dict[str, Any]] = {}
    for node_id in sorted(raw_nodes):
        spec = raw_nodes[node_id]
        kind = str(spec.get("kind", "unknown"))
        is_leaf = bool(spec.get("is_leaf", kind in LEAF_KINDS))
        routes = _clean_routes(spec.get("routes", []), node_id)
        nodes[node_id] = {
            "id": node_id,
            "kind": kind,
            "is_leaf": is_leaf,
            "is_terminal": bool(spec.get("is_terminal", kind in TERMINAL_KINDS)),
            "routes": routes,
            "physical_receipt_verified": bool(spec.get("physical_receipt_verified", True)),
            "intrinsic_broken": bool(spec.get("intrinsic_broken", False)),
            "superseded_by": spec.get("superseded_by"),
            "label": str(spec.get("label", "")),
            "tag": str(spec.get("tag", "")),
        }
    order, cycles = _topological_sort(nodes)
    return {"nodes": nodes, "order": order, "cycles": cycles}


def selective_revise_dag(
    dag: Mapping[str, Any],
    withdrawn: Iterable[str],
    *,
    policy: str = "both",
    include_intrinsic_damaged: bool = False,
) -> Dict[str, Any]:
    """Evaluate oracle-free selective belief revision across a normalized derivation DAG."""
    if policy not in REVISION_POLICIES:
        raise ValueError("policy must be one of: " + ", ".join(REVISION_POLICIES))
    nodes: Mapping[str, Mapping[str, Any]] = dag["nodes"]
    order: Sequence[str] = dag["order"]
    cycles: Sequence[Sequence[str]] = dag["cycles"]
    cycle_members = {member for cyc in cycles for member in cyc}

    withdrawn_set = {str(item).strip() for item in withdrawn if str(item).strip()}
    unknown_withdrawn = sorted(withdrawn_set - set(nodes))

    seed_broken = set(withdrawn_set & set(nodes))
    if include_intrinsic_damaged:
        for node_id, spec in nodes.items():
            if spec.get("intrinsic_broken") or not spec.get("physical_receipt_verified", True):
                seed_broken.add(node_id)

    strict_broken: Dict[str, bool] = {}
    strict_status: Dict[str, str] = {}
    surv_broken: Dict[str, bool] = {}
    surv_status: Dict[str, str] = {}
    node_reports: Dict[str, Dict[str, Any]] = {}

    for node_id in order:
        spec = nodes[node_id]
        routes: Sequence[Sequence[str]] = spec["routes"]
        if node_id in cycle_members:
            strict_broken[node_id] = True
            strict_status[node_id] = "CYCLE_INVALID"
            surv_broken[node_id] = True
            surv_status[node_id] = "CYCLE_INVALID"
            node_reports[node_id] = {
                "id": node_id,
                "kind": spec["kind"],
                "strict_status": "CYCLE_INVALID",
                "surviving_status": "CYCLE_INVALID",
                "intact_routes": [],
                "broken_routes": [list(r) for r in routes],
                "missing_premises": [],
            }
            continue

        if node_id in seed_broken:
            reason_code = "WITHDRAWN" if node_id in withdrawn_set else "DAMAGED_RECEIPT_OR_WRONG"
            strict_broken[node_id] = True
            strict_status[node_id] = reason_code
            surv_broken[node_id] = True
            surv_status[node_id] = reason_code
            node_reports[node_id] = {
                "id": node_id,
                "kind": spec["kind"],
                "strict_status": reason_code,
                "surviving_status": reason_code,
                "intact_routes": [],
                "broken_routes": [list(r) for r in routes],
                "missing_premises": [],
            }
            continue

        if spec["is_leaf"] and not routes:
            receipt_ok = bool(spec.get("physical_receipt_verified", True))
            strict_broken[node_id] = False
            strict_status[node_id] = "RETAINED" if receipt_ok else "UNVERIFIED_RECEIPT"
            surv_broken[node_id] = not receipt_ok
            surv_status[node_id] = "RETAINED" if receipt_ok else "UNVERIFIED_RECEIPT"
            node_reports[node_id] = {
                "id": node_id,
                "kind": spec["kind"],
                "strict_status": strict_status[node_id],
                "surviving_status": surv_status[node_id],
                "intact_routes": [],
                "broken_routes": [],
                "missing_premises": [],
            }
            continue

        if not routes:
            strict_broken[node_id] = False
            strict_status[node_id] = "UNGROUNDED"
            surv_broken[node_id] = True
            surv_status[node_id] = "UNGROUNDED"
            node_reports[node_id] = {
                "id": node_id,
                "kind": spec["kind"],
                "strict_status": "UNGROUNDED",
                "surviving_status": "UNGROUNDED",
                "intact_routes": [],
                "broken_routes": [],
                "missing_premises": [],
            }
            continue

        missing_all: Set[str] = set()
        all_routes_complete = True
        every_complete_route_strict_broken = True
        any_route_strict_broken = False

        intact_surv_routes: List[List[str]] = []
        broken_surv_routes: List[List[str]] = []

        for route in routes:
            missing_here = [p for p in route if p not in nodes]
            if missing_here:
                all_routes_complete = False
                missing_all.update(missing_here)
                broken_surv_routes.append(list(route))
                continue

            route_strict_hit = any(strict_broken.get(p, False) for p in route)
            if route_strict_hit:
                any_route_strict_broken = True
            else:
                every_complete_route_strict_broken = False

            route_surv_hit = any(
                surv_broken.get(p, False) or not nodes[p].get("physical_receipt_verified", True)
                for p in route
            )
            if route_surv_hit:
                broken_surv_routes.append(list(route))
            else:
                intact_surv_routes.append(list(route))

        # Policy 1: strict certification (0% false invalidation on intact/uninspected backup routes)
        if all_routes_complete and every_complete_route_strict_broken:
            strict_broken[node_id] = True
            strict_status[node_id] = "INVALIDATED"
        elif any_route_strict_broken and not all_routes_complete:
            strict_broken[node_id] = False
            strict_status[node_id] = "UNVERIFIED_BACKUP"
        else:
            strict_broken[node_id] = False
            strict_status[node_id] = "RETAINED"

        # Policy 2: surviving-route falsification & multi-route rerouting
        if intact_surv_routes:
            surv_broken[node_id] = False
            surv_status[node_id] = "REROUTED" if broken_surv_routes else "RETAINED"
        else:
            surv_broken[node_id] = True
            surv_status[node_id] = "INVALIDATED"

        node_reports[node_id] = {
            "id": node_id,
            "kind": spec["kind"],
            "strict_status": strict_status[node_id],
            "surviving_status": surv_status[node_id],
            "intact_routes": intact_surv_routes,
            "broken_routes": broken_surv_routes,
            "missing_premises": sorted(missing_all),
        }

    strict_invalidated = sorted(
        k for k, v in strict_status.items() if v == "INVALIDATED"
    )
    surv_invalidated = sorted(
        k for k, v in surv_status.items() if v == "INVALIDATED"
    )
    rerouted = sorted(
        k for k, v in surv_status.items() if v == "REROUTED"
    )
    retained = sorted(
        k for k, v in surv_status.items() if v in ("RETAINED", "REROUTED")
    )
    ungrounded = sorted(
        k for k, v in surv_status.items() if v in ("UNGROUNDED", "UNVERIFIED_RECEIPT")
    )

    result: Dict[str, Any] = {
        "schema": SELECTIVE_REVISION_SCHEMA,
        "policy": policy,
        "withdrawn": sorted(withdrawn_set & set(nodes)),
        "unknown_withdrawn": unknown_withdrawn,
        "seed_broken": sorted(seed_broken),
        "summary": {
            "total_nodes": len(nodes),
            "strict_invalidated_count": len(strict_invalidated),
            "surviving_invalidated_count": len(surv_invalidated),
            "rerouted_via_backup_count": len(rerouted),
            "retained_count": len(retained),
            "ungrounded_or_unverified_count": len(ungrounded),
            "cycle_count": len(cycles),
        },
        "strict_invalidated": strict_invalidated,
        "surviving_invalidated": surv_invalidated,
        "rerouted_via_backup": rerouted,
        "retained": retained,
        "ungrounded_or_unverified": ungrounded,
        "nodes": node_reports,
        "boundaries": {
            "oracle_free": True,
            "scientific_truth_decided": False,
            "gate_authority": False,
            "writes": 0,
        },
    }
    result["report_sha256"] = sha256_text(canonical_json(result))
    return result


def _grounded_primary_leaves(dag: Mapping[str, Any]) -> Dict[str, Set[str]]:
    """Compute reachable verified leaf premises for every node in topological order."""
    nodes = dag["nodes"]
    leaves_of: Dict[str, Set[str]] = {}
    for node_id in dag["order"]:
        spec = nodes[node_id]
        if spec["is_leaf"] and not spec["routes"]:
            leaves_of[node_id] = {node_id} if spec.get("physical_receipt_verified", True) else set()
            continue
        acc: Set[str] = set()
        for route in spec["routes"]:
            if all(p in leaves_of and leaves_of[p] for p in route):
                for p in route:
                    acc.update(leaves_of[p])
        leaves_of[node_id] = acc
    return leaves_of


def _ancestors_map(dag: Mapping[str, Any]) -> Dict[str, Set[str]]:
    nodes = dag["nodes"]
    anc: Dict[str, Set[str]] = {}
    for node_id in dag["order"]:
        cur: Set[str] = set()
        for route in nodes[node_id]["routes"]:
            for p in route:
                if p in nodes:
                    cur.add(p)
                    cur.update(anc.get(p, set()))
        anc[node_id] = cur
    return anc


def analyze_dag(
    dag: Mapping[str, Any],
    *,
    max_fan_in: int = DEFAULT_MAX_FAN_IN,
    active_non_graph_keys: Sequence[str] = (),
) -> Dict[str, Any]:
    """Perform topological reserve, minimum-cut, fan-in interference, and Dual-Shield audits."""
    if max_fan_in < 1:
        raise ValueError("max_fan_in must be >= 1.")
    nodes = dag["nodes"]
    cycles = dag["cycles"]
    leaves_of = _grounded_primary_leaves(dag)
    ancestors = _ancestors_map(dag)
    baseline = selective_revise_dag(dag, (), policy="both", include_intrinsic_damaged=True)

    # Reverse dependency counts for Dual-Shield hub centrality & orphan detection
    referenced_by: Dict[str, Set[str]] = {k: set() for k in nodes}
    terminal_dependents: Dict[str, Set[str]] = {k: set() for k in nodes}
    for node_id, spec in nodes.items():
        for route in spec["routes"]:
            for p in route:
                if p in referenced_by:
                    referenced_by[p].add(node_id)
        if spec["is_terminal"] and not spec.get("superseded_by"):
            for anc in ancestors.get(node_id, ()):
                terminal_dependents[anc].add(node_id)

    # Single-premise withdrawal sweep for exact minimum-cut / SPOF identification
    candidate_premises = [
        k for k, spec in nodes.items()
        if not spec.get("superseded_by") and (spec["is_leaf"] or referenced_by[k])
    ]
    initially_intact_terminals = {
        k for k, spec in nodes.items()
        if spec["is_terminal"]
        and not spec.get("superseded_by")
        and baseline["nodes"][k]["surviving_status"] in ("RETAINED", "REROUTED")
    }
    spof_for_terminal: Dict[str, List[str]] = {t: [] for t in sorted(initially_intact_terminals)}
    premise_blast_radius: Dict[str, int] = {}

    for prem in candidate_premises:
        rev = selective_revise_dag(dag, (prem,), policy="surviving", include_intrinsic_damaged=True)
        broken_terms = [
            t for t in initially_intact_terminals
            if t != prem and rev["nodes"][t]["surviving_status"] == "INVALIDATED"
        ]
        premise_blast_radius[prem] = len(broken_terms)
        for t in broken_terms:
            spof_for_terminal[t].append(prem)

    findings: List[Dict[str, Any]] = []

    def add_finding(code: str, severity: str, key_id: str, message: str, action: str) -> None:
        findings.append({
            "code": code,
            "severity": severity,
            "key": key_id,
            "message": message,
            "action": action,
        })

    for cyc in cycles:
        add_finding(
            "DERIVATION_CYCLE",
            "ERROR",
            cyc[0],
            "Circular derivation dependency detected: " + " -> ".join(cyc),
            "Break the cycle so every inference rung depends only on prior independently established premises.",
        )

    high_fan_in_nodes: List[Dict[str, Any]] = []
    unverified_receipt_nodes: List[str] = []
    terminal_reserve: List[Dict[str, Any]] = []

    for node_id in sorted(nodes):
        spec = nodes[node_id]
        if spec.get("superseded_by"):
            continue
        if not spec.get("physical_receipt_verified", True):
            unverified_receipt_nodes.append(node_id)
            add_finding(
                "UNVERIFIED_PHYSICAL_RECEIPT",
                "ERROR",
                node_id,
                "Leaf source or artifact lacks verified byte/hash receipt.",
                "Re-verify or re-import the exact artifact bytes before claiming downstream support.",
            )
        for route in spec["routes"]:
            if len(route) > max_fan_in:
                high_fan_in_nodes.append({"id": node_id, "fan_in": len(route), "ceiling": max_fan_in})
                add_finding(
                    "HIGH_RELATIONAL_FAN_IN",
                    "WARNING",
                    node_id,
                    "Single-step conjunctive fan-in ({0}) exceeds relational-interference ceiling ({1}).".format(
                        len(route), max_fan_in
                    ),
                    "Factorize this step into intermediate verified sub-verdicts or equations.",
                )
                break
            missing = [p for p in route if p not in nodes]
            if missing:
                add_finding(
                    "MISSING_DERIVATION_PREMISE",
                    "ERROR",
                    node_id,
                    "Derivation route references missing record(s): " + ", ".join(missing),
                    "Register the missing premise record or remove the broken reference.",
                )

        if spec["is_terminal"]:
            intact_routes = baseline["nodes"][node_id]["intact_routes"]
            r_eff = len(intact_routes)
            grounded_leaves = sorted(leaves_of.get(node_id, ()))
            spofs = sorted(spof_for_terminal.get(node_id, ()))
            if r_eff == 0 or not grounded_leaves:
                min_cut = 0
                resilience_class = "UNGROUNDED"
                add_finding(
                    "TERMINAL_CLAIM_UNGROUNDED",
                    "WARNING",
                    node_id,
                    "Terminal claim/conclusion has no complete byte-verified derivation chain to a grounded leaf.",
                    "Link at least one verified primary source, datapoint, or result chain.",
                )
            elif spofs:
                min_cut = 1
                resilience_class = "SINGLE_ROUTE_FRAGILE"
            else:
                min_cut = max(2, min(r_eff, len(grounded_leaves)))
                resilience_class = "MULTI_ROUTE_RESILIENT"

            terminal_reserve.append({
                "id": node_id,
                "kind": spec["kind"],
                "intact_route_multiplicity": r_eff,
                "grounded_leaf_count": len(grounded_leaves),
                "minimum_cut_size": min_cut,
                "single_points_of_failure": spofs,
                "resilience_class": resilience_class,
                "percolation_50pct_cliff_pct": round(100.0 * critical_loss_cliff(max(1, r_eff)) if min_cut > 0 else 0.0, 2),
                "solvability_at_50pct_loss_pct": round(
                    100.0 * percolation_solvability(0.50, r_eff) if min_cut > 0 else 0.0, 2
                ),
            })

    # Dual-Shield Hygiene:
    # Shield 1 (Plaque/clutter prevention): superseded, unverified, or orphaned non-terminal nodes
    shield1_plaque: List[Dict[str, Any]] = []
    for node_id in sorted(nodes):
        spec = nodes[node_id]
        if spec.get("superseded_by"):
            shield1_plaque.append({
                "id": node_id,
                "kind": spec["kind"],
                "reason": "superseded_by:" + str(spec["superseded_by"]),
            })
        elif not spec.get("physical_receipt_verified", True):
            shield1_plaque.append({
                "id": node_id,
                "kind": spec["kind"],
                "reason": "unverified_physical_receipt",
            })
        elif not spec["is_terminal"] and not referenced_by[node_id] and node_id not in active_non_graph_keys:
            shield1_plaque.append({
                "id": node_id,
                "kind": spec["kind"],
                "reason": "orphaned_intermediate_or_source",
            })

    # Shield 2 (Protected high-value structural hubs): verified nodes supporting >= 2 terminals or acting as SPOFs
    all_spofs = {p for spofs in spof_for_terminal.values() for p in spofs}
    shield2_hubs: List[Dict[str, Any]] = []
    for node_id in sorted(nodes):
        spec = nodes[node_id]
        if spec.get("superseded_by") or not spec.get("physical_receipt_verified", True):
            continue
        dep_terms = sorted(terminal_dependents[node_id])
        blast = premise_blast_radius.get(node_id, 0)
        if len(dep_terms) >= 2 or node_id in all_spofs:
            shield2_hubs.append({
                "id": node_id,
                "kind": spec["kind"],
                "dependent_terminals": dep_terms,
                "single_point_blast_radius": blast,
                "is_critical_cut_node": node_id in all_spofs,
            })

    multi_route_count = sum(1 for row in terminal_reserve if row["resilience_class"] == "MULTI_ROUTE_RESILIENT")
    fragile_count = sum(1 for row in terminal_reserve if row["resilience_class"] == "SINGLE_ROUTE_FRAGILE")
    ungrounded_count = sum(1 for row in terminal_reserve if row["resilience_class"] == "UNGROUNDED")

    percolation_reference = {
        "R=1": {
            "critical_50pct_loss_cliff_pct": round(100.0 * critical_loss_cliff(1), 2),
            "solvability_at_50pct_loss_pct": round(100.0 * percolation_solvability(0.50, 1), 2),
        },
        "R=2": {
            "critical_50pct_loss_cliff_pct": round(100.0 * critical_loss_cliff(2), 2),
            "solvability_at_50pct_loss_pct": round(100.0 * percolation_solvability(0.50, 2), 2),
        },
        "R=3": {
            "critical_50pct_loss_cliff_pct": round(100.0 * critical_loss_cliff(3), 2),
            "solvability_at_50pct_loss_pct": round(100.0 * percolation_solvability(0.50, 3), 2),
        },
    }

    report: Dict[str, Any] = {
        "schema": DERIVATION_GRAPH_SCHEMA,
        "status": "ACTION_REQUIRED" if any(f["severity"] == "ERROR" for f in findings) else (
            "REVIEW_RECOMMENDED" if findings else "CLEAN"
        ),
        "summary": {
            "total_nodes": len(nodes),
            "leaf_count": sum(1 for s in nodes.values() if s["is_leaf"]),
            "terminal_count": len(terminal_reserve),
            "multi_route_resilient_terminals": multi_route_count,
            "single_route_fragile_terminals": fragile_count,
            "ungrounded_terminals": ungrounded_count,
            "cycle_count": len(cycles),
            "high_fan_in_count": len(high_fan_in_nodes),
            "unverified_receipt_count": len(unverified_receipt_nodes),
            "shield1_plaque_candidate_count": len(shield1_plaque),
            "shield2_protected_hub_count": len(shield2_hubs),
            "max_fan_in_ceiling": max_fan_in,
        },
        "terminal_reserve": terminal_reserve,
        "dual_shield_hygiene": {
            "shield1_plaque_candidates": shield1_plaque,
            "shield2_protected_hubs": shield2_hubs,
        },
        "percolation_reference": percolation_reference,
        "findings": findings,
        "boundaries": {
            "advisory_only": True,
            "scientific_truth_decided": False,
            "gate_authority": False,
            "publication_authority": False,
            "writes": 0,
        },
    }
    report["report_sha256"] = sha256_text(canonical_json(report))
    return report


def extract_record_dag(store: Any) -> Tuple[Dict[str, Any], Set[str]]:
    """Extract a normalized derivation DAG from a Research Record store (Folder or Trilium)."""
    notes = store.list()
    rows = rr.records(store, notes=notes)

    superseded_by: Dict[str, str] = {}
    eq_by_id: Dict[str, str] = {}
    for identity, row in rows.items():
        if row.get("kind") == "verdict" and isinstance(row.get("supersedes"), str):
            if rr.valid_result(row) and row.get("verdict") in ("solid", "wrong", "conditional"):
                superseded_by[row["supersedes"]] = identity
        if row.get("kind") == "record_equation" and isinstance(row.get("id"), str):
            eq_by_id[row["id"]] = identity
            if isinstance(row.get("previous_version"), str):
                prev_key = "eq-" + digest(row["previous_version"])[:32]
                if prev_key in rows:
                    superseded_by[prev_key] = identity

    # Track non-graph references (e.g. open issues, leads, tasks) so active inputs are not marked orphan plaque
    referenced_outside: Set[str] = set()
    for row in rows.values():
        kind = row.get("kind")
        if kind == "issue":
            for ref in row.get("evidence_path", []):
                if isinstance(ref, str):
                    referenced_outside.add(ref)
        elif kind == "prediction" and isinstance(row.get("control_source"), str):
            referenced_outside.add(row["control_source"])
        elif kind == "task":
            for ref in row.get("inputs", []):
                if isinstance(ref, str):
                    referenced_outside.add(ref)

    raw_nodes: Dict[str, Dict[str, Any]] = {}
    for identity, row in sorted(rows.items()):
        kind = str(row.get("kind", ""))
        if kind in ("lead", "task", "decision", "gap", "ruled-out", "checklist", "issue", "issue-event",
                    "actor", "stage", "stage-actor", "layout", "coordination", "lane", "lane-note", "lane-merge",
                    "verbatim"):
            continue

        if kind == "source":
            receipt_ok = False
            try:
                raw_bytes = (
                    store.read_attachment(identity, row["attachment"])
                    if row.get("attachment")
                    else row.get("original_text")
                )
                receipt_ok = raw_bytes is not None and digest(raw_bytes) == row.get("sha256")
            except (OSError, RecordError, KeyError, TypeError):
                receipt_ok = False
            raw_nodes[identity] = {
                "kind": "source",
                "is_leaf": True,
                "is_terminal": False,
                "routes": [],
                "physical_receipt_verified": receipt_ok,
                "superseded_by": superseded_by.get(identity),
            }
        elif kind == "source-alias":
            src = str(row.get("source", ""))
            raw_nodes[identity] = {
                "kind": "source-alias",
                "is_leaf": False,
                "is_terminal": False,
                "routes": [[src]] if src else [],
                "physical_receipt_verified": True,
                "superseded_by": superseded_by.get(identity),
            }
        elif kind == "prediction":
            ctrl = str(row.get("control_source", ""))
            raw_nodes[identity] = {
                "kind": "prediction",
                "is_leaf": not bool(ctrl),
                "is_terminal": False,
                "routes": [[ctrl]] if ctrl else [],
                "physical_receipt_verified": rr.valid_prediction(row),
                "superseded_by": superseded_by.get(identity),
            }
        elif kind == "datapoint":
            prem = [str(row["source"])] if row.get("source") else []
            if isinstance(row.get("result"), str) and row["result"]:
                prem.append(row["result"])
            raw_nodes[identity] = {
                "kind": "datapoint",
                "is_leaf": False,
                "is_terminal": False,
                "routes": [prem] if prem else [],
                "physical_receipt_verified": rr.valid_result(row),
                "tag": str(row.get("tag", "")),
                "superseded_by": superseded_by.get(identity),
            }
        elif kind == "result":
            prem = [str(row["source"])] if row.get("source") else []
            if row.get("prediction") and not row.get("exploratory"):
                prem.append(str(row["prediction"]))
            raw_nodes[identity] = {
                "kind": "result",
                "is_leaf": False,
                "is_terminal": False,
                "routes": [prem] if prem else [],
                "physical_receipt_verified": rr.valid_result(row),
                "superseded_by": superseded_by.get(identity),
            }
        elif kind == "derivation":
            prem = []
            if isinstance(row.get("code_source"), str):
                prem.append(row["code_source"])
            for inp in row.get("inputs", []):
                if isinstance(inp, str) and inp not in prem:
                    prem.append(inp)
            raw_nodes[identity] = {
                "kind": "derivation",
                "is_leaf": False,
                "is_terminal": False,
                "routes": [prem] if prem else [],
                "physical_receipt_verified": rr.valid_result(row),
                "superseded_by": superseded_by.get(identity),
            }
        elif kind == "crosscheck":
            # Independent derivations compared in a crosscheck form disjunctive routes when they agree
            derivs = [str(d) for d in row.get("derivations", []) if isinstance(d, str)]
            outcome = str(row.get("outcome", row.get("comparison", ""))).casefold()
            disjunctive = [[d] for d in derivs] if ("disagree" not in outcome and len(derivs) >= 2) else ([derivs] if derivs else [])
            raw_nodes[identity] = {
                "kind": "crosscheck",
                "is_leaf": False,
                "is_terminal": False,
                "routes": disjunctive,
                "physical_receipt_verified": rr.valid_result(row),
                "superseded_by": superseded_by.get(identity),
            }
        elif kind == "record_equation":
            tests = [
                str(t["record"])
                for t in row.get("tests", [])
                if isinstance(t, Mapping) and isinstance(t.get("record"), str)
            ]
            # Multiple independent test records on an active equation provide alternative verification routes
            eq_routes = [[t] for t in tests] if tests else []
            raw_nodes[identity] = {
                "kind": "record_equation",
                "is_leaf": False,
                "is_terminal": False,
                "routes": eq_routes,
                "physical_receipt_verified": row.get("record_sha256") == digest(
                    canonical({k: v for k, v in row.items() if k != "record_sha256"})
                ),
                "intrinsic_broken": row.get("status") == "retired" and identity not in superseded_by,
                "superseded_by": superseded_by.get(identity),
            }
        elif kind == "causal-link":
            ev: List[str] = []
            for direction in ("forward", "reverse"):
                block = row.get(direction)
                if isinstance(block, Mapping):
                    for item in block.get("evidence", []):
                        if isinstance(item, str) and item not in ev:
                            ev.append(item)
            raw_nodes[identity] = {
                "kind": "causal-link",
                "is_leaf": False,
                "is_terminal": True,
                "routes": [ev] if ev else [],
                "physical_receipt_verified": rr.valid_result(row),
                "superseded_by": superseded_by.get(identity),
            }
        elif kind == "conclusion":
            res_key = str(row.get("result", "")) if row.get("result") else ""
            raw_nodes[identity] = {
                "kind": "conclusion",
                "is_leaf": False,
                "is_terminal": True,
                "routes": [[res_key]] if res_key else [],
                "physical_receipt_verified": rr.valid_result(row),
                "superseded_by": superseded_by.get(identity),
            }
        elif kind == "verdict":
            eq_keys = [eq_by_id[eid] for eid in row.get("equations", []) if eid in eq_by_id]
            if isinstance(row.get("routes"), list) and row["routes"]:
                v_routes = [
                    list(dict.fromkeys([*route, *eq_keys]))
                    for route in row["routes"]
                    if isinstance(route, list) and route
                ]
            else:
                conj = list(dict.fromkeys([
                    *(str(x) for x in row.get("depends_on", []) if isinstance(x, str)),
                    *(str(x) for x in row.get("basis", []) if isinstance(x, str)),
                    *eq_keys,
                ]))
                v_routes = [conj] if conj else []
            raw_nodes[identity] = {
                "kind": "verdict",
                "is_leaf": False,
                "is_terminal": True,
                "routes": v_routes,
                "physical_receipt_verified": rr.valid_result(row),
                "intrinsic_broken": row.get("verdict") == "wrong",
                "superseded_by": superseded_by.get(identity),
            }
        elif kind == "claim":
            if isinstance(row.get("routes"), list) and row["routes"]:
                c_routes = [list(r) for r in row["routes"] if isinstance(r, list) and r]
            else:
                ev_list = [str(x) for x in row.get("evidence", []) if isinstance(x, str)]
                c_routes = [ev_list] if ev_list else []
            raw_nodes[identity] = {
                "kind": "claim",
                "is_leaf": False,
                "is_terminal": True,
                "routes": c_routes,
                "physical_receipt_verified": True,
                "label": str(row.get("label", "")),
                "tag": str(row.get("tag", "")),
                "superseded_by": superseded_by.get(identity),
            }

    return build_derivation_dag(raw_nodes), referenced_outside


def analyze_record_graph(store: Any, *, max_fan_in: int = DEFAULT_MAX_FAN_IN) -> Dict[str, Any]:
    """Analyze the derivation DAG of a Research Record store."""
    dag, referenced_outside = extract_record_dag(store)
    return analyze_dag(dag, max_fan_in=max_fan_in, active_non_graph_keys=sorted(referenced_outside))


def selective_revise_record(
    store: Any,
    withdrawn: Iterable[str],
    *,
    policy: str = "both",
    include_intrinsic_damaged: bool = False,
) -> Dict[str, Any]:
    """Run oracle-free selective belief revision on a Research Record store."""
    dag, _ = extract_record_dag(store)
    return selective_revise_dag(
        dag,
        withdrawn,
        policy=policy,
        include_intrinsic_damaged=include_intrinsic_damaged,
    )


def extract_project_dag(root: Union[str, Path]) -> Dict[str, Any]:
    """Extract a normalized derivation DAG from an initialized Uriel project (uriel.project.json)."""
    paths = paths_for(root)
    project = load_project(paths.root)
    raw_nodes: Dict[str, Dict[str, Any]] = {}

    for ev in project.get("evidence", []) if isinstance(project.get("evidence"), list) else []:
        if not isinstance(ev, Mapping) or not ev.get("id"):
            continue
        ev_id = str(ev["id"])
        rel = str(ev.get("artifact_path", ""))
        receipt_ok = False
        if rel:
            candidate = paths.root / rel
            if candidate.is_file() and not candidate.is_symlink():
                expected_sha = str(ev.get("sha256", ""))
                receipt_ok = (not expected_sha) or (sha256_file(candidate) == expected_sha)
        raw_nodes[ev_id] = {
            "kind": "artifact",
            "is_leaf": True,
            "is_terminal": False,
            "routes": [],
            "physical_receipt_verified": receipt_ok,
        }

    for claim in project.get("claims", []) if isinstance(project.get("claims"), list) else []:
        if not isinstance(claim, Mapping) or not claim.get("id"):
            continue
        cid = str(claim["id"])
        if isinstance(claim.get("routes"), list) and claim["routes"]:
            c_routes = [list(r) for r in claim["routes"] if isinstance(r, list) and r]
        else:
            ev_ids = [str(x) for x in claim.get("evidence_ids", []) if isinstance(x, str)]
            # Distinct primary evidence artifacts on a claim act as parallel corroborating routes
            # only when explicitly declared via routes; default is conjunctive evidence floor.
            c_routes = [ev_ids] if ev_ids else []
        raw_nodes[cid] = {
            "kind": "claim",
            "is_leaf": False,
            "is_terminal": True,
            "routes": c_routes,
            "physical_receipt_verified": True,
        }

    return build_derivation_dag(raw_nodes)


def analyze_project_graph(root: Union[str, Path], *, max_fan_in: int = DEFAULT_MAX_FAN_IN) -> Dict[str, Any]:
    """Analyze the derivation graph of an initialized Uriel project."""
    dag = extract_project_dag(root)
    report = analyze_dag(dag, max_fan_in=max_fan_in)
    paths = paths_for(root)
    project = load_project(paths.root)
    report["project_id"] = project["project_id"]
    report["project_sha256"] = sha256_file(paths.project)
    report.pop("report_sha256", None)
    report["report_sha256"] = sha256_text(canonical_json(report))
    return report


__all__ = [
    "DEFAULT_MAX_FAN_IN",
    "DERIVATION_GRAPH_SCHEMA",
    "REVISION_POLICIES",
    "SELECTIVE_REVISION_SCHEMA",
    "analyze_dag",
    "analyze_project_graph",
    "analyze_record_graph",
    "build_derivation_dag",
    "critical_loss_cliff",
    "extract_project_dag",
    "extract_record_dag",
    "percolation_solvability",
    "selective_revise_dag",
    "selective_revise_record",
    "validate_declared_routes",
]
