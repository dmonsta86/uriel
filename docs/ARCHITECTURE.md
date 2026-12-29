# Architecture

## Research record architecture

The shared record API separates the Markdown folder and Trilium ETAPI transport from deterministic workflow operations. The authoritative record is a tree of notes; no second database or model service is required. The CLI uses create-only typed records, revision expectations, stable labels and conflict notes. See [Research records](RESEARCH_RECORD.md) for the protocol and ETAPI concurrency boundary. Legacy integrity and publication tools remain optional.


## Recommendation: one repository, two distributions

Uriel should not be split into an “offline project” and an “AI project.” That creates policy drift, duplicate bugs, and confusing certificates. The best structure is one repository with one trust core and two distributions:

1. an installable Python package and `uriel` CLI;
2. a portable `uriel.pyz` archive built from the same source and tests.

Optional adapters sit outside the deterministic trust boundary. This gives a poor or offline user the same audit semantics as a well-funded team.

## Why Python

Python 3.9+ is the best fit for this version because its standard library already provides:

- cross-platform filesystem and subprocess APIs;
- SHA-256 and secure random identifiers;
- atomic replace primitives;
- JSON, SQLite, ZIP, argument parsing, and unit testing;
- readable source that researchers can inspect and modify;
- a one-file zipapp distribution.

A Rust rewrite could eventually reduce startup/runtime variability and produce native binaries, but it would raise contribution and build barriers today. A browser/Electron app would increase dependencies and obscure the core. The current engine therefore stays in one language with zero runtime packages.

## Trust boundary

```text
TRUSTED / DETERMINISTIC
  core.py       confinement, hashing, atomic state, ledger, receipts
  research_verbatim.py  isolated consent, exact entries, drift, user controls
  data_contracts.py  local Evidence Ingress contracts and no-write planning
  data_ingress.py  immutable managed raw intake and receipt verification
  data_desk.py  bounded parsing, structural profiles, generations, reconciliation
  scholarly_acquisition.py  disabled local-mock policy, quarantine, offline verify
  forge_engine.py  immutable workflow snapshots, transitions, lineage and ref verification
  datapoints.py   exact datapoint extraction from hashed artifacts, sanity and relations
  stat_check.py   deterministic recomputation of reported statistics
  prose_lint.py   fixed-pattern manuscript lint (assistant residue, filler, overreach)
  plan_lock.py    content-addressed, ledger-ordered analysis-plan locks
  paper_builder.py  manuscript directory checks, deterministic build and receipt
  research_protocol.py  read-only seven-stage next-action driver (`uriel next`)
  derivation_graph.py  multi-route derivation DAGs, minimum-cut reserve and selective revision
  calibration.py  asymmetric-loss commitment calibration and symmetric zero-trust audits
  schema.py     structural and reference validation
  audit.py      declared-policy evaluation
  blessing.py   content-addressed package and verifier
  qr.py         deterministic QR encoding

OPTIONAL / UNTRUSTED INPUT
  prompts.py    bounded export
  adapters.py   bounded external-agent process invocation
  reviews.py    contract validation and content binding
  humans        source interpretation, methods, ethics, judgment
  providers     search/model output, never self-authenticating
```

An imported review can add findings or candidate locators. Its existence cannot pass a Gate. It must match the current source and project hashes, and its proposed evidence must still be registered and independently inspected.

Nonpublic prompt export is an allowlisted metadata/count projection; it never
copies the full manifest and then tries to redact a list of known fields. Prompt
and review output are each hard-capped at 128 KiB. The optional `assist` adapter
requires explicit acknowledgement and project-policy approval, passes the
validated model selector, uses no shell, starts from an isolated temporary
directory, and minimizes inherited environment variables. These are
accident-reduction controls, not an OS sandbox or a network firewall.

## State layout

