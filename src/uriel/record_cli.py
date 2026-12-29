"""CLI integration for the research-record workflow."""
from __future__ import annotations
import json
import os
from pathlib import Path
from .core import Refusal
from .record_store import Folder, Trilium, RecordError, signature
from . import research_record as rr
from . import record_transfer as transfer

def location(p, remote=False):
    if not remote:
        p.add_argument("--folder", default=None, help="Markdown record directory (default: ./research-record)")
    p.add_argument("--url", default=None, help="ETAPI server URL; or URIEL_TRILIUM_URL")
    p.add_argument("--project", default=None, help="Stable project key")
    p.add_argument("--parent", default="root", help="Trilium parent note ID")
    p.set_defaults(remote=remote)

def register(commands):
    for name, remote in (("record", False), ("trilium", True)):
        top = commands.add_parser(name, help="Research record" if not remote else "Trilium research record")
        actions = top.add_subparsers(dest="record_action", required=True)
        def action(name, help):
            p = actions.add_parser(name, help=help)
            location(p, remote)
            return p
        if remote:
            action("connect", "Test ETAPI connection using URIEL_ETAPI_TOKEN")
        p = action("init", "Initialize the project tree")
        p.add_argument("--question-file", required=True)
        p.add_argument("--mode", choices=rr.MODES, required=True)
        p = action("read", "Read a note with its revision expectation")
        p.add_argument("key")
        action("list", "List current notes and snapshots")
        p = action("layout", "Create an optional timeline and actor layout")
        p.add_argument("--stages", required=True, help="JSON stage array in timeline order")
        p.add_argument("--actors", required=True, help="JSON actor array")
        p = action("where", "Show records and compatible equations at an actor or stage")
        p.add_argument("query")
        p = action("collaborate", "Name the coordinator and optional working base model")
        p.add_argument("--coordinator", required=True)
        p.add_argument("--base-model", default=None, help="Existing record key; optional for every lane")
        p = action("rewrite", "Rewrite section prose, preserving history and conflicts")
        p.add_argument("key")
        p.add_argument("--file", required=True)
        p.add_argument("--expected", required=True, help="JSON from record read")
        p.add_argument("--exclusive-write", action="store_true", help="For ETAPI only: confirm no other human or assistant is editing; otherwise save a proposal")
        for verb in ("add", "freeze", "result", "conclude", "assign"):
            p = action(verb, "Record " + verb)
            p.add_argument("key", help="Lead key for assign; otherwise new record key")
            p.add_argument("--file", required=True, help="JSON record")
        p = action("import", "Preview placement or apply a confirmed preview")
        p.add_argument("files", nargs="*")
        p.add_argument("--plan", help="Save or load preview JSON")
        p.add_argument("--confirm", action="store_true")
        p = action("verify", "Verify stable keys, content and optional baseline")
        p.add_argument("--baseline")
        p.add_argument("--save-baseline")
        p = action("graph", "Analyze derivation graph, minimum-cut reserve, fan-in and workspace hygiene (read-only)")
        p.add_argument("--max-fan-in", type=int, default=10, help="Single-step conjunctive fan-in ceiling (default: 10)")
        p = action("revise", "Evaluate oracle-free selective belief revision under premise withdrawal (read-only)")
        p.add_argument("--withdraw", action="append", default=[], dest="withdrawn", help="Premise record key to withdraw; repeatable")
        p.add_argument("--policy", choices=("strict", "surviving", "both"), default="both")
        p.add_argument("--include-damaged", action="store_true", help="Also treat wrong verdicts or unverified receipts as broken seeds")
        p = action("zero-trust", "Audit external authority premises and internal self-beliefs symmetrically (read-only)")
        p.add_argument("--lambda-error", type=float, default=3.5, help="Asymmetric false-commitment loss weight (default: 3.5)")
        p.add_argument("--commit-threshold", type=float, default=0.75, help="Base calibrated commitment threshold in [0, 1]")
        p.add_argument("--max-open-leads", type=int, default=5, help="Consolidation alert ceiling for open leads")
        p = action("export", "Export a portable ZIP")
        p.add_argument("file")
        p = action("import-zip", "Import a portable ZIP without duplicating keys")
        p.add_argument("file")
        p.add_argument("--confirm", action="store_true", required=True)
        p = action("import-verbatim", "Import consented existing Research Verbatim Ledger entries verbatim")
        p.add_argument("--root", required=True)
        p.add_argument("--user", required=True)
        p.add_argument("--confirm", action="store_true", required=True)
    p = commands.add_parser("check-before-push", help="Search existing leads and conclusions before starting")
    location(p)
    p.add_argument("idea")
    p = commands.add_parser("summary", help="Generate a successor summary")
    location(p)
    p.add_argument("--for-successors", required=True, action="store_true")
    p = commands.add_parser("checklist", help="Record research checklist state")
    location(p)
    p.add_argument("stage", choices=("start", "mid-before", "mid-after", "pre-submission"))
    p.add_argument("--attestations", help="JSON named human/assistant confirmations with evidence")
    p.add_argument("--lead", help="Lead key for mid-research checklist")
    p.add_argument("--prediction", help="Frozen prediction key for mid-before")
    p.add_argument("--result", help="Result key for mid-after")
    p.add_argument("--prior", help="Mid-before receipt key for mid-after")
    p = commands.add_parser("issues", help="List open issues or append a scoped resolution")
    location(p)
    p.add_argument("issue_action", nargs="?", default="list", choices=("list", "add", "close", "reopen"))
    p.add_argument("key", nargs="?")
    p.add_argument("--all", action="store_true", dest="include_closed")
    p.add_argument("--file", help="Issue JSON for add")
    p.add_argument("--verdict", help="Existing conclusive verdict key for close")
    p.add_argument("--whole-issue", action="store_true")
    p.add_argument("--reason", default="")
    p = commands.add_parser("equation", help="Reusable, versioned equation records")
    equations = p.add_subparsers(dest="equation_action", required=True)
    for name in ("add", "version", "where-used"):
        p = equations.add_parser(name)
        location(p)
        if name != "add":
            p.add_argument("equation_id", help="Exact family.name.vN identity")
        if name != "where-used":
            p.add_argument("--file", required=True, help="Equation JSON")
    p = commands.add_parser("lane", help="Independent lanes and create-only merge patches")
    lanes = p.add_subparsers(dest="lane_action", required=True)
    for name in ("add", "propose", "apply"):
        p = lanes.add_parser(name)
        location(p)
        if name == "apply":
            p.add_argument("file", help="Previously prepared JSON patch")
            p.add_argument("--coordinator", required=True)
        else:
            p.add_argument("key", help="Lane key")
            p.add_argument("--file", required=True)
        if name == "propose":
            p.add_argument("--output", required=True, help="Create-only JSON patch path")
    p = commands.add_parser("calibrate", help="Compute error-aversive commitment calibration or audit a research record")
    location(p)
    p.add_argument("--prior", type=float, default=None, help="Prior reliability p0 in [0, 1] for direct commitment calculation")
    p.add_argument("--passed-tests", type=int, default=0, help="Number of independent diagnostic tests survived")
    p.add_argument("--test-power", type=float, default=0.34, help="Per-test flaw-detection power eta in [0, 1]")
    p.add_argument("--lambda-error", type=float, default=3.5, help="Asymmetric false-commitment penalty lambda > 0")
    p.add_argument("--test-cost", type=float, default=0.022, help="Per-test cost kappa >= 0")
    p.add_argument("--commit-threshold", type=float, default=0.75, help="Base commitment threshold in [0, 1]")
    p.add_argument("--conflict-index", type=float, default=0.0, help="Prior/observation conflict index in [0, 1]")
    p.add_argument("--max-tests", type=int, default=12, help="Horizon for utility-optimal test stopping (0..64)")
    p.add_argument("--max-open-leads", type=int, default=5, help="Consolidation alert ceiling when auditing a record")

