# Research records

The research record is a beta Markdown workflow and an experimental Trilium ETAPI workflow. Choose one authoritative project tree. The same commands work in both backends. No model service is required, and local use requires no network. ETAPI reference: https://docs.triliumnotes.org/user-guide/advanced-usage/etapi.

## Start

Save the author's question as UTF-8, including any meaningful punctuation and line breaks. Use `uriel record init --folder research-record --project my-project --question-file question.txt --mode evidence-neutral`. The question is stored verbatim and hashed. The project mode is immutable within that record; use a separate project key for a distinct exploratory branch. Existing consented Research Verbatim Ledger entries can be copied using `uriel record import-verbatim --root legacy-project --user USER --folder research-record --confirm`. This is an explicit copy, not automatic capture or consent.

For Trilium, set the environment variables `URIEL_ETAPI_TOKEN` (secret) and optionally `URIEL_TRILIUM_URL` (server URL). Use `uriel trilium connect --url http://127.0.0.1:37740` to test the connection. All live commands need a stable `--project` key; initialize under the chosen `--parent` ID. Non-loopback HTTP and redirects are refused. HTTPS is required for a remote server. Notes use stable IDs and project/key labels; editable Markdown content is stored in code notes.

The nine sections are Question, Current picture, Leads, Conclusions register, Ruled out, Gaps and tensions, Decisions and direction history, Sources and data, and Manuscript. Structured records are Markdown notes containing JSON. The Current picture and Manuscript are coherent prose, not an accumulating transcript.

## Material and edits

- `uriel record import file.md file.csv file.pdf --folder research-record --plan import.json` previews suggested placement, reason, path, and hash. Review or change the section and reason in the plan. `uriel record import --folder research-record --plan import.json --confirm` reads the same bytes again and creates canonical records. PDF bytes are attachments; other supported UTF-8 files are preserved verbatim. Repeated exact-byte imports do not duplicate records.
- `uriel record read current --folder research-record` prints the content and expected revision. Save its output (or use `uriel --json record read current ...`); pass that JSON to `uriel record rewrite current --folder research-record --file revised.md --expected expected.json`. Superseded local prose is preserved in history. A stale revision, rename, or move preserves the existing note and creates a conflict note.
- Trilium does not provide an atomic conditional content PUT in its documented ETAPI. By default, a matching revision produces a proposal note under Decisions, with the previous and proposed text. Review and apply it in place in Trilium. If the operator has ensured an exclusive edit window (no other editor), `--exclusive-write` permits compare-before-write and a server revision backup; it is not a guarantee against a concurrent non-cooperative editor. Folder writes likewise use a cooperative lock, not a lock on external editors.
- `uriel record verify --folder research-record --save-baseline baseline.json` records current note hashes, paths/parents and revision expectations. Later `uriel record verify --folder research-record --baseline baseline.json` reports drift; intentional changes are still drift until reviewed. `uriel record export record.zip --folder research-record` creates a private export. `uriel record import-zip record.zip --folder other-record --confirm` restores stable keys; an existing differing note is preserved as a conflict. Exports contain research content. Never commit them to a public repository.

Use the equivalent `trilium` subcommand with `--url` and `--project` for live operations. The top-level checklist, summary and duplicate-search commands accept those location flags directly.

## Record fields

`uriel record add KEY --file record.json --folder research-record` creates structured records. A lead needs `kind: "lead"`, `idea`, `status` (idea, queued, waiting on data, done; running derives from assignment), `owner`, and optional `aliases`. A claim uses `kind: "claim"`, `statement`, `evidence` (record keys) and exactly one `label`:

| Label | Required detail |
|---|---|
| direct observation | instrument, uncertainty |
| derived statement | theorem, premises |
| empirically tested law | tested_range |
| chosen model or approximation | assumptions |
| hypothesis or analogy | hypothesis |
| unknown | reason |

The existing causal/associational claim-class checks remain independent of these epistemic labels. A decision needs `verbatim`, `tried`, `workarounds`, `result`. A gap needs `counter_evidence`, `unaddressed`, `tension`, `discriminating_test`. A ruled-out entry needs a `conclusion` key classified Closed and `why`.