```text
project/
  uriel.project.json
  sources/
  artifacts/
  paper/
    paper.json
    sections/*.md
    datapoints.json
    references.json
    build/            generated; excluded from the source inventory
  .uriel/
    plan-locks/<lock-sha256>.json
    config.json
    ledger.jsonl
    REMINDERS.md
    manifests/
    receipts/
    audits/
    blessings/
    prompts/
    reviews/
    review-inbox/
    capability-requests/
    research-verbatim/
      user-<sha256>/
        project-<sha256>/
          consent.json
          ledger.json
    data/
      plans/<plan-sha256>.json
      raw/sha256/<prefix>/<content-sha256>
      records/raw/<record-sha256>.json
      receipts/import/<plan-sha256>.json
      generations/<generation-id>/
        records.jsonl
        profile.json
        manifest.json
      reconciliations/<record-sha256>.json
      deltas/<delta-sha256>.jsonl
      indexes/<generation-id>.sqlite
    acquisition/
      records/<kind>/<record-sha256>.json
      plans/<record-sha256>.json
      quarantine/sha256/<prefix>/<content-sha256>
      receipts/<record-sha256>.json
    readiness/
      sortspec-<record-sha256>.json
      receipt-<record-sha256>.json
      CURRENT.json
    forge/
      runs/<run-id>/
        <revision>-<record-sha256>.json
    index/files.sqlite
```

The `.uriel/data/` store is created only by an explicit managed import. Raw
bytes are addressed by their SHA-256, and the import receipt is published last
as the authority marker. An interrupted operation may leave verified,
content-addressed recovery bytes, but it cannot leave an authoritative partial
receipt. Managed intake does not grant Data Readiness or Gate 0 authority.

Data Desk generation identity binds the parser version and explicit format
decision, stable column identities, raw-artifact records, record multiset hash,
source-order hash, the complete ordered parent set, a reconciliation-operation
binding, and any explicit user-confirmed unit or semantic annotation. Records
and profiles are written first; the generation manifest is published last. A
verifier recomputes canonical records and exact records-file bytes, reparses
each sealed leaf artifact under its archived budget, verifies parent lineages,
checks the complete raw-artifact union, and recomputes reconciliation deltas.
Reconciliation appends left records followed by right records and never
resolves a contradiction by deleting either side.

Generation-bound Gate 0 uses content-addressed v2 SortSpecs and readiness
receipts. `CURRENT.json` is an atomically replaceable, itself hash-bound selector
for the one active generation/SortSpec/receipt tuple. Gate 0, strict gates, the
independent verifier, and Blessing issuance recompute that exact tuple; no v2
authority path selects by modification time. Historical receipts remain
immutable evidence but are not active authority.

Release evidence exercises plan, import, inspect, diff, reconcile, deep
generation verification, readiness, bounded redacted burst construction, and
strict Gate 0 recheck through a freshly installed wheel. The tracked Data Desk
benchmark receipt binds one deterministic 10,000-row synthetic fixture to the
exact measured implementation. It records observations, not a throughput,
capacity, latency-SLA, hardware, or real-data guarantee.

`.uriel/` is derived, local state and is ignored by default. Publish selected Blessing packages or audit exports deliberately; do not commit secrets or raw restricted data.

## Research Verbatim Ledger boundary

Research Verbatim Ledger state is lazy, local, and isolated by SHA-256 keys
derived from a caller-supplied user scope and the current project ID. The raw
user reference is not stored. A missing consent file means OFF; a missing
ledger file means zero entries. Offers persist only non-content preference
metadata to prevent repeat prompts and never create an entry.

Consent, each exact entry, and the aggregate ledger carry independently
recomputed hashes. Content-bearing reads and content-preserving mutations
verify their selected records first. Revocation never needs to load exact
entries, and whole-ledger removal validates exact path and closed membership
so damaged content cannot prevent privacy cleanup. Exact text is UTF-8 with no
Unicode, whitespace, or line-ending normalization. Advisory summaries remain
separate and cannot replace exact text. The project-wide provenance event
chain is not used for entry metadata, because that would expose identifiers
across user scopes and make complete removal misleading.