def load(path):
    def pairs(items):
        result = {}
        for k, value in items:
            if k in result:
                raise RecordError("Duplicate JSON field: " + k)
            result[k] = value
        return result
    def constant(value):
        raise RecordError("Non-finite JSON constant: " + value)
    return json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=pairs, parse_constant=constant)

def save(path, value):
    with Path(path).open("x", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2, ensure_ascii=False, sort_keys=True)

def backend(args):
    folder = getattr(args, "folder", None)
    url = args.url or (os.environ.get("URIEL_TRILIUM_URL") if not folder else None)
    if url and folder:
        raise RecordError("Choose one authoritative backend.")
    if args.remote or url:
        if not url:
            raise RecordError("Provide --url or URIEL_TRILIUM_URL.")
        if not args.project and getattr(args, "record_action", None) != "connect":
            raise RecordError("Provide --project for ETAPI operations.")
        return Trilium(url, args.project or "connection-test", args.parent, exclusive_write=getattr(args, "exclusive_write", False))
    read_only = (args.command in ("next", "summary", "check-before-push", "calibrate", "graph")
                 or (args.command == "issues" and args.issue_action == "list")
                 or (args.command == "equation" and args.equation_action == "where-used")
                 or getattr(args, "record_action", None) in ("read", "list", "where", "verify", "export", "graph", "revise", "zero-trust"))
    return Folder(folder or "research-record", create=not read_only)

