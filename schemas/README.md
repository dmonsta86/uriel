# JSON Schemas

These editor-facing Draft 2020-12 schemas mirror the files packaged under `uriel.schemas`. Runtime validation intentionally uses the Python standard library and does not require a JSON Schema library.

Forge contracts include:

- `uriel.forge_run.v1`: immutable run/state snapshots;
- `uriel.forge_deferral.v1`: typed soft-gate deferrals;
- `uriel.forge_continuation.v1`: evidence-bound forward-path packets;
- `uriel.forge_public_summary.v1`: generated metadata-only summaries; and
- `uriel.forge_sanitized_export.v1`: closed sanitized-export manifests.

The forward request is a bounded operation envelope documented in
[`docs/FORGE_FORWARD.md`](../docs/FORGE_FORWARD.md); its normalized canonical
digest is embedded in the durable continuation record.

Research Verbatim Ledger contracts include:

- uriel.research_verbatim_consent.v1: explicit mode and offer-preference state;
- uriel.research_verbatim_entry.v1: exact text, provenance, isolation, links,
  optional separate summary, and integrity hashes;
- uriel.research_verbatim_ledger.v1: one aggregate isolated store;
- uriel.research_verbatim_export.v1: an explicit exact-wording export; and
- uriel.research_verbatim_drift_review.v1: non-persistent advisory drift output.
- uriel.paper_review.v1: a read-only, hash-bound manuscript review that combines
  consented verbatim fidelity, declared claim/evidence coverage, bounded
  closest-prior-work coverage, and an explicit material-change confirmation
  state without rewriting or granting scientific authority.

Research protocol and Paper Builder contracts include:

- `uriel.paper.v1`: the manuscript manifest (title, article type, ordered
  sections with kinds and number policies, word limits);
- `uriel.datapoints.v1`: reported numbers bound to artifact digests, exact
  locators, declared values, sanity kinds, GRIM inputs, and relations;
- `uriel.references.v1`: cited works with verification status and optional
  held, hash-bound source copies;
- `uriel.paper_check.v1`: a read-only check report with levelled, located
  findings and exactly three repairs each;
- `uriel.paper_build.v1`: a build receipt binding every input, artifact, held
  source, and output digest;
- `uriel.plan_lock.v1`: a content-addressed analysis-plan lock; and
- `uriel.next_step.v1`: the read-only seven-stage protocol state with one next
  action.

Research-method contracts extend the existing note tree:

- `uriel.record_layout.v1`: timeline, actor, and stage/actor records;
- `uriel.record_equation.v1`: reusable equation versions with words, formula,
  units, tests, compatibility, and uses;
- `uriel.record-datapoint.v1`: observed, inferred, or assumed datapoints with
  provenance, processing, and scoped null results;
- `uriel.record-causal-link.v1`: both causal directions and loop-deciding experiments;
- `uriel.record-verdict.v1`: scoped judgments, attacks, dependencies, and explicit corrections;
- `uriel.record-issue.v1`: the original open issue and its deciding work;
- `uriel.record-issue-event.v1`: retained closure and reopening events;
- `uriel.record-coordination.v1` and `uriel.record-lane.v1`: an optional
  coordinator, equal voices, and independent namespaces;
- `uriel.record-derivation.v1` and `uriel.record-crosscheck.v1`: separately
  recorded code/results and their later comparison; and
- `uriel.lane-patch.v1`, `uriel.record-lane-note.v1`, and
  `uriel.record-lane-merge.v1`: reviewable additions and their application receipt;
- `uriel.derivation_graph.v1` and `uriel.selective_revision.v1`: multi-route
  derivation DAG reserve, single-point-of-failure cuts, fan-in ceilings,
  workspace hygiene, and oracle-free selective belief revision; and
- `uriel.calibration_report.v1` and `uriel.zero_trust_audit.v1`: asymmetric-loss
  commitment calibration and symmetric scrutiny of imported conclusions and
  internal assumptions.

See [Research records](../docs/RESEARCH_RECORD.md) for input fields and
commands. Schemas assist editors; runtime checks also validate current
references, immutable versions, and issue history. Neither establishes
scientific correctness.