The user-facing CLI and Python facade share one implementation. Drift review is
a non-persistent lexical comparison with conservative ambiguity; it grants no
Gate, evidence, publication, or Blessing authority and edits no source. Export
is explicit and project-confined. Whole-ledger removal is non-recursive and
refuses unknown members before removing consent or exact text.

`uriel paper review` is a read-only composition above this boundary. It reads
one bounded candidate, an optional exact baseline, current project/source
identity, declared claims/evidence, novelty-search fields, and—only when a user
scope is supplied—the isolated ledger. Omitting individual entry IDs selects
all captured baselines in that scope. Its review token binds those observations
and the change-confirmation state. It creates no state, includes no exact
verbatim text in its output, and cannot authorize or perform a canonical
manuscript mutation. A future applying consumer must rebind the exact report
and require explicit user confirmation for material changes.

## Scholarly acquisition firewall boundary

ADR 0013 freezes a separate scholarly-acquisition trust boundary. The shipped
R2.1 path is disabled by default and accepts only a fixed test-only registry,
bounded structured query fields, an exact injected `LocalMockTransport`, and
one regular-file fixture beneath that same project's `sources/` directory. It imports no DNS, socket, HTTP,
browser, subprocess, proxy, credential, cookie, JavaScript, or decompression
facility. The request is represented as validated components rather than a
free-form URL.

The mock transcript exercises host, simulated global-address pinning, status,
header, content-type, length, compression, timeout, retry, concurrency, disk,
and cumulative-byte policy. This proves deterministic policy behavior, not
that a future live network worker is isolated. Response bytes are kept opaque,
written to a content-addressed quarantine, rehashed, and referenced by a
receipt published last. A separate verifier reopens every bound record and the
raw bytes without invoking the transport. No acquisition record grants Data
Readiness, Gate, publication, Blessing, or Earned Wings authority. Moving
quarantined bytes into Data Desk remains a separate explicit Evidence Ingress
decision.

## Operational Forge boundary

ADR 0012 freezes additive `uriel.forge_run.v1` and
`uriel.forge_sanitized_export.v1` contracts. ADR 0014 implements the
experimental local run/state/verifier slice; ADR 0015 adds the bounded
forward-path and sanitized-projection slice. A
private run is one immutable coordination snapshot with nested mission,
requirements, lineage event, work packages, indexes, and component hashes.
Existing project, generation, readiness, audit, gate, gap, decision,
publication, packet, verifier, and Blessing records remain authoritative and
appear only as typed, hashed references.

Snapshots use `.uriel/forge/runs/<run-id>/<revision>-<record-sha256>.json`,
which remains ignored local state. There is no mutable latest pointer; each
command consumes and returns an exact content-addressed path. The verifier
rechecks strict bounded JSON, canonical record/component hashes, project
binding, complete lineage and transitions, BLOCKED resume stage, reference
bytes and paths, work-package graph/status relations, closure indexes, and
typed soft-gate deferrals. Changed bindings require an explicit `STALE` or
`SUPERSEDED` terminal record.

`uriel forge continue` loads that exact verified source without transitioning
it. A closed request binds operator-reported established/refuted/unknown/useful
statements, seven blocker challenge cells, one to three candidate actions, and
required inputs. The engine derives only structural blocker status and a
transparent qualitative ordinal over 12 disclosed dimensions. Continuations
are create-only content-addressed records beneath
`.uriel/forge/continuations/`; there is no mutable latest pointer. The
independent verifier recomputes the request binding, blocker result, score,
stable ties, next prompt, packet digest, source lineage, and live references.