def run(args):
    try:
        if args.command == "calibrate" and args.prior is not None:
            if args.folder or args.url or args.project:
                raise RecordError("Use --prior alone for parametric calibration, or omit --prior to audit a record tree.")
            from .calibration import plan_error_aversive_calibration
            return plan_error_aversive_calibration(
                args.prior,
                passed_tests=args.passed_tests,
                candidate_test_power=args.test_power,
                lambda_error=args.lambda_error,
                test_cost_kappa=args.test_cost,
                commit_threshold=args.commit_threshold,
                conflict_index=args.conflict_index,
                max_additional_tests=args.max_tests,
            )
        store = backend(args)
        if args.command == "calibrate":
            from .calibration import audit_symmetric_zero_trust_record
            return audit_symmetric_zero_trust_record(
                store,
                lambda_error=args.lambda_error,
                commit_threshold=args.commit_threshold,
                max_unconsolidated_leads=args.max_open_leads,
            )
        if args.command == "graph":
            from .derivation_graph import analyze_record_graph
            return analyze_record_graph(store, max_fan_in=args.max_fan_in)
        if args.command == "next":
            from .record_method import next_step
            if args.target:
                raise RecordError("--target belongs to the legacy --root protocol.")
            result = next_step(store)
            if args.prompt:
                if not isinstance(store, Folder):
                    raise RecordError("For a Trilium next action, use --json; prompt output requires a local --folder.")
                target = store.root / args.prompt
                if target.is_symlink() or store.root not in target.resolve().parents:
                    raise RecordError("Prompt must stay inside the record folder.")
                with target.open("x", encoding="utf-8") as stream:
                    stream.write("# Next research-record action\n\n" + json.dumps(result, indent=2, ensure_ascii=False) + "\n")
                result["prompt_path"] = str(target)
            return result
        if args.command == "issues":
            from . import record_issues
            if args.issue_action == "list":
                return record_issues.list_issues(store, args.include_closed)
            if not args.key:
                raise RecordError("Supply an issue key.")
            if args.issue_action == "add":
                if not args.file:
                    raise RecordError("Supply --file for the issue record.")
                row = load(args.file)
                if not isinstance(row, dict) or row.get("kind", "issue") != "issue":
                    raise RecordError("Expected an issue record.")
                return rr.add_record(store, args.key, dict(row, kind="issue"))
            if args.issue_action == "close":
                if not args.verdict:
                    raise RecordError("Supply --verdict with a conclusive verdict record key.")
                return record_issues.close(store, args.key, args.verdict, args.whole_issue, args.reason)
            return record_issues.reopen(store, args.key, args.reason)
        if args.command == "equation":
            from . import record_equations
            if args.equation_action == "add":
                return record_equations.add(store, load(args.file))
            if args.equation_action == "version":
                return record_equations.version(store, args.equation_id, load(args.file))
            return record_equations.where_used(store, args.equation_id)
        if args.command == "lane":
            from . import record_lanes
            if args.lane_action == "add":
                return record_lanes.add_lane(store, args.key, load(args.file))
            if args.lane_action == "propose":
                patch = record_lanes.propose(store, args.key, load(args.file))
                save(args.output, patch)
                return {"patch": args.output, "proposal": patch}
            return record_lanes.apply_proposal(store, load(args.file), args.coordinator)
        if args.command == "summary":
            return rr.summary(store)
        if args.command == "check-before-push":
            return rr.check_before_push(store, args.idea)
        if args.command == "checklist":
            return transfer.checklist(store, args.stage, load(args.attestations) if args.attestations else None, lead=args.lead, prediction=args.prediction, result=args.result, prior=args.prior)
        a = args.record_action
        if a == "connect":
            return store.connect()
        if a == "init":
            if not args.project:
                raise RecordError("Provide --project.")
            return rr.initialize(store, args.project, Path(args.question_file).read_bytes().decode("utf-8"), args.mode)
        if a == "read":
            note = store.get(args.key)
            if note is None:
                raise RecordError("Note not found.")
            return dict(note, expected=signature(note))
        if a == "list":
            return store.list()
        if a == "layout":
            from .record_layout import layout
            return layout(store, load(args.stages), load(args.actors))
        if a == "where":
            from .record_layout import where
            return where(store, args.query)
        if a == "collaborate":
            from .record_lanes import configure
            return configure(store, args.coordinator, args.base_model)
        if a == "rewrite":
            expected = load(args.expected)
            if "result" in expected:
                expected = expected["result"]
            return rr.rewrite(store, args.key, Path(args.file).read_bytes().decode("utf-8"), expected.get("expected", expected))
        if a in ("add", "freeze", "result", "conclude", "assign"):
            op = {"add": rr.add_record, "freeze": rr.freeze, "result": rr.add_result,
                  "conclude": rr.conclude, "assign": rr.start_task}[a]
            return op(store, args.key, load(args.file))
        if a == "verify":
            baseline = load(args.baseline) if args.baseline else None
            if baseline and "baseline" in baseline:
                baseline = baseline["baseline"]
            report = transfer.verify(store, baseline)
            if args.save_baseline:
                save(args.save_baseline, report["baseline"])
            return report
        if a == "graph":
            from .derivation_graph import analyze_record_graph
            return analyze_record_graph(store, max_fan_in=args.max_fan_in)
        if a == "revise":
            from .derivation_graph import selective_revise_record
            return selective_revise_record(
                store,
                args.withdrawn,
                policy=args.policy,
                include_intrinsic_damaged=args.include_damaged,
            )
        if a == "zero-trust":
            from .calibration import audit_symmetric_zero_trust_record
            return audit_symmetric_zero_trust_record(
                store,
                lambda_error=args.lambda_error,
                commit_threshold=args.commit_threshold,
                max_unconsolidated_leads=args.max_open_leads,
            )
        if a == "import":
            if args.confirm:
                if not args.plan or args.files:
                    raise RecordError("Confirm an existing plan, not new filenames.")
                return transfer.apply_import(store, load(args.plan))
            if not args.files:
                raise RecordError("Provide files to preview.")
            plan = transfer.import_plan(args.files)
            if args.plan:
                save(args.plan, plan)
            return plan
        if a == "export":
            return transfer.export_zip(store, args.file)
        if a == "import-zip":
            return transfer.import_zip(store, args.file)
        if a == "import-verbatim":
            from .research_verbatim import review_entries, verify_ledger
            checked = verify_ledger(args.root, args.user)
            if not checked["verified"]:
                raise RecordError("Verbatim ledger integrity check failed.")
            rows = review_entries(args.root, args.user)["entries"]
            imported = []
            from .record_store import digest, structured
            for row in rows:
                identity = "verbatim-" + digest(json.dumps(row, sort_keys=True, ensure_ascii=False))[:48]
                if not store.get(identity):
                    store.create(identity, "Verbatim ledger entry", structured({"kind": "verbatim", "exact_text": row["exact_text"], "ledger_entry": row}), "question")
                imported.append(identity)
            return {"imported_keys": imported}
    except Refusal:
        raise
    except (RecordError, OSError, ValueError, KeyError, TypeError) as exc:
        raise Refusal(str(exc), code="RESEARCH_RECORD_REFUSED") from exc
    raise Refusal("Unknown record command", code="UNKNOWN_COMMAND")
