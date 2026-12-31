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
import spite_checks as checks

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
    validate = target == "demo" and getattr(args, "qualification", False)
    if target == "demo":
        pages = RUNNER.parent.parent / "assets" / "demo-target"
        yield ["demo", target, *local]
        note = ("Rewrite all source wording. Preserve the CLI behavior, exit codes, rolling seven-day "
                "gap rule and exact approved v2 interchange contract. Replace the jar metaphor, jar.json "
                "and --jar with neutral storage terminology and the flag --store. Keep every checklist ID. "
                "Check the manual before finalizing. Specify all seven operations, the two global overrides, "
                "0/2/3/4 outcomes, ID lifecycle, name limits, date bounds and duplicate handling. "
                "For the count specify the start day if today is empty, the creation cutoff, consecutive "
                "misses and how a forgiven day affects the total. Resolve rolling-window order by walking "
                "backward from the start day. The newest gap may be forgiven. A second gap within six days "
                "of that forgiven date ends the walk. Ignore all pre-creation dates. "
                "Recompute every checklist example from scratch. Draft counts are untrusted. Today "
                "without a completion is excluded entirely. Yesterday can then be forgiven. Count "
                "completed days only. Use concrete short sequences, never vague gaps. Examples with "
                "creation on day 1 and no other dates: completions on days 1,2,3 through day 5 yield 3 "
                "(start on day 4). Days 1,2,4,5 through day 5 yield 4. Days 1,3,5 through day 5 yield 2. "
                "All days 1 to 10 except 2 and 9 yield 8. Both gaps are forgiven because they are seven days apart. "
                "Two consecutive misses stop the walk. Use no named tokens "
                "or metaphors. Include import conflicts, ordering, validation and every v2 field. "
                "Keep --today, check ID [--date DATE], export [--out PATH] with JSON on stdout by "
                "default, and import PATH into a distinct store. Explicitly exclude internal IDs and "
                "counters from export. Keep the local ID sequence h1, h2, ... and never recycle IDs.")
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
                "For a nonempty input with no whitespace, the result is one regardless of length "
                "or embedded punctuation. Check every checklist item against this rule. "
                "Keep each checklist item under eight words. Rewrite in fewer than 140 words total.")
    if validate:
        note += (" In the spec include these exact three assertions, one per line: "
                 + " ".join(checks.HABIT_EXAMPLES)
                 + ". The notation means streak(created day,current day,[completion days])=count. "
                 "Use only this notation for numeric streak examples, including checklist items. "
                 "Do not repeat numeric examples in prose. A completion never resets the gap history.")
    for role, model in args.role:
        yield ["config", target, "--role", role, "--model", model]
    yield ["config", target, "--effective"]
    yield ["survey", target, "--from-dir", str(pages)]
    yield ["partition", target, *(["--note", note] if validate else [])]
    terms = ("h1", "h2", "--store", "--today", "--date", "--out", "format", "version", "exported",
             "habits", "name", "created", "checkins", "stdout") if target == "demo" else ()
    yield ["review", target, "--note", note, "--corrections", str(args.corrections),
           *(["--direct-review"] if args.direct_review else []),
           *(["--check-streaks"] if validate else []),
           *("--require-term=" + term for term in terms)]
    yield ["freeze", target]
    yield ["build", target]
    yield ["test", target]
    yield ["emit", target, "--name", "LexTally" if target != "demo" else "Tallymark",
           "--license", "Apache-2.0", *([] if args.check_name else ["--no-name-check"])]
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


def allow_extra_repair(history, inputs, failures):
    """Continue only while the identical suite and contract show strict improvement."""
    if not inputs or not any(i.get("path", "").startswith("tests/") for i in inputs):
        return False
    return (len(history) >= 2 and failures > 0 and
            all(previous == inputs for previous, _ in history) and
            all(a > b for a, b in zip([n for _, n in history], [n for _, n in history[1:]] + [failures])))


