"""Opt-in local, synthetic two-release update qualification. Never publishes."""
import argparse
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import benchmark
import qualify
import spite
from spite_optimize import atomic

HERE = Path(__file__).resolve().parent
TARGET = "quillmetric"
CHANGE = """With exactly one argument, --double, the program prints twice the usual count.
The input, output format, diagnostics and success code otherwise match the no-option behavior.
Every other argument combination, including repeated flags, is invalid. The program refuses
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--model", required=True, help="installed native Ollama survey and drafting model")
    parser.add_argument("--worker", required=True, help="installed reviewer, builder, tester and emit model")
    parser.add_argument("--update-worker", help="explicit local tool worker for the second release")
    parser.add_argument("--auditor", required=True, help="independent installed audit model")
    parser.add_argument("--tuning", type=Path, required=True)
    parser.add_argument("--check-name", action="store_true", help="query registries for the synthetic name")
    a = parser.parse_args()
    if a.auditor in (a.worker, a.model):
        parser.error("select an independent auditor")
    a.out.mkdir(parents=True, exist_ok=True)
    output = Path(tempfile.mkdtemp(prefix="update-", dir=a.out.resolve()))
    print("Private results", output, flush=True)
    report = {"passed": False, "steps": [], "model": a.model, "worker": a.worker, "auditor": a.auditor,
              "check_name": a.check_name, "tuning_sha256": spite.sc.sha256_file(a.tuning)}
    state = output / "results.json"
    a.role = [(name, a.worker) for name in ("reviewer", "builder", "tester", "emit")]
    a.auditor_think, a.ollama_think = "medium", "off"
    if a.update_worker:
        a.role.append(("update_worker", a.update_worker))
    report["environment"] = qualify.environment(a)
    weights = report["environment"]["models"]
    if weights[a.auditor] in (weights[a.model], weights[a.worker], weights[a.update_worker or a.worker]):
        parser.error("the auditor must use independent model weights")
    env = dict(os.environ, SPITE_PROVIDER="", SPITE_MODEL="", PYTHONUTF8="1")

    def run(label, command):
        step = {"stage": label}
        report["steps"].append(step)
        atomic(state, report)
        print("Running", label, flush=True)
        started = time.monotonic()
        result = subprocess.run([sys.executable, "-I", *command], capture_output=True, env=env)
        (output / (label + ".log")).write_bytes(result.stdout + result.stderr)
        step.update(seconds=round(time.monotonic() - started, 3), exit=result.returncode)
        atomic(state, report)
        if result.returncode and label == "test":
            last = spite.latest_record(ctx.clean, "test")
            checks = last["checks"]
            impact = checks["requirement_coverage"].get("update", {})
            if (last["result"] == "fail" and checks["exit_code"] == 0 and checks.get("synthetic_check") == "pass"
                    and impact.get("without_new_test_body") and not checks["provenance_scan"]["findings"]
                    and all(p.startswith("update tests need new") for p in checks["problems"])):
                return run("test-coverage-retry", [*command, "--fix-tests"])
        if result.returncode:
            raise SystemExit(f"{label} failed. Inspect its private log.")
        return result.stdout

    common = ["--tuning", str(a.tuning.resolve()), "--temperature", "0", "--max-tokens", "16384",
              "--ollama-think", "off", "--auditor-think", "medium", "--timeout", "600"]
    roles = [item for name, model in a.role if name != "update_worker" for item in ("--role", name, model)]
    run("initial", [str(HERE / "benchmark.py"), "--case", "words", "--qualification",
                    "--out", str(output), "--provider", "ollama-native", "--model", a.model,
                    "--role", "auditor", a.auditor, *roles, *common, "--build-max-tokens", "16384",
                    "--direct-review", "--corrections", "2", "--interface-retries", "2", "--emit-retries", "1",
                    *(["--check-name"] if a.check_name else [])])
    root, = output.glob("words-*")
    ctx = spite.Ctx(argparse.Namespace(root=root, target=TARGET))
    runner = [str(HERE / "spite.py"), "--root", str(root), *common]

    def verify(version):
        proof = ctx.clean / "provenance"
        run("verify-" + version, [str(proof / "verify.py"), str(proof)])
        run("isolation-" + version, [*runner, "isolation", "report", TARGET,
                                    "--out", str(output / ("evidence-" + version + ".json"))])
        last = spite.latest_record(ctx.clean, "test")
        if last["checks"].get("synthetic_check") != "pass":
            raise SystemExit("Missing independent behavior checks.")
        return spite.latest_record(ctx.clean, "emit")

    verify("1")
    shutil.copytree(ctx.clean / "provenance", output / "release-1")
    pages = root / "updated-pages"
    pages.mkdir()
    original = "If any argument is provided, the program refuses\n"
    if original not in benchmark.MANUAL:
        raise SystemExit("Initial fixture has changed.")
    (pages / "help.md").write_text(benchmark.MANUAL.replace(original, CHANGE), encoding="utf-8")
    baseline = spite.spite_roadmap.requirements((ctx.clean / "spec/frozen-spec.md").read_text(encoding="utf-8"))
    affected = [key for key, line in baseline.items() if re.search(r"argument|\bargs?\b|option|flag", line, re.I)]
    if not affected:
        raise SystemExit("Cannot identify the argument checklist rule in release one.")
    added = "C" + str(max(int(key[1:]) for key in baseline) + 1)
    note = ("Revise the original specification in place. Keep the existing behavior with no arguments. "
            "Keep its headings, order, table, and compact wording. Fix the argument row in the table. "
            "Only change checklist ID(s) " + ", ".join(affected) + " to cover invalid arguments only. Reject unknown, repeated and combined options before reading input. "
            "Add just " + added + " (core) for --double alone, multiplying the normal result by two. No other checklist changes. "
            "In the delta put " + added + " only under ## Added. Put " + ", ".join(affected) +
            " only under ## Changed. Leave ## Removed empty. "
            "Use separate Write calls for the full spec and the delta.")
    if a.update_worker:
        for role in ("reviewer", "builder", "tester", "emit"):
            run("route-" + role, [*runner, "config", TARGET, "--role", role, "--model", a.update_worker])
    update = [*runner, "update", TARGET, "--from-dir", str(pages)]
    plan = json.loads(run("plan", [*update, "--plan"]))
    if plan["changes"] != {"added": 0, "changed": 1, "removed": 0}:
        raise SystemExit("Unexpected fixture comparison.")
    run("approve", [*update, "--expect", plan["approval"]])
    for stage, flags in (("survey", ["--from-dir", str(pages)]), ("partition", ["--focused-update", "--note", note]),
                         ("review", ["--focused-update", "--note", note, "--corrections", "2", "--require-term=--double"]),
                         ("freeze", []), ("build", []), ("test", ["--focused-update", "--synthetic-check", "words-update"]),
                         ("emit", ["--name", "LexTally", "--license", "Apache-2.0",
                                   *([] if a.check_name else ["--no-name-check"])])):
        run(stage, [*runner, stage, TARGET, *flags])
        if stage == "review":
            reviewed = (ctx.dirty / "spec/reviewed-spec.md").read_text(encoding="utf-8")
            diff = spite.spite_roadmap.compare(baseline, spite.spite_roadmap.requirements(reviewed))
            if diff != dict(added=[added], changed=sorted(affected), removed=[]):
                raise SystemExit("Checklist changes do not match the synthetic revision.")
    ctx._cfg = None
    second = verify("2")
    first = spite.updates.latest_file(output / "release-1/records", "clean-11-emit-*.json")
    if (second["checks"].get("update_number") != 2 or
            second["checks"]["previous_release_record_sha256"] != spite.sc.sha256_file(first)
            or not spite.sc.verify_bundle(output / "release-1")[0] or spite.update_cycle(ctx)):
        raise SystemExit("Release history or cycle closure failed.")
    if report["environment"] != qualify.environment(a):
        raise SystemExit("Worker environment changed during the two releases.")
    report["passed"] = True
    atomic(state, report)
    print("Both synthetic releases verified.")


if __name__ == "__main__":
    main()