Raw snapshots and continuations are never portable exports. `uriel forge export`
creates a fresh two-file directory containing a closed manifest and a
generated public summary. Only salted aliases and structural metadata for
non-private references are projected; no source file or evidence body is
copied. `verify-export` requires the exact source, regenerates the expected
summary, rechecks hashes and aliases, and rejects links, extra files, and
membership changes. Neither path grants gate, publication, verifier, Blessing,
or Earned Wings authority.

The Forge surfaces still provide no model adapter, GUI, network path,
automatic semantic judge, or automatic broad milestone closure.

## Research protocol and Paper Builder boundary

`uriel next` composes existing deterministic checks read-only: the Gate 1-3
functions over an in-memory source manifest, plan-lock status from the verified
ledger, the Paper Builder check, the recorded audit pointer, and the build
receipt. It writes nothing unless `--prompt` names a create-only file.

The manuscript lives in `paper/`, inside the source inventory, so audits and
receipts bind the exact manuscript bytes. `paper/build/` matches the existing
`build` ignore rule and is derived output. A datapoint binds artifact path,
SHA-256, locator, declared value, and exact source token. Verification re-reads
the bytes, rejects artifacts outside the source inventory or inside `paper/`,
and re-extracts the token before any value is rendered. Builds refuse on
blockers, and the receipt binds every section, registry, artifact, held cited
source, and output digest. `paper verify-build` re-renders and compares.

Plan locks are create-only records under `.uriel/plan-locks/`, each named by its
own content hash and referenced by a `plan.locked` ledger event that carries the
record's file digest. Ledger sequence, not wall-clock time, decides whether a
lock preceded the first passing run.

## Determinism and content binding

- Canonical JSON sorts keys and uses stable separators.
- Data contract records bind their body with `record_sha256`; nested resource
  budgets carry their own independently recomputable binding.
- A no-write import plan exposes a logical label, media, size, and content hash
  while keeping the selected absolute source path private and ephemeral.
- Structural generations preserve exact records and source order separately;
  reordering therefore changes `order_sha256` even when the multiset hash is
  unchanged.
- Data Desk v2 manifests bind the exact canonical records-file hash and byte
  length. The derived SQLite metadata repeats that binding and is checked by a
  bounded row stream rather than treated as authority.
- Published Data Desk v1 schemas remain available as their original contracts;
  stronger records use new v2 IDs instead of silently tightening v1.
- The active readiness selector hash participates in the full project binding;
  switching between existing receipts therefore invalidates dependent strict
  decisions and verifier receipts without deleting history.
- Units and semantic types are empty by default and enter a generation only as
  explicit `USER_CONFIRMED` annotations. Lexical candidates never become
  semantic authority.
- Source records are sorted by case-folded project-relative path.
- Every record contains path, SHA-256, size, and media type.
- The source manifest has a digest over all records and a root-binding digest.
- Workload receipts bind command, source-before/source-after, stdout, stderr, status, and platform.
- Ledger events hash the previous event and their canonical body.
- An audit binds source manifest, source record set, project manifest, policy version, profile, and Gate results.
- A Blessing binds the passing submission audit, relevant receipts/reviews, certificate payload, and exact package membership.

## Fail-closed semantics

Expected integrity failures raise `Refusal` with a stable code and exactly three repair options. Unexpected failures return CLI status `3`. Audit blockers return status `2`; a pass returns `0`.

## Extension strategy

`paper_preflight.py` is an additive read-only manuscript production surface.
Its pure analyzer consumes bounded extracted text; its CLI wrapper adds exact
project confinement and manuscript hashes. It never fetches literature, edits
manuscripts, infers authorship or grants existing gate/publication authority.
Optional document renderers and live metadata tools remain outside this core.
See [Manuscript preflight](PAPER_PREFLIGHT.md).

Discipline-specific logic should be implemented as:

- additional schema profiles;
- reporting-guideline checklists;
- import/export adapters;
- test fixtures that demonstrate both expected detection and acceptable non-detection.

Extensions must not weaken the base Three Gates or silently convert warnings into passes.
