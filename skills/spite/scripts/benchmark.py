"""Opt-in live pipeline benchmark using synthetic saved pages and a fresh workspace."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

RUNNER = Path(__file__).resolve().with_name("spite.py")
MANUAL = """Saved page: https://quillmetric.example/help
Quillmetric desktop utility, public manual.

This command-line program reports a word count. Feed it a UTF-8 document through standard input.
A complete document may span many lines. There are no network operations, settings, named files,
persistent data, imports or exports.

Any run of one or more whitespace characters separates neighboring words. This includes tabs and
line breaks. Blank space at the edges contributes nothing. Punctuation inside a token stays attached.
Text consisting only of whitespace, or an input with zero bytes, has a count of zero.

On success the utility prints the base-ten count followed by a single newline to standard output,
leaves standard error empty and returns status zero. If any argument is provided, the program refuses
to process the document. It prints a nonempty usage explanation to standard error, leaves standard
output empty, and exits with status two. Nothing else is specified for malformed input.
"""


def stages(root, args):
    target = "quillmetric" if args.case == "words" else "demo"
    local = ["--local-only"] if args.provider == "ollama" else []
    if target == "demo":
        pages = RUNNER.parent.parent / "assets" / "demo-target"
        yield ["demo", target, *local]
        note = ("Rewrite all source wording. Preserve the CLI behavior, exit codes, rolling seven-day "
                "gap rule and exact approved v2 interchange contract. Keep every checklist ID.")
    else:
        pages = root / "pages"
        pages.mkdir()
        (pages / "help.md").write_text(MANUAL, encoding="utf-8")
        yield ["init", target, "--name", "Quillmetric", "--url", "https://quillmetric.example",
               "--codename", "spruce", *local]
        yield ["gate", target, "--core-in-code", "Synthetic CLI algorithm for a local integration test",
               "--weeks", "1", "--no-strong-oss", "Fictional benchmark, no market assessment",
               "--paying-users", "None, synthetic test fixture"]
        yield ["terms", target, "--decision", "saved", "--note", "Synthetic benchmark manual"]
        note = ("Under 140 words. Use independent wording. No product names or interop literals. "
                "Include Interchange formats (none) and a numbered conformance checklist. Preserve "
                "UTF-8 stdin, whitespace splitting, punctuation, blank input, stdout, stderr and exit codes.")
    for role, model in args.role:
        yield ["config", target, "--role", role, "--model", model]
    yield ["config", target, "--effective"]
    yield ["survey", target, "--from-dir", str(pages)]
    yield ["partition", target]
    yield ["review", target, "--note", note]
    yield ["freeze", target]
    yield ["build", target]
    yield ["test", target]
    yield ["emit", target, "--name", "LexTally" if target != "demo" else "Tallymark",
           "--license", "Apache-2.0", "--no-name-check"]
    yield ["verify", str(root / ("spite-spruce" if target != "demo" else "spite-tally") / "provenance")]


def review_metrics(root, case):
    # Keep excerpts and session logs private. Only aggregate gate results are comparable.
    target = "demo" if case == "habits" else "quillmetric"
    folder = root / f"spite-{target}-dirty" / "records"
    records = [json.loads(p.read_text(encoding="utf-8")) for p in folder.glob("04-review-*.json")]
    return [{"result": record["result"], "correction": record["checks"]["automatic_correction"],
             "passages": record["checks"]["passage_count"], "failures": record["checks"]["lint_failures"],
             "problems": len(record["checks"]["problems"]), "audit": record["checks"]["second_reader"]}
            for record in sorted(records, key=lambda r: r["seq"])]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--provider", choices=("ollama", "compatible", "openai", "claude"), default="ollama",
                        help="Ollama stays local. Other providers may send data externally and incur costs.")
    parser.add_argument("--model", required=True, help="model for all roles without an override")
    parser.add_argument("--role", nargs=2, action="append", default=[], metavar=("ROLE", "MODEL"))
    parser.add_argument("--case", choices=["words", "habits"], default="words")
    parser.add_argument("--max-requests", type=int, default=24)
    parser.add_argument("--timeout", type=int, default=600, help="seconds per model session")
    args = parser.parse_args()
    if min(args.max_requests, args.timeout) < 1:
        parser.error("limits must be positive")
    if len(dict(args.role)) != len(args.role):
        parser.error("assign each role only once")
    for role, _ in args.role:
        if role not in ("survey", "partition", "reviewer", "auditor", "identify", "builder", "tester", "emit"):
            parser.error(f"unknown benchmark role: {role}")
    args.out.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix=args.case + "-", dir=args.out.resolve()))
    print("Workspace", root, flush=True)
    env = dict(os.environ, SPITE_PROVIDER="", SPITE_MODEL="", PYTHONUTF8="1")
    report = {"case": args.case, "provider": args.provider, "model": args.model, "roles": dict(args.role),
              "max_requests": None if args.provider == "claude" else args.max_requests, "timeout": args.timeout, "stages": [], "passed": False}
    for cmd in stages(root, args):
        print("Running", cmd[0], flush=True)
        flags = ["--provider", args.provider, "--model", args.model] if cmd[0] in ("init", "demo") else []
        start = time.monotonic()
        limits = [] if args.provider == "claude" else ["--max-requests", str(args.max_requests)]
        result = subprocess.run([sys.executable, "-I", str(RUNNER), "--root", str(root),
                                 "--timeout", str(args.timeout), *limits, *flags, *cmd], env=env)
        report["stages"].append({"stage": cmd[0], "seconds": round(time.monotonic() - start, 2),
                                 "exit": result.returncode})
        if cmd[0] == "review":
            report["review_rounds"] = review_metrics(root, args.case)
        report["passed"] = cmd[0] == "verify" and result.returncode == 0
        (root / "benchmark.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        if result.returncode:
            return result.returncode
    return 0


if __name__ == "__main__":
    sys.exit(main())
