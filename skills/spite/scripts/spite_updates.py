"""Approved, complete saved-page snapshots for release updates."""
import ast
import csv
import json
import re
import secrets
from pathlib import Path
import shutil
import tempfile

import spite_checks as checks
from spite_optimize import atomic
import spite_roadmap as roadmap


def latest_file(folder, pattern):
    candidates = [(json.loads(p.read_bytes())["seq"], p) for p in folder.glob(pattern)]
    if not candidates:
        raise SystemExit("Missing release record.")
    return max(candidates)[1]


def released_inputs(ctx, release_hash):
    export = ctx.clean / "provenance"
    records = export / "records"
    if not checks.verify_bundle(export)[0]:
        raise SystemExit("The previous release export must verify before planning.")
    if checks.sha256_file(latest_file(records, "clean-11-emit-*.json")) != release_hash:
        raise SystemExit("The export does not match the current release.")
    history = sorted((json.loads(p.read_bytes()) for p in records.glob("dirty-*.json")),
                     key=lambda r: r["seq"], reverse=True)
    # Walk back from the released freeze. Later research is not part of this release.
    cursor = float("inf")
    for step in ("freeze", "review", "partition", "survey"):
        row = next((r for r in history if r["seq"] < cursor and r["step"] == step
                    and r["result"] == "pass"), None)
        if not row:
            raise SystemExit("Incomplete release history for saved inputs.")
        cursor = row["seq"]
    old = {f["path"][11:]: f["sha256"] for f in row["outputs"] if f["path"].startswith("survey/raw/")}
    if not old:
        raise SystemExit("The released survey has no saved inputs. Use the manual update workflow.")
    observations = next((f["sha256"] for f in row["outputs"] if f["path"] == "survey/observations.md"), None)
    if not observations:
        raise SystemExit("No recorded observation log for this release.")
    return old, observations


def plan(ctx, release_hash):
    source = Path(ctx.args.from_dir)
    for repo in (ctx.clean, ctx.dirty, ctx.root / ".spite"):
        if source.resolve().is_relative_to(repo.resolve()) or repo.resolve().is_relative_to(source.resolve()):
            raise SystemExit("Choose a dedicated input directory outside the workspace repositories.")
    before, observations = released_inputs(ctx, release_hash)
    after = roadmap.inventory(source)
    if not after:
        raise SystemExit("An empty snapshot cannot support a survey.")
    counts = {key: len(paths) for key, paths in roadmap.compare(before, after).items()}
    pin = checks.snapshot_digest(after)
    return {"observations_sha256": observations, "changes": counts, "snapshot_sha256": pin, "release_sha256": release_hash,
            "approval": checks.snapshot_digest([release_hash, pin])}


def check_observations(ctx, name, expected):
    folder = ctx.dirty / "survey"
    path = folder / name
    if (not folder.is_dir() or roadmap.linked(folder) or not path.is_file() or roadmap.linked(path)
            or path.stat().st_nlink != 1 or checks.sha256_file(path) != expected):
        raise SystemExit("Observation log differs from the released survey. Restore the released log.")


def recover_swap(ctx, expected):
    """Recover an interrupted pair of directory renames. Never trust a journal path."""
    marker = ctx.state / "survey-swap.json"
    if not marker.exists():
        return False
    if roadmap.linked(marker) or marker.stat().st_nlink != 1:
        raise SystemExit("Linked update journal. Inspect the workspace.")
    state = json.loads(marker.read_bytes())
    name = state.get("backup", "")
    if state.get("snapshot") != expected or not re.fullmatch(r"update-[a-z0-9_]{8}", name):
        raise SystemExit("Survey journal does not match the approved snapshot.")
    archive = ctx.dirty / "set-aside"
    old = archive / name / "survey"
    current = ctx.dirty / "survey"
    for folder in (archive, old.parent, old, current):
        if folder.is_symlink() or (folder.exists() and (roadmap.linked(folder) or not folder.is_dir())):
            raise SystemExit("Unexpected survey recovery path.")
    if not current.exists():
        if not old.exists() or checks.snapshot_digest(roadmap.inventory(old)) != state["previous"]:
            raise SystemExit("Cannot safely restore the previous survey. Inspect the archive.")
        old.rename(current)
    elif old.exists():
        if checks.snapshot_digest(roadmap.inventory(current)) != state["staged"]:
            raise SystemExit("Replacement survey changed during recovery. Inspect both copies.")
        return True
    marker.unlink()
    return False