def next_repair(checks, budget, inputs=()):
    """Route only an observed failure. Never infer success from the model's diagnosis."""
    if checks.get("sandboxed") is not True:
        return None
    if checks.get("synthetic_check") == "fail" and budget["implementation"]:
        history = budget.get("history", [])
        if len(history) >= 2 and not allow_extra_repair(history, inputs, checks.get("failed_cases", 0)):
            return None
        return "implementation"
    if (checks.get("synthetic_check") == "pass" and checks.get("diagnosis") == "assertion"
            and not checks.get("problems") and budget["fixture"]):
        if "previous_failures" not in budget or 0 < checks.get("failed_cases", 0) < budget["previous_failures"]:
            return "fixture"
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    where = parser.add_mutually_exclusive_group(required=True)
    where.add_argument("--out", type=Path)
    where.add_argument("--resume", type=Path, help="retry the first incomplete stage of a trusted benchmark")
    parser.add_argument("--stop-after", choices=("survey", "partition", "review", "freeze", "build", "test", "emit"))
    parser.add_argument("--provider", choices=("claude", *providers.CATALOG), default="ollama",
                        help="Ollama stays local. Other providers may send data externally and incur costs.")
    parser.add_argument("--tuning", type=Path, help="native Ollama calibration file")
    parser.add_argument("--model", required=True, help="model for all roles without an override")
    parser.add_argument("--role", nargs=2, action="append", default=[], metavar=("ROLE", "MODEL"))
    parser.add_argument("--case", choices=["words", "habits"], default="words")
    parser.add_argument("--build-max-tokens", type=int, help="response limit for build and test sessions")
    parser.add_argument("--max-tokens", type=int, help="response limit for API models")
    parser.add_argument("--check-name", action="store_true",
                        help="query public package registries for the synthetic release name")
    parser.add_argument("--qualification", action="store_true", help="fresh Docker checks and bounded synthetic recovery")
    parser.add_argument("--auditor-think", choices=("off", "on", "low", "medium", "high"))
    parser.add_argument("--ollama-think", choices=("off", "on", "low", "medium", "high"))
    parser.add_argument("--temperature", type=float)
    parser.add_argument("--interface-retries", type=int, choices=(0, 1, 2), default=0)
    parser.add_argument("--emit-retries", type=int, choices=range(3), default=0)
    parser.add_argument("--direct-review", action="store_true")
    parser.add_argument("--corrections", type=int, choices=(0, 1, 2), default=1)
    parser.add_argument("--max-requests", type=int, default=24)
    parser.add_argument("--timeout", type=int, default=600, help="seconds per model session")
    args = parser.parse_args()
    if args.build_max_tokens is not None and args.build_max_tokens < 1:
        parser.error("--build-max-tokens must be positive")
    if args.max_tokens is not None and args.max_tokens < 1:
        parser.error("--max-tokens must be positive")
    if (args.ollama_think or args.auditor_think) and args.provider != "ollama-native":
        parser.error("--ollama-think requires ollama-native")
    if args.temperature is not None and (args.provider != "ollama-native" or not 0 <= args.temperature <= 2):
        parser.error("--temperature requires ollama-native and a value between 0 and 2")
    if min(args.max_requests, args.timeout) < 1:
        parser.error("limits must be positive")
    if len(dict(args.role)) != len(args.role):
        parser.error("assign each role only once")
    for role, _ in args.role:
        if role not in ("survey", "partition", "reviewer", "auditor", "identify", "builder", "tester", "emit"):
            parser.error(f"unknown benchmark role: {role}")
    if args.qualification and args.resume:
        parser.error("qualification requires a fresh workspace")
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
        if args.provider in ("codex", "opencode"):
            route += os.environ["SPITE_" + args.provider.upper() + "_IMAGE"]
    identity = {"schema": 2, "route_sha256": hashlib.sha256(route.encode()).hexdigest(), "case": args.case, "provider": args.provider, "model": args.model,
                "roles": dict(args.role), "role_order": [name for name, _ in args.role],
                "fixture_sha256": fixture_digest(root, args.case)}
    if args.qualification:
        identity["qualification"] = True
    identity["auditor_think"] = args.auditor_think
    identity["ollama_think"] = args.ollama_think
    identity["check_name"] = args.check_name
    if args.max_tokens is not None or args.build_max_tokens is not None:
        if args.provider in ("claude", "codex", "opencode"):
            parser.error("--max-tokens requires an API model")
        identity.update(max_tokens=args.max_tokens, build_max_tokens=args.build_max_tokens)
    if args.temperature is not None:
        identity["temperature"] = args.temperature
    if args.tuning:
        if args.provider != "ollama-native":
            parser.error("--tuning requires ollama-native")
        identity["tuning_sha256"] = hashlib.sha256(args.tuning.read_bytes()).hexdigest()
    if args.resume:
        report = json.loads((root / "benchmark.json").read_text(encoding="utf-8"))
        if (report.get("max_tokens") != args.max_tokens or
                report.get("build_max_tokens") != args.build_max_tokens):
            parser.error("resume requires the original response limit")
        if report.get("qualification"):
            parser.error("cannot resume qualification")
        if report.get("temperature") != args.temperature:
            parser.error("resume requires the original temperature setting")
        if report.get("tuning_sha256") != identity.get("tuning_sha256") or any(
                report.get(k, False if k == "check_name" else None) != v for k, v in identity.items()):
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
    index = start_at
    repair = None
    budget = {"implementation": 4, "fixture": 2, "history": []}
    interface_retries = args.interface_retries
    previous_interface = None
    emit_retries = args.emit_retries
    initial = {"build", "test"}
    while index < len(plan):
        cmd = list(plan[index])
        if repair in ("interface", "implementation"):
            cmd = ["build", cmd[1], "--fix-interface" if repair == "interface" else "--fix"]
        if args.qualification and cmd[0] == "test":
            cmd += ["--synthetic-check", args.case]
            if repair == "fixture":
                cmd.append("--fix-tests")
        if args.qualification and repair in ("fixture", "implementation"):
            cmd.append("--direct-python")
        if args.qualification and cmd[0] in initial and repair is None:
            initial.remove(cmd[0])
            cmd.append("--direct-python")
        print("Running", cmd[0], flush=True)
        previous = files_in_run(root)
        record_dir = root / ("spite-spruce" if args.case == "words" else "spite-tally") / "records"
        previous_tests = set(record_dir.glob("08-test-*.json"))
        flags = ["--provider", args.provider, "--model", args.model] if cmd[0] in ("init", "demo") else []
        start = time.monotonic()
        limits = [] if args.provider == "claude" else ["--max-requests", str(args.max_requests)]
        limit = args.build_max_tokens if cmd[0] in ("build", "test") and args.build_max_tokens else args.max_tokens
        if limit is not None:
            limits += ["--max-tokens", str(limit)]
        if args.auditor_think:
            limits += ["--auditor-think", args.auditor_think]
        if args.ollama_think:
            limits += ["--ollama-think", args.ollama_think]
        if args.temperature is not None:
            limits += ["--temperature", str(args.temperature)]
        if args.tuning:
            limits += ["--tuning", str(args.tuning.resolve())]
        result = subprocess.run([sys.executable, "-I", str(RUNNER), "--root", str(root),
                                 "--timeout", str(args.timeout), *limits, *flags, *cmd], env=env)
        report["stages"].append({"stage": repair + "-repair" if repair in ("interface", "implementation") else cmd[0],
                                 "repair": repair, "seconds": round(time.monotonic() - start, 2),
                                 "exit": result.returncode, "index": index,
                                 "sessions": [json.loads(p.read_text(encoding="utf-8"))
                                              for p in sorted(files_in_run(root) - previous)]})
        report["next_stage"] = index if result.returncode or repair in ("interface", "implementation") else index + 1
        if cmd[0] == "review":
            report["review_rounds"] = review_metrics(root, args.case)
        report["passed"] = cmd[0] == "verify" and result.returncode == 0
        checkpoint(root, report)
        if repair in ("interface", "implementation") and not result.returncode:
            repair = None
            continue  # Rerun the whole test stage, including the provenance scan.
        repair = None
        if result.returncode:
            if cmd[0] == "test" and (interface_retries or args.qualification):
                scan = root / ".spite" / cmd[1] / "scans/latest.json"
                findings = json.loads(scan.read_text(encoding="utf-8")).get("blocking") if scan.exists() else []
                new_tests = set(record_dir.glob("08-test-*.json")) - previous_tests
                record = json.loads(new_tests.pop().read_text(encoding="utf-8")) if len(new_tests) == 1 else {}
                checks = record.get("checks", {})
                if args.qualification:
                    inputs = record.get("inputs", [])
                    repair = next_repair(checks, budget, inputs)
                    if repair == "implementation":
                        budget["history"].append((inputs, checks.get("failed_cases", 0)))
                    if repair:
                        if repair == "fixture":
                            budget["previous_failures"] = checks.get("failed_cases", 0)
                        budget[repair] -= 1
                        print("Requesting bounded synthetic repair:", repair, flush=True)
                        continue
                if (interface_retries and checks.get("exit_code") == 0 and checks.get("diagnosis") == "provenance"
                        and not checks.get("problems") and findings and findings != previous_interface
                        and all(item["file"] == "INTERFACE.md" for item in findings)):
                    previous_interface = findings
                    interface_retries -= 1
                    repair = "interface"
                    print("Requesting a restricted synthetic interface repair.", flush=True)
                    continue
            if cmd[0] == "emit" and emit_retries:
                target = "demo" if args.case == "habits" else "quillmetric"
                scan = root / ".spite" / target / "scans/latest.json"
                findings = json.loads(scan.read_text(encoding="utf-8")).get("blocking") if scan.exists() else []
                if findings and all(item["file"] == "README.md" or item["file"].startswith("docs/")
                                    for item in findings):
                    emit_retries -= 1
                    print("Retrying only flagged synthetic release documentation.", flush=True)
                    continue
            return result.returncode
        index += 1
        if args.stop_after == cmd[0]:
            print("Paused. Resume with --resume and the same case, provider and role assignments.")
            return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
