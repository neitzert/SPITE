"""Opt-in local qualification on fresh synthetic workspaces, with no human gate overrides."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spite
from spite_providers import endpoint
from spite_optimize import atomic, local


def environment(args):
    """Pin the exact skill, installed weights, tuning and server for the whole series."""
    base = endpoint("ollama-native", args.model)[0].split("/api/")[0]
    installed = local(base, "/api/tags")["models"]
    digests = {}
    for model in sorted({args.model, args.auditor, *dict(args.role).values()}):
        matches = [item["digest"] for item in installed
                   if item["name"] in (model, model + ":latest")]
        if len(matches) != 1 or not matches[0]:
            raise ValueError(f"Choose an exact installed model name for {model}")
        digests[model] = matches[0]
    source = hashlib.sha256()
    for name in sorted(spite.PACKAGE_FILES):
        source.update(name.encode() + b"\0")
        source.update(hashlib.sha256((spite.SKILL_DIR / name).read_bytes().replace(b"\r\n", b"\n")).digest())
    return {"server": local(base, "/api/version")["version"], "models": digests,
            "auditor_think": getattr(args, "auditor_think", None),
            "ollama_think": getattr(args, "ollama_think", None), "default": args.model, "roles": {"auditor": args.auditor, **dict(args.role)},
            "source_sha256": source.hexdigest(),
            "tuning_sha256": hashlib.sha256(args.tuning.read_bytes()).hexdigest()}


def role_timings(data):
    """Keep failures in the denominator. Weight throughput by total decode time."""
    summary = {}
    for step in data.get("stages", []):
        for run in step.get("sessions", []):
            row = summary.setdefault(run["role"], dict(model=run["model"], sessions=0, failed=0,
                                                       seconds=0, load_ns=0, tokens=0, decode_ns=0))
            row["sessions"] += 1
            row["failed"] += int(run.get("ok") is not True)
            row["seconds"] += run.get("seconds") or 0
            row["load_ns"] += run.get("load_duration_ns") or 0
            if run.get("eval_duration_ns"):
                row["tokens"] += run.get("output_tokens") or 0
                row["decode_ns"] += run["eval_duration_ns"]
    for row in summary.values():
        row["seconds"] = round(row["seconds"], 3)
        row["load_seconds"] = round(row.pop("load_ns") / 1e9, 3)
        duration = row.pop("decode_ns")
        row["decode_tps"] = round(row["tokens"] * 1e9 / duration, 2) if duration else None
    return summary


def verified(data, case, elapsed, root):
    """Require the full benchmark, including a successful final independent verification."""
    if data.get("passed") is not True or (case == "words" and elapsed >= 900):
        return False
    stages = data.get("stages") or []
    required = ["survey", "partition", "review", "freeze", "build", "test", "emit", "verify"]
    if [s.get("stage") for s in stages if s.get("exit") == 0 and s.get("stage") in required] != required:
        return False
    if stages[-1].get("stage") != "verify" or stages[-1].get("exit") != 0:
        return False
    product = "spite-spruce" if case == "words" else "spite-tally"
    if data.get("qualification"):
        if case == "habits":
            spec = root / product / "spec/frozen-spec.md"
            if not spec.is_file() or spite.sc.habit_failures(spec.read_text(encoding="utf-8")):
                return False
        tests = sorted((root / product / "records").glob("08-test-*.json"))
        if not tests:
            return False
        last = max((json.loads(p.read_text(encoding="utf-8")) for p in tests), key=lambda r: r["seq"])
        if last["result"] != "pass" or last["checks"].get("synthetic_check") != "pass":
            return False
        target = "demo" if case == "habits" else "quillmetric"
        try:
            ctx = spite.Ctx(argparse.Namespace(root=str(root), target=target))
            checks = spite.isolation.workspace(ctx, spite)
            atomic(root / "isolation.json", checks)
            return bool(checks) and all(checks.values())
        except (OSError, ValueError, KeyError, TypeError, AttributeError, SystemExit):
            return False
    return spite.sc.verify_bundle(root / product / "provenance")[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--auditor", required=True)
    parser.add_argument("--role", nargs=2, action="append", default=[], metavar=("NAME", "MODEL"))
    parser.add_argument("--tuning", type=Path, required=True)
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--build-max-tokens", type=int, help="response limit for build and test sessions")
    parser.add_argument("--max-tokens", type=int, help="response limit for API models")
    parser.add_argument("--check-name", action="store_true",
                        help="query public package registries for each synthetic release name")
    parser.add_argument("--auditor-think", choices=("off", "on", "low", "medium", "high"))
    parser.add_argument("--ollama-think", choices=("off", "on", "low", "medium", "high"))
    parser.add_argument("--temperature", type=float)
    parser.add_argument("--fail-fast", action="store_true", help="stop the series on its first failed case")
    args = parser.parse_args()
    if (len(dict(args.role)) != len(args.role) or any(
            key not in {"survey", "partition", "reviewer", "identify", "builder", "tester", "emit"}
            or not model.strip() for key, model in args.role)):
        parser.error("set each role once and use --auditor for the independent reader")
    if args.build_max_tokens is not None and args.build_max_tokens < 1:
        parser.error("--build-max-tokens must be positive")
    if args.max_tokens is not None and args.max_tokens < 1:
        parser.error("--max-tokens must be positive")
    if args.temperature is not None and not 0 <= args.temperature <= 2:
        parser.error("--temperature must be between 0 and 2")
    args.out.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="qualification-", dir=args.out.resolve()))
    print("Private results", root, flush=True)
    report = {"build_max_tokens": args.build_max_tokens, "max_tokens": args.max_tokens, "temperature": args.temperature, "passed": False, "cases": {}}
    try:
        report["environment"] = environment(args)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(f"Cannot record local qualification environment: {exc}")
    atomic(root / "results.json", report)
    for case, count in (("habits", 3), ("words", 5)):
        report["cases"][case] = runs = []
        for i in range(count):
            directory = root / f"{case}-{i+1}"
            directory.mkdir()
            cmd = [sys.executable, "-I", str(Path(__file__).with_name("benchmark.py")),
                   "--provider", "ollama-native", "--model", args.model, "--role", "auditor", args.auditor,
                   "--qualification", "--case", case, "--out", str(directory), "--tuning", str(args.tuning),
                   "--timeout", str(args.timeout), "--direct-review", "--corrections", "2", "--emit-retries", "1", "--interface-retries", "2"]
            if args.check_name:
                cmd.append("--check-name")
            for key, model in args.role:
                cmd += ["--role", key, model]
            if args.build_max_tokens is not None:
                cmd += ["--build-max-tokens", str(args.build_max_tokens)]
            if args.max_tokens is not None:
                cmd += ["--max-tokens", str(args.max_tokens)]
            if args.auditor_think:
                cmd += ["--auditor-think", args.auditor_think]
            if args.ollama_think:
                cmd += ["--ollama-think", args.ollama_think]
            if args.temperature is not None:
                cmd += ["--temperature", str(args.temperature)]
            start = time.monotonic()
            with (directory / "console.log").open("wb") as stream:
                rc = subprocess.run(cmd, stdout=stream, stderr=subprocess.STDOUT).returncode
            elapsed = time.monotonic() - start
            records = list(directory.glob("*/benchmark.json"))
            data = json.loads(records[0].read_text(encoding="utf-8")) if len(records) == 1 else {}
            ok = rc == 0 and len(records) == 1 and data.get("qualification") is True and verified(data, case, elapsed, records[0].parent)
            runs.append(dict(roles=role_timings(data), passed=ok, seconds=round(elapsed, 4), exit=rc,
                             last=(data.get("stages") or [{}])[-1].get("stage")))
            try:
                current = environment(args)
            except (OSError, ValueError, KeyError, TypeError):
                current = None
            if current != report["environment"]:
                runs[-1]["passed"] = False
                report["error"] = ("Qualification environment changed during the series." if current
                                   else "Cannot confirm qualification environment after the run.")
                atomic(root / "results.json", report)
                raise SystemExit(report["error"])
            atomic(root / "results.json", report)
            print(case, i+1, {k: v for k, v in runs[-1].items() if k != "roles"}, flush=True)
            if not ok:
                if args.fail_fast:
                    return 1
                break
    report["passed"] = all(len(report["cases"][case]) == count and
                           all(r["passed"] for r in report["cases"][case])
                           for case, count in (("words", 5), ("habits", 3)))
    atomic(root / "results.json", report)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