def test_evidence(folder):
    """Fingerprint executable Python test bodies by citation, ignoring labels and commentary."""
    evidence = {}
    for path in sorted(folder.rglob("*")):
        if "__pycache__" in path.parts or not path.is_file():
            continue
        if roadmap.linked(path) or path.stat().st_nlink != 1:
            raise SystemExit("Unsafe test file in update.")
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        if path.suffix != ".py":
            # Other test languages are tracked at file granularity.
            code = [line.strip() for line in text.splitlines()
                    if line.strip() and not line.lstrip().startswith(("#", "//", "/*", "*", "--"))]
            if code:
                add_evidence(evidence, text, checks.CITED_ID.sub("ID", "\n".join(code)))
            continue
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        lines = text.splitlines()
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) or not node.name.startswith("test"):
                continue
            if not any(isinstance(n, ast.Assert) or
                       (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                        and (n.func.attr.startswith("assert") or n.func.attr in ("raises", "fail")))
                       for n in ast.walk(node)):
                continue
            start = node.lineno - 1
            while start and lines[start-1].lstrip().startswith("#"):
                start -= 1
            citations = "\n".join(lines[start:node.end_lineno])
            node.name = "test"
            if ast.get_docstring(node) is not None:
                node.body.pop(0)
            add_evidence(evidence, citations, ast.dump(node, include_attributes=False))
    return {key: sorted(values) for key, values in evidence.items()}


def add_evidence(evidence, text, body):
    fingerprint = checks.snapshot_digest(body)
    for key in {"all"} | {"C" + n for n in checks.CITED_ID.findall(text)}:
        evidence.setdefault(key, set()).add(fingerprint)


def missing_changes(before, after, impact):
    old = set(before.get("all", []))
    return sorted(key for key in impact["added"] + impact["changed"]
                  if not set(after.get(key, [])) - old)


def capture_tests(ctx, api):
    tests = ctx.clean / "tests"
    test = api.latest_record(ctx.clean, "test")
    if not test or test["result"] != "pass":
        raise SystemExit("The previous passing test record is required.")
    expected = {item["path"][6:]: item["sha256"] for item in test["inputs"]
                if item["path"].startswith("tests/")}
    actual = {p.relative_to(tests).as_posix(): checks.sha256_file(p) for p in tests.rglob("*")
              if p.is_file() and "__pycache__" not in p.parts}
    if not expected or expected != actual:
        raise SystemExit("Restore the previously tested files before opening an update.")
    return test_evidence(tests)


def recover_cycle(ctx, api):
    if ctx.args.preview or ctx.args.from_dir or ctx.args.expect is not None:
        raise SystemExit("Use update --recover on its own.")
    cycle = api.update_cycle(ctx)
    if not cycle:
        raise SystemExit("No active cycle. If opening was interrupted, repeat the original update command.")
    start = api.latest_record(ctx.dirty, "update-start")
    if not start or start["checks"].get("previous_release_record_sha256") != cycle["prior_release_record_sha256"]:
        raise SystemExit("Update does not match the recorded prior release.")
    if (ctx.state / "survey-swap.json").exists():
        pin = cycle.get("snapshot_sha256")
        if not pin or pin != start["checks"].get("snapshot_sha256"):
            raise SystemExit("Invalid recovery snapshot.")
        recover_swap(ctx, pin)
        print("Survey directory recovered. Retry survey with the approved saved pages.")
        return
    release = api.latest_record(ctx.clean, "emit")
    if (not release or release["result"] != "pass" or
            release["checks"].get("previous_release_record_sha256") != cycle["prior_release_record_sha256"]
            or release["checks"].get("update_number") != cycle["number"]):
        raise SystemExit("No committed update to close. Continue the active cycle.")
    api.require_untouched_clean(ctx)
    export = ctx.clean / "provenance"
    record = latest_file(ctx.clean / "records", "11-emit-*.json")
    if (not checks.verify_bundle(export)[0] or
            checks.sha256_file(record) != checks.sha256_file(export / "records" / ("clean-" + record.name))):
        raise SystemExit("Cannot close an unverified update.")
    if api.changed_paths(ctx.dirty):
        raise SystemExit("Inspect pending research changes before closing the cycle.")
    cfg = dict(ctx.cfg)
    del cfg["update_cycle"]
    atomic(ctx.dirty / "spite.json", cfg)
    ctx._cfg = None
    api.commit(ctx.dirty, "release recorded after interrupted update")
    print("Verified release. Update closed without repeating emit.")


def record_start(ctx, api, cfg, fields):
    """A completed start record is the durable intent if the config write is interrupted."""
    previous = api.latest_record(ctx.dirty, "update-start")
    prior = fields["previous_release_record_sha256"]
    if previous and previous["checks"].get("previous_release_record_sha256") == prior:
        if previous["checks"] != fields or previous["result"] != "pass":
            raise SystemExit("Interrupted update differs from this request. Restore the original inputs.")
        cfg["update_cycle"]["started"] = previous["date"]
    else:
        api.write_record(ctx.dirty, "update-start", "dirty", ["spec/frozen-spec.md"],
                         ["spec/baseline-spec.md", "survey/baseline-observations.md"],
                         fields, "pass", other=ctx.clean)
    atomic(ctx.dirty / "spite.json", cfg)
    ctx._cfg = None


