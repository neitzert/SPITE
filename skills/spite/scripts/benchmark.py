"""Opt-in live pipeline benchmark using synthetic saved pages and a fresh workspace."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spite_providers as providers

RUNNER = Path(__file__).resolve().with_name("spite.py")
MANUAL = """Saved page: https://quillmetric.example/help
Quillmetric desktop utility, public manual.

This command-line program reports a word count. Feed it a UTF-8 document through standard input.
A complete document may span many lines. There are no network operations, settings, named files,
persistent data, imports or exports.

Any run of one or more whitespace characters separates neighboring words. This includes tabs and
line breaks. Blank space at the edges contributes nothing. Punctuation inside a token stays attached.
Text consisting only of whitespace, or a completely empty stream (length 0), has a count of zero.

On success the utility prints the base-ten count followed by a single newline to standard output,
leaves standard error empty and returns status zero. If any argument is provided, the program refuses
to process the document. It prints a nonempty usage explanation to standard error, leaves standard
output empty, and exits with status two. Nothing else is specified for malformed input.
"""


def stages(root, args):
    target = "quillmetric" if args.case == "words" else "demo"
    local = ["--local-only"] if args.provider in providers.LOCAL else []
    if target == "demo":
        pages = RUNNER.parent.parent / "assets" / "demo-target"
        yield ["demo", target, *local]
        note = ("Rewrite all source wording. Preserve the CLI behavior, exit codes, rolling seven-day "
                "gap rule and exact approved v2 interchange contract. Keep every checklist ID.")
    else:
        pages = root / "pages"
        if not args.resume:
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
                "UTF-8 stdin, whitespace splitting, punctuation and blank input. Require decimal count plus "
                "newline on stdout, silent stderr and status 0. With arguments do not read stdin, show usage "
                "on stderr, leave stdout empty and return 2. Omit invented executable names. "
                "Use a compact contract table or bullet list with stdin, stdout, stderr and status. "
                "Keep each checklist item under eight words. Rewrite in fewer than 140 words total.")
    for role, model in args.role:
        yield ["config", target, "--role", role, "--model", model]
    yield ["config", target, "--effective"]
    yield ["survey", target, "--from-dir", str(pages)]
    yield ["partition", target]
    yield ["review", target, "--note", note, "--corrections", str(args.corrections), *(["--direct-review"] if args.direct_review else [])]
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


def checkpoint(root, report):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=root, delete=False) as stream:
        json.dump(report, stream, indent=2)
        stream.write("\n")
    os.replace(stream.name, root / "benchmark.json")


def files_in_run(root):
    return set((root / ".spite").glob("*/sessions/*/metrics.json"))


def fixture_digest(root, case):
    pages = root / "pages" if case == "words" else RUNNER.parent.parent / "assets/demo-target"
    hashed = hashlib.sha256()
    for path in sorted(pages.rglob("*")):
        if path.is_file():
            hashed.update(path.relative_to(pages).as_posix().encode())
            hashed.update(hashlib.sha256(path.read_bytes()).digest())
    return hashed.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    where = parser.add_mutually_exclusive_group(required=True)
    where.add_argument("--out", type=Path)
    where.add_argument("--resume", type=Path, help="retry the first incomplete stage of a trusted benchmark")
    parser.add_argument("--stop-after", choices=("survey", "partition", "review", "freeze", "build", "test", "emit"))
    parser.add_argument("--provider", choices=("claude", *providers.CATALOG), default="ollama",
                        help="Ollama stays local. Other providers may send data externally and incur costs.")
    parser.add_argument("--model", required=True, help="model for all roles without an override")
    parser.add_argument("--role", nargs=2, action="append", default=[], metavar=("ROLE", "MODEL"))
    parser.add_argument("--case", choices=["words", "habits"], default="words")
    parser.add_argument("--direct-review", action="store_true")
    parser.add_argument("--corrections", type=int, choices=(0, 1, 2), default=1)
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
    if args.resume:
        root = args.resume.resolve(strict=True)
    else:
        args.out.mkdir(parents=True, exist_ok=True)
        root = Path(tempfile.mkdtemp(prefix=args.case + "-", dir=args.out.resolve()))
    print("Workspace", root, flush=True)
    env = dict(os.environ, SPITE_PROVIDER="", SPITE_MODEL="", PYTHONUTF8="1")
    plan = list(stages(root, args))
    route = "claude"
    if args.provider != "claude":
        try:
            route = providers.CATALOG[args.provider].address(args.model)
        except ValueError as exc:
            parser.error(str(exc))
        if args.provider == "codex":
            route += os.environ["SPITE_CODEX_IMAGE"]
    identity = {"schema": 2, "route_sha256": hashlib.sha256(route.encode()).hexdigest(), "case": args.case, "provider": args.provider, "model": args.model,
                "roles": dict(args.role), "role_order": [name for name, _ in args.role],
                "fixture_sha256": fixture_digest(root, args.case)}
    if args.resume:
        report = json.loads((root / "benchmark.json").read_text(encoding="utf-8"))
        if any(report.get(k) != v for k, v in identity.items()):
            parser.error("resume requires the original case, provider, endpoint, model, ordered roles and saved pages")
        if report["passed"]:
            parser.error("this run already passed")
        start_at = report["next_stage"]
        if not isinstance(start_at, int) or not 0 <= start_at < len(plan):
            parser.error("invalid checkpoint")
        if start_at:
            target = "demo" if args.case == "habits" else "quillmetric"
            cfg = json.loads((root / f"spite-{target}-dirty/spite.json").read_text(encoding="utf-8"))
            for side in ("dirty", "clean"):
                if cfg.get(side + "_provider") != args.provider or cfg.get(side + "_model") != args.model:
                    parser.error("workspace routing changed")
            if bool(cfg.get("local_only")) != (args.provider in providers.LOCAL):
                parser.error("workspace local-only policy changed")
            for role, settings in cfg.get("roles", {}).items():
                if settings != {"model": dict(args.role).get(role)}:
                    parser.error("workspace role overrides changed")
            if start_at > max(i for i, c in enumerate(plan) if c[0] == "config"):
                if set(cfg.get("roles", {})) != set(dict(args.role)):
                    parser.error("missing workspace role overrides")
    else:
        start_at = 0
        report = {**identity, "stages": [], "passed": False, "next_stage": 0}
    report.update(direct_review=args.direct_review, corrections=args.corrections, max_requests=None if args.provider == "claude" else args.max_requests, timeout=args.timeout)
    checkpoint(root, report)
    for index in range(start_at, len(plan)):
        cmd = plan[index]
        print("Running", cmd[0], flush=True)
        previous = files_in_run(root)
        flags = ["--provider", args.provider, "--model", args.model] if cmd[0] in ("init", "demo") else []
        start = time.monotonic()
        limits = [] if args.provider == "claude" else ["--max-requests", str(args.max_requests)]
        result = subprocess.run([sys.executable, "-I", str(RUNNER), "--root", str(root),
                                 "--timeout", str(args.timeout), *limits, *flags, *cmd], env=env)
        report["stages"].append({"stage": cmd[0], "seconds": round(time.monotonic() - start, 2),
                                 "exit": result.returncode, "index": index,
                                 "sessions": [json.loads(p.read_text(encoding="utf-8"))
                                              for p in sorted(files_in_run(root) - previous)]})
        report["next_stage"] = index if result.returncode else index + 1
        if cmd[0] == "review":
            report["review_rounds"] = review_metrics(root, args.case)
        report["passed"] = cmd[0] == "verify" and result.returncode == 0
        checkpoint(root, report)
        if result.returncode:
            return result.returncode
        if args.stop_after == cmd[0]:
            print("Paused. Resume with --resume and the same case, provider and role assignments.")
            return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
