#!/usr/bin/env python3
"""Exercise research-method commands through a fresh installed console script.

Every source and measurement is synthetic. The test uses no server or network.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--executable", required=True)
    args = parser.parse_args()
    executable = Path(args.executable).resolve(strict=True)
    commands = 0
    with tempfile.TemporaryDirectory(prefix="uriel-installed-method-") as temporary:
        root = Path(temporary)
        folder = root / "record"
        location = ["--folder", str(folder)]

        def invoke(arguments, expected=0):
            nonlocal commands
            commands += 1
            run = subprocess.run([str(executable), "--json", *arguments, *location],
                                 capture_output=True, text=True, timeout=60)
            if run.returncode != expected:
                raise RuntimeError("Method command failed: {0}\n{1}\n{2}".format(arguments, run.stdout, run.stderr))
            envelope = json.loads(run.stdout)
            return envelope.get("result", envelope.get("error"))

        def file(name, value):
            path = root / (name + ".json")
            path.write_text(json.dumps(value, indent=2), encoding="utf-8")
            return str(path)

        def add(identity, row):
            return invoke(["record", "add", identity, "--file", file(identity, row)])

        def source(identity, value):
            return add(identity, {"kind": "source", "provenance": "Synthetic installed-method fixture",
                                  "original_text": value, "sha256": hashlib.sha256(value.encode("utf-8")).hexdigest()})

        question = root / "question.txt"
        question.write_bytes(b"Does the synthetic identity relation hold?\r\n")
        invoke(["record", "init", "--project", "synthetic", "--mode", "evidence-neutral", "--question-file", str(question)])
        exact = invoke(["record", "read", "question"])["content"]
        invoke(["record", "layout", "--stages", file("stages", ["baseline", "test"]),
                "--actors", file("actors", ["instrument"])])
        source("raw", "input,output\n0,0\n1,1\n")
        equation = {"id": "instrument.identity.v1", "status": "draft", "statement": "", "equation": "y = x",
                    "variables": {"x": {"meaning": "input", "unit": "V"}, "y": {"meaning": "output", "unit": "V"}},
                    "tests": [{"record": "raw", "description": "Synthetic identity fixture"}],
                    "compatibility": ["Synthetic identity only"], "uses": [{"stage": "test", "actor": "instrument"}]}
        invoke(["equation", "add", "--file", file("equation", equation)])
        assert invoke(["next"])["work_remaining"]
        equation.update(id="instrument.identity.v2", status="active", statement="The output equals the input.")
        invoke(["equation", "version", "instrument.identity.v1", "--file", file("equation-v2", equation)])
        assert invoke(["record", "where", "instrument"])["records"]
        invoke(["equation", "where-used", "instrument.identity.v2"])
        issue = {"kind": "issue", "issue": "Does the synthetic identity hold within this fixture?", "raised_by": "reader",
                 "date": "2026-12-01", "stage": "test", "carrier": "synthetic instrument", "evidence_path": ["raw"],
                 "decider": "Independent fixture calculations", "predicted_size": {"value": 1, "unit": "V"},
                 "next_mechanism": "Check a separate implementation."}
        invoke(["issues", "add", "identity-issue", "--file", file("issue", issue)])
        verdict = {"kind": "verdict", "target": "identity-issue", "verdict": "weak", "scope": "Synthetic fixture only",
                   "reason": "Await independent calculations", "basis": [], "attacks": [], "decider": "Independent calculations"}
        add("initial-verdict", verdict)
        invoke(["issues", "close", "identity-issue", "--verdict", "initial-verdict"], expected=2)
        codes = {row["code"] for row in invoke(["check-before-push", "synthetic identity"])["method_findings"]}
        assert {"WEAK_VERDICT", "OPEN_ISSUE"} <= codes
        verdict.update(verdict="conditional", basis=["raw"], assumptions=[], conditions=["Synthetic fixture inputs only"],
                       supersedes="initial-verdict", attacks=[{"test": "raw", "outcome": "survived", "reason": "Exact fixture arithmetic"}])
        add("bounded-verdict", verdict)
        invoke(["issues", "close", "identity-issue", "--verdict", "bounded-verdict"])
        assert not invoke(["issues"])["issues"]
        invoke(["issues", "reopen", "identity-issue", "--reason", "Review independent calculations"])
        assert invoke(["issues"])["issues"]
        invoke(["record", "collaborate", "--coordinator", "coordinator"])
        for lane, owner, code, value in (("alpha", "reader-a", "def identity(x): return x\n", "result-a=1\n"),
                                         ("beta", "reader-b", "def identity(x): return sum([x])\n", "result-b=1\n")):
            invoke(["lane", "add", lane, "--file", file(lane, {"owner": owner, "voice_type": "human" if lane == "alpha" else "assistant",
                    "implication": "Test the declared identity with a separate implementation."})])
            source(lane + "-code", code)
            source(lane + "-output", value)
            add(lane + "-run", {"kind": "derivation", "lane": lane, "target": "identity-issue", "code": lane + "-code",
                                "result": lane + "-output", "method": "Synthetic fixture evaluation",
                                "independence": "Separate implementation recorded before comparison; shared synthetic inputs."})
        add("comparison", {"kind": "crosscheck", "derivations": ["alpha-run", "beta-run"], "outcome": "agree",
                           "comparison": "Both recorded outputs equal one.", "compared_by": "coordinator", "scope": "One synthetic input"})
        patch_input = {"owner": "reader-a", "verdict": "conditional", "basis": ["identity-issue"], "assumptions": ["Fixture inputs"],
                       "datapoints": ["alpha-output", "beta-output"], "implication": "Both declared implementations match this fixture.",
                       "important": True, "crosscheck": "comparison", "conditions": ["Only the specified input"],
                       "decider": "Test another declared input", "additions": [{"key": "alpha-comparison-note", "parent": "question",
                       "title": "Independent comparison", "record": {"kind": "lane-note", "text": "The two recorded fixture outputs agree.",
                       "tag": "inferred", "implication": "The bounded identity survives this comparison."}}]}
        patch_path = root / "proposal.patch.json"
        invoke(["lane", "propose", "alpha", "--file", file("proposal", patch_input), "--output", str(patch_path)])
        invoke(["lane", "apply", str(patch_path), "--coordinator", "other"], expected=2)
        assert invoke(["lane", "apply", str(patch_path), "--coordinator", "coordinator"])["status"] == "applied"
        assert invoke(["lane", "apply", str(patch_path), "--coordinator", "coordinator"])["status"] == "already applied"
        graph_report = invoke(["record", "graph"])
        assert graph_report["schema"] == "uriel.derivation_graph.v1"
        revise_report = invoke(["record", "revise", "--withdraw", "raw"])
        assert revise_report["schema"] == "uriel.selective_revision.v1"
        assert "bounded-verdict" in revise_report["surviving_invalidated"]
        zt_report = invoke(["record", "zero-trust"])
        assert zt_report["schema"] == "uriel.zero_trust_audit.v1"
        cal_run = subprocess.run(
            [str(executable), "--json", "calibrate", "--prior", "0.70", "--passed-tests", "2"],
            capture_output=True, text=True, timeout=60,
        )
        assert cal_run.returncode == 0
        commands += 1
        assert json.loads(cal_run.stdout)["result"]["schema"] == "uriel.calibration_report.v1"
        assert invoke(["record", "read", "question"])["content"] == exact
        assert invoke(["record", "verify"])["verified"]
    print("installed research method smoke: PASS ({0} commands)".format(commands))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