Use `freeze KEY --file ...` with lead, hypothesis, control_source (source key), control_result, effect_size, effect_derivation, unit and acceptance_criteria. Frozen records are hashed and timestamped. Use `assign LEAD --file ...` with owner, question, inputs, prediction, deliverable, verification, duplicate_review, reused, changes, missing, and checklist (the complete mid-before receipt key); a deterministic create-only task key prevents two initial assignments to the same lead.

Use `result KEY --file ...` with lead, source, result, unit, mode, observed_at (UTC timestamp), null (boolean), effect_estimate, sensitivity, sensitivity_basis, prediction, control_reproduced, control_evidence, acceptance_met, acceptance_evidence and an audit mapping. Assigned tasks also require the matching owner and verification fields. Each audit entry contains a boolean `pass` and an evidence/reason string:

- statistic_response
- right_observable
- resolution_smoothing
- selection_dust_calibration
- shared_calibration
- equations_units_signs
- covariance

Predicted size must exceed sensitivity in the same units, with a recorded control and acceptance evidence. Missing or late predictions are exploratory. The tool cannot know when a person first saw data; timestamps are a record, not independent proof of preregistration. A null without the required evidence remains Untested (underpowered or undetermined) or Upper limit only when an explicit upper_limit and limit_scope are recorded. A non-null can be Allowed, not preferred; it is not automatically confirmed.

Use `conclude KEY --file ...` with lead, result, classification, logical_steps, alternatives, workarounds, would_change, thoroughness, reviewer, mode, coincidence and multi_factor (both booleans). If coincidence is true, record condition_reached, local_state_change, consequence, recurrence. If multi_factor is true, include single_factor_baselines, add_one, leave_one_out, combined_result, combined_null. The deterministic audit decides the class, not the prose. A conclusion without a result may only be Untested or Not yet built. A task owner cannot be its own reviewer.

## Checklists

Run `uriel checklist start`, `uriel checklist mid-before`, `uriel checklist mid-after`, and `uriel checklist pre-submission` against the same record. For mid-before supply --lead and --prediction; for mid-after supply --lead, --result and --prior (the corresponding mid-before receipt key). Each returns and stores a receipt with missing items, stable keys and locations. Use `--attestations confirmations.json` for checks requiring human or independent review; the file maps the exact displayed check name to `{"confirmed": true, "by": "reviewer", "evidence": "specific record or artifact"}`. Resolve a conflict by reviewing both versions, applying an agreed change, and adding a decision record with conflict (the conflict key), resolution, reviewer and the normal decision fields. The checklist blocks on unresolved conflicts. A receipt reports only completeness of the defined fields. It does not prove evidence authenticity, source interpretation, mathematical validity, manuscript coverage, authorship or venue acceptance. Manuscript preflight is a deterministic advisory text scan; review figures and sources separately.

Use `uriel check-before-push "idea or alias"` before starting a lead and `uriel summary --for-successors` for a grouped register and active leads. Lexical search is not semantic equivalence or proof of absence.

## Worked example

Run `python examples/research_record.py demo-record` in a clean directory. It uses synthetic measurements of a simple linear relation, with a known zero-offset control and a frozen five-unit shift prediction. It records the synthetic source, tests the predicted offset with a one-unit sensitivity, audits the null, registers a Closed conclusion for that synthetic case, and finds the same lead via an alias. It makes no claim about real-world experimental validation.

## Research method

[METHOD.md](METHOD.md) explains the method with a synthetic instrument example.
The optional records below live in this same tree. They do not create a second
database or replace the frozen-prediction, negative-result, claim-label, or
verbatim-ledger checks above. Their verdicts record scientific judgments;
their checks establish only the declared structure and bindings.

### Timeline, actors, and equation handbook

Create UTF-8 JSON files containing arrays of stable IDs or objects with `id`,
`title`, and optional `description`. For example, `stages.json` may contain
`["baseline", "offset-test", "gain-test"]` and `actors.json` may contain
`["input", "instrument", "reference"]`. Order the stages in the intended
timeline order. IDs use lowercase letters, digits, and hyphens.

```sh
uriel record layout --folder research-record --stages stages.json --actors actors.json
uriel record where instrument --folder research-record
uriel record where offset-test --folder research-record
```