def install(ctx, expected, header):
    """Stage a replacement and preserve the original survey outside role access."""
    source = Path(ctx.args.from_dir)
    pages = roadmap.inventory(source)
    if checks.snapshot_digest(pages) != expected:
        raise SystemExit("Saved pages differ from the approved snapshot. Restore the approved files.")
    if recover_swap(ctx, expected):
        (ctx.state / "survey-swap.json").unlink()
        return
    current = ctx.dirty / "survey"
    archive = ctx.dirty / "set-aside"
    if roadmap.linked(current) or (archive.exists() and roadmap.linked(archive)):
        raise SystemExit("Unexpected link at survey or archive root.")
    baseline = current / "baseline-observations.md"
    if baseline.exists() and (roadmap.linked(baseline) or baseline.stat().st_nlink != 1):
        raise SystemExit("Invalid survey baseline.")
    archive.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=archive, prefix="stage-") as directory:
        staged = Path(directory) / "survey"
        for name in pages:
            dest = staged / "raw" / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / name, dest)
        if roadmap.inventory(staged / "raw") != pages or roadmap.inventory(source) != pages:
            raise SystemExit("Saved inputs changed during staging.")
        if baseline.is_file():
            shutil.copyfile(baseline, staged / baseline.name)
        with (staged / "sources.csv").open("w", encoding="utf-8", newline="") as out:
            csv.writer(out, lineterminator="\n").writerow(header)
        backup = archive / ("update-" + secrets.token_hex(4)) / "survey"
        backup.parent.mkdir()
        marker = ctx.state / "survey-swap.json"
        atomic(marker, dict(backup=backup.parent.name, snapshot=expected,
                            previous=checks.snapshot_digest(roadmap.inventory(current)),
                            staged=checks.snapshot_digest(roadmap.inventory(staged))))
        current.rename(backup)
        try:
            staged.rename(current)
        except BaseException:
            backup.rename(current)
            marker.unlink()
            raise
        marker.unlink()


def interrupted_start(ctx, api):
    """Match durable update intent to a completed release when no cycle is open."""
    if api.update_cycle(ctx):
        return False
    start = api.latest_record(ctx.dirty, "update-start")
    if not start:
        return False
    prior = start["checks"].get("previous_release_record_sha256")
    number = start["checks"].get("update_number")
    return not (prior and number and any(
        row["result"] == "pass" and row["checks"].get("previous_release_record_sha256") == prior
        and row["checks"].get("update_number") == number for row in api.records_of(ctx.clean, "emit")))


def require_started(ctx, api):
    if interrupted_start(ctx, api):
        raise SystemExit("Update opening was interrupted. Repeat the original update command with the same inputs.")


def require_stage(ctx, api, stage):
    cycle = api.update_cycle(ctx)
    if not cycle:
        require_started(ctx, api)
        return None
    start = api.latest_record(ctx.dirty, "update-start")
    if not start or start["checks"].get("update_number") != cycle["number"]:
        raise SystemExit("Update start record does not match the active cycle.")
    pin = start["checks"].get("snapshot_sha256")
    if pin != cycle.get("snapshot_sha256"):
        raise SystemExit("Saved-input approval changed after update start.")
    if not pin:
        return None
    if "test_evidence_sha256" in start["checks"] and checks.snapshot_digest(
            cycle.get("test_evidence")) != start["checks"]["test_evidence_sha256"]:
        raise SystemExit("Update test baseline has changed.")
    baseline = ctx.dirty / "spec/baseline-spec.md"
    if (not baseline.is_file() or roadmap.linked(baseline)
            or checks.sha256_file(baseline) != start["checks"]["previous_frozen_spec_sha256"]):
        raise SystemExit("Previous release baseline is missing or changed.")
    if stage == "survey":
        recover_swap(ctx, pin)
    check_observations(ctx, "baseline-observations.md", start["checks"]["observations_sha256"])
    if stage == "survey":
        if not ctx.args.from_dir or ctx.args.set_aside:
            raise SystemExit("This update requires survey --from-dir with the approved saved pages.")
        return pin
    if checks.snapshot_digest(roadmap.inventory(ctx.dirty / "survey/raw")) != pin:
        raise SystemExit("Saved inputs have changed. Repeat survey with the approved snapshot.")
    cursor = start["seq"]
    for step in ("survey", "partition", "review", "freeze"):
        if step == stage:
            break
        record = api.latest_record(ctx.dirty, step)
        if not record or record["seq"] <= cursor or record["result"] != "pass":
            raise SystemExit(f"This update requires a fresh passing {step}.")
        if step == "survey":
            for entry in record["outputs"]:
                if entry["path"] in ("survey/observations.md", "survey/sources.csv", "survey/changes.md"):
                    path = ctx.dirty / entry["path"]
                    if not path.is_file() or roadmap.linked(path) or checks.sha256_file(path) != entry["sha256"]:
                        raise SystemExit("The approved survey changed. Repeat survey before continuing.")
        cursor = record["seq"]
    return pin
