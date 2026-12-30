"""Opt-in local qualification on fresh synthetic workspaces, with no human gate overrides."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from spite_optimize import atomic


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
    parser.add_argument("--temperature", type=float)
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
    for case, count in (("words", 5), ("habits", 3)):
        report["cases"][case] = runs = []
        for i in range(count):
            directory = root / f"{case}-{i+1}"
            directory.mkdir()
            cmd = [sys.executable, "-I", str(Path(__file__).with_name("benchmark.py")),
                   "--provider", "ollama-native", "--model", args.model, "--role", "auditor", args.auditor,
                   "--case", case, "--out", str(directory), "--tuning", str(args.tuning),
                   "--timeout", str(args.timeout), "--direct-review", "--corrections", "2", "--emit-retries", "1", "--interface-retries", "1"]
            for key, model in args.role:
                cmd += ["--role", key, model]
            if args.build_max_tokens is not None:
                cmd += ["--build-max-tokens", str(args.build_max_tokens)]
            if args.max_tokens is not None:
                cmd += ["--max-tokens", str(args.max_tokens)]
            if args.temperature is not None:
                cmd += ["--temperature", str(args.temperature)]
            start = time.monotonic()
            with (directory / "console.log").open("wb") as stream:
                rc = subprocess.run(cmd, stdout=stream, stderr=subprocess.STDOUT).returncode
            elapsed = round(time.monotonic() - start, 2)
            records = list(directory.glob("*/benchmark.json"))
            data = json.loads(records[0].read_text(encoding="utf-8")) if len(records) == 1 else {}
            ok = rc == 0 and data.get("passed") is True and (case != "words" or elapsed < 900)
            runs.append(dict(passed=ok, seconds=elapsed, exit=rc,
                             last=(data.get("stages") or [{}])[-1].get("stage")))
            atomic(root / "results.json", report)
            print(case, i+1, runs[-1], flush=True)
            if not ok:
                break
    report["passed"] = all(len(report["cases"][case]) == count and
                           all(r["passed"] for r in report["cases"][case])
                           for case, count in (("words", 5), ("habits", 3)))
    atomic(root / "results.json", report)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