The layout creates a stage note and an actor note for each stage. `where`
reports matching stages or actors and their linked records, including equation
uses. Use the same commands with `--url` and `--project` for Trilium. Existing
author prose is preserved; additions remain separate notes.

Save an equation as JSON. This draft records the instrument example without
claiming that it has been tested:

```json
{
  "id": "instrument.response.v1",
  "status": "draft",
  "statement": "Output equals gain times input plus a fixed offset.",
  "equation": "y = g * x + b",
  "variables": {
    "x": {"meaning": "input", "unit": "V"},
    "y": {"meaning": "output", "unit": "V"},
    "g": {"meaning": "gain", "unit": "1"},
    "b": {"meaning": "fixed offset", "unit": "V"}
  },
  "tests": [],
  "compatibility": ["Synthetic instrument under constant calibration"],
  "uses": [{"stage": "offset-test", "actor": "instrument"}]
}
```

```sh
uriel equation add --folder research-record --file equation.json
uriel equation where-used instrument.response.v1 --folder research-record
uriel equation version instrument.response.v1 --folder research-record --file revised-equation.json
```

Equation IDs have the form `family.name.vN`; the note's storage key is separate.
Statuses are `draft`, `active`, and `retired`. A draft may contain only words or
only a formula while it is being developed; the incomplete pair remains a
finding. An active equation requires both and recorded tests. Each test names
an existing source, datapoint, or result through `record`, with a `description`.
`compatibility` states the applicable conditions; `uses` links stage and actor
IDs from the layout. New versions preserve earlier equations and their uses.
The version file supplies all fields again and either omits `id` (assigned as
the immediate next version) or names that exact successor. A record may also
link exact versions through `equations: ["instrument.response.v1"]`; adding an
equation never rewrites an actor note. Active equations use the existing model
check for supported dimensional syntax. An untested draft remains work to do.
Once a complete active successor has intact tests, obsolete draft gaps leave
the default work list unless another record still explicitly uses the old
version. `where-used` retains the earlier version, its history findings, and
its `superseded_by` link. A version's own timeline `uses` remains historical
context; explicit `equations` references identify continuing dependencies.
Presence of a words/formula pair is checked; semantic equivalence and the
scientific adequacy of tests are not inferred.

### Observation, processing, and causal direction

Use `record add KEY --file FILE` for the following JSON record kinds. Location
flags are the same as above. Claims retain their detailed evidence `label`
and carry a `tag` of `observed`, `inferred`, or `assumed`. New claims may derive
an unambiguous tag from their label; incompatible tag/label pairs are refused.
Historical claims without a tag remain visible as work to do until reviewed.

A `datapoint` has `statement`, `tag`, `source` (an existing source key),
`source_kind` (`raw`, `reported`, or `conclusion`), `locator`, `processing`
(ordered descriptions of every step), `value`, `unit`, and `uncertainty`.
Use a precise locator into the held source. Retain source bytes and distinguish
copied datapoints from conclusions written by somebody else. Processing steps
are recorded descriptions, not scripts Uriel executes or verifies.

A datapoint with `null: true` also needs `scope`, numeric `predicted_size` and
`sensitivity` in the stated unit, `sensitivity_basis`, and `next_mechanism`.
`could_detect` is derived from whether the predicted size exceeds sensitivity.
Calling a negative clean additionally requires a linked result that passed the
existing powered-null audit; size alone does not establish a clean negative.
The existing `record result` workflow remains the way to record frozen
prediction, control, acceptance, and audit evidence. Missing scope or a next
mechanism in an older null remains a next action, without deleting its result.

A `causal-link` names `cause` and `effect` as existing claim, actor, stage/actor
cell, or datapoint keys. Both `forward` and `reverse` contain `status` (`supported`, `ruled-out`,
or `unresolved`), an `evidence` list of record keys, `timing`, `controls`, and
`measured_energies`. Record an explicit unknown or inapplicability reason
rather than invent a measurement. `loop` is a boolean; a loop additionally
requires `natural_experiment`, describing how its directions could be
separated. Two declared directions do not establish bidirectional causation.

### Verdicts and open issues

A `verdict` names `target` (an existing issue, claim, lead, or other record),
`verdict`, `scope`, `reason`, `basis` (source/datapoint/result keys), and `attacks`.
Each attack names `test` (a record key), `outcome` (`survived`, `failed`, or
`inconclusive`), and `reason`. The verdict scale is separate from the existing
conclusion `classification`. Every final verdict needs a nonempty basis and at
least one recorded attack:

| Verdict | Required recorded basis |
|---|---|
| `solid` | At least one attack; every recorded attack survived within the stated scope. |
| `wrong` | At least one recorded attack failed; retain the form and its failure reason. |
| `conditional` | Nonempty `conditions` and a named `decider` measurement or calculation. |
| `weak` | A `decider`; the verdict remains unfinished and cannot close an issue. |

Optional `depends_on` lists final verdict keys used as premises. Revisit those
dependencies when their evidence or assumptions change. For `wrong_as_built:
true`, include the tested `version` and `next_mechanism`. A conclusive closure
of the entire question instead requires `whole_issue_closed: true` and a
`closure_reason`. A negative about one version must not erase the broader
question.

To finish a weak verdict or correct an earlier judgment, add a final verdict
for the same target with `supersedes` naming the previous verdict key. This
keeps the earlier wording and records the correction explicitly. Competing
successors require review; a replacement is not permission to discard a
dependent conclusion or its unresolved assumptions.

An `issue` contains these fields:

| Field | Meaning |
|---|---|
| `id`, `issue` | Stable key and the bounded question that remains. |
| `raised_by`, `date` | Declared participant and date in `YYYY-MM-DD` form. |
| `stage` or `actor` | Stable ID locating the question; checked against the layout when that optional template exists. |
| `status`, `verdict` | Initially `open` and normally `weak`. |
| `evidence_path` | List of source/datapoint/result keys; empty is explicit absence of evidence. |
| `carrier` | Who or what carries the unresolved work. |
| `decider` | The measurement or calculation that could settle it. |
| `predicted_size` | `{"value": 0.5, "unit": "V"}`, or `{"unknown": "reason"}`. |
| `next_mechanism` | Named next mechanism; an empty value explicitly records that none is yet named. |

```sh
uriel issues add offset-question --folder research-record --file issue.json
uriel record add offset-verdict --folder research-record --file verdict.json
uriel issues close offset-question --folder research-record --verdict offset-verdict
uriel issues --folder research-record
uriel issues --all --folder research-record
```

Closing requires a final verdict bound to that issue. With `wrong_as_built`,
the command closes the tested version and keeps the issue open for its named
next mechanism. To close the whole issue, supply `--whole-issue --reason TEXT`
and the explicit whole-issue closure fields in the verdict. A conditional
verdict can close only its named scope; unresolved deciding work should remain
an open issue. Closures and reopenings append events and preserve the original
issue and verdict. If a previously closed issue needs review, use
`uriel issues reopen offset-question --folder research-record --reason "New calibration requires review."`.
Changed evidence or a superseded premise makes a current closure actionable
again. Explicitly reopen it, review the new evidence, and add a fresh verdict
before closing it again. Earlier issue context and resolution events remain
historical records; they do not become evidence for the new verdict merely
because they were once accepted.

### Optional voices, lanes, and patch proposals

Name one coordinator for applying proposals. Every voice still has equal say
in the argument. A base model is optional and does not bind another lane to
use it:

```sh
uriel record collaborate --folder research-record --coordinator reviewer
uriel lane add alpha --folder research-record --file lane.json
uriel lane propose alpha --folder research-record --file proposal.json --output patch.json
uriel lane apply patch.json --folder research-record --coordinator reviewer
```

`collaborate` optionally accepts `--base-model EXISTING_KEY`. A lane file
contains `owner`, `voice_type` (`human` or `assistant`), `implication` for the
central question, and optionally `model` (an existing record key). Its record
keys use the namespace `alpha-`. Each lane may use its own model.

A proposal contains matching `owner`, a final `verdict`, `basis` (record keys),
`assumptions` (text list), `datapoints` (source/result/datapoint keys),
`implication`, `important` (boolean), and `additions`. Each addition has `key`,
`parent`, `title`, and a `record` of kind `lane-note` with `text`, `tag`, and
`implication`. Its key must belong to the lane's namespace. Use dedicated
record operations for claims, results, and verdicts so their audits still run.
For example, a note `alpha-calibration` can be added under `current` without
rewriting the current-picture prose. Conditional proposals additionally need
`conditions` and `decider`.

`propose` writes a reviewable patch file. `apply` checks its project, coordinator,
bound inputs, and additions before creating child notes and a merge receipt.
It never replaces existing text. Retrying the same patch preserves matching
additions; conflicting bytes or placements require review. Patches contain
research text and are private by default; they are not sanitized exports.

For independent re-derivation, create a `derivation` using `record add` with
`lane`, `target`, `code` (an exact UTF-8 source record), `result` (a source,
result, or datapoint key), `method`, and `independence` (a statement of what was
done separately and any shared inputs). The owner comes from the lane. Record
both derivations before comparing them. The runs need different owners,
different code bytes, separate output keys, and the same target.

Then add a `crosscheck` with `derivations` (the run keys), `outcome` (`agree`,
`disagree`, or `inconclusive`), `comparison` (including tolerance),
`compared_by`, and `scope`. An important proposal requires its `crosscheck`
key, the shared target in `basis`, and both outputs in `datapoints`. A
disagreement or inconclusive comparison requires a conditional proposal with
conditions and a decider, and remains a `CROSSCHECK_UNRESOLVED` finding.

These commands bind code and outputs; they do not execute code or call an
assistant. Names, independent work, and lack of early comparison remain
declarations. Hashes and local timestamps cannot authenticate people or prove
that unseen work was independent.

### Next actions and checks

```sh
uriel next --folder research-record
uriel check-before-push "instrument response" --folder research-record
```

Record `next` returns the first deterministic method finding and the complete
findings list. `check-before-push` retains its lexical duplicate-search result
and adds `method_findings` and `work_remaining`. Open issues, weak verdicts,
unpaired equations, and incomplete method records remain actionable. A clear
list is a completeness result, not scientific validation. Both commands read
the same authoritative tree; add `--url` and `--project` for Trilium. Existing
`uriel next --root PROJECT` continues to drive the legacy project protocol.

### Multi-route derivation reserve, selective revision, and symmetric zero-trust

Claims and verdicts may optionally declare `routes` (`[["premise-a"], ["premise-b", "premise-c"]]`)
when independent evidence paths support the same conclusion. Use the read-only
graph, revision, and calibration commands against either backend:

```sh
uriel record graph --folder research-record
uriel record revise --folder research-record --withdraw premise-a --policy both
uriel record zero-trust --folder research-record --lambda-error 3.5
uriel calibrate --prior 0.70 --passed-tests 2 --lambda-error 3.5 --conflict-index 0.3
```

- `record graph` (or top-level `uriel graph`) computes route multiplicity,
  minimum-cut single-point-of-failure premises, closed-form two-round
  percolation reserve, single-step conjunctive fan-in warnings above `--max-fan-in`,
  leaf byte-receipt verification, and Dual-Shield workspace hygiene (orphaned or
  superseded records versus shared structural hubs).
- `record revise` propagates one or more premise withdrawals without consulting
  an external truth oracle: `strict` certifies invalidation only when every
  declared route hits a proven-broken premise, while `surviving` retains a node
  as `REROUTED` whenever at least one complete verified route survives.
- `record zero-trust` and `calibrate` evaluate asymmetric-loss commitment
  $c^*(p_n, \lambda) = p_n / [p_n + \lambda(1 - p_n)]$, prior-conflict threshold
  lift, symmetric scrutiny of imported external conclusions alongside internal
  `assumed` premises, and lead-consolidation balance. These calculations are
  structural and advisory; they decide neither scientific truth nor Gate status.

## Compatibility and status

The existing Uriel workspace, data ingress, integrity gates, paper builder, plan lock, statistics lint, rival-model scrutiny, adversarial mode, and attestation commands remain available as optional tools. Their project format is separate; the research record does not automatically convert legacy files except for explicit import and the consented ledger copy.

ETAPI integration is tested against a standard-library mock, not a deployed Trilium instance. Stable labels, revision checks, Markdown code notes and attachments must be validated against the intended server version before using the tool with irreplaceable research. Assignments are create-only; reassignment and reopening are not implemented. ZIP restores content and project placement where the parent is part of the tree, not external Trilium parent relationships. There is no atomic cross-note transaction; a failed import may be partial and can be retried using stable keys.
