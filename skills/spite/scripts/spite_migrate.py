"""Copy a trusted local workspace without modifying its original repositories."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import spite_checks as checks
from spite_optimize import atomic
from spite_roadmap import linked


def git(repo, *args):
    if any(os.getenv(name) for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE",
                                        "GIT_OBJECT_DIRECTORY", "GIT_COMMON_DIR")):
        raise SystemExit("Unset Git repository overrides before migration.")
    return subprocess.run(
        ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-c", "protocol.allow=never",
         "-c", "protocol.file.allow=always", *args], cwd=repo, check=True,
        stdin=subprocess.DEVNULL, capture_output=True).stdout


def ordinary(path):
    if linked(path) or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("linked or nonregular file")
    return path


def inventory(repo):
    if linked(repo) or not (repo / ".git").is_dir() or linked(repo / ".git"):
        raise SystemExit("Migration requires two standalone Git repositories.")
    if git(repo, "status", "--porcelain=v1", "-z", "--untracked-files=normal", "--ignore-submodules=none"):
        raise SystemExit("Inspect uncommitted changes before migrating.")
    files = {}
    for row in git(repo, "ls-files", "--stage", "-z").split(b"\0"):
        if not row:
            continue
        meta, raw = row.split(b"\t", 1)
        name = raw.decode("utf-8")
        rel = Path(name)
        if (meta.split()[0] not in (b"100644", b"100755") or rel.is_absolute() or rel.drive
                or ".." in rel.parts or rel.parts[0].lower() in (".git", ".claude", ".spite")):
            raise SystemExit("Unsupported Git entry or tracked local settings.")
        if any(linked(repo / parent) for parent in rel.parents):
            raise ValueError("linked directory")
        files[name] = checks.sha256_file(ordinary(repo / rel))
    if "spite.json" not in files:
        raise SystemExit("Missing tracked workspace settings.")
    return {"head": git(repo, "rev-parse", "HEAD").decode().strip(), "files": files}


def inspect(ctx, api):
    cfg = ctx.cfg
    if (cfg.get("target") != ctx.target or not cfg.get("clean_dir", "").startswith("spite-")
            or not api.SLUG.fullmatch(cfg["clean_dir"][6:])
            or ctx.clean.name != cfg["clean_dir"] or ctx.clean.resolve() == ctx.dirty.resolve()):
        raise SystemExit("Unsupported workspace layout.")
    if (ctx.state / "survey-swap.json").exists() or api.updates.interrupted_start(ctx, api):
        raise SystemExit("Finish interrupted update recovery in the original workspace first.")
    result = {"dirty": inventory(ctx.dirty), "clean": inventory(ctx.clean), "state": {}}
    blocked = ctx.dirty / ".git/spite-closed-destinations"
    if blocked.exists():
        result["blocked"] = checks.sha256_file(ordinary(blocked))
    for name in ("run.json", "isolation.json", "control.json"):
        path = ctx.state / name
        if path.exists():
            result["state"][name] = checks.sha256_file(ordinary(path))
    api.isolation.settings(ctx, api.ROLES)
    if "run.json" in result["state"]:
        run = api.load_json(ctx.state / "run.json")
        if run.get("schema") != 1 or run["identity"].get("clean") != str(ctx.clean):
            raise SystemExit("Unsupported assisted state or mismatched workspace path.")
        api.spite_run.summary(run)
    valid, _, _ = api.isolation.inspect_records(ctx, api)
    if not valid and any(r.get("other_side_head_sha256") for repo in (ctx.clean, ctx.dirty) for r in api.records_of(repo)):
        raise SystemExit("Cannot verify workspace record links.")
    proof = ctx.clean / "provenance"
    if proof.exists() or any(r["result"] == "pass" for r in api.records_of(ctx.clean, "emit")):
        if not checks.verify_bundle(proof)[0]:
            raise SystemExit("Verify the original release export before migration.")
    return result


def copy_repo(source, dest, snapshot):
    dest.mkdir()
    git(dest, "init", "-q", "-b", "main")
    git(dest, "fetch", "--no-tags", "--no-write-fetch-head", "--no-recurse-submodules",
        str(source.resolve()), "HEAD")
    git(dest, "update-ref", "refs/heads/main", snapshot["head"])
    git(dest, "read-tree", "HEAD")
    info = dest / ".git/info"
    info.mkdir(exist_ok=True)
    with (info / "exclude").open("a", encoding="utf-8") as f:
        f.write("\n.claude/\n.spite/\n")
    for name in snapshot["files"]:
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ordinary(source / name), target)
    if inventory(dest) != snapshot:
        raise SystemExit("Copied Git tree differs from the original.")


def prepare(ctx, api, stage, dest, source):
    dirty, clean = stage / ctx.dirty.name, stage / ctx.clean.name
    copy_repo(ctx.dirty, dirty, source["dirty"])
    copy_repo(ctx.clean, clean, source["clean"])
    for folder in ("survey/raw", "spec", "qa", "records"):
        (dirty / folder).mkdir(parents=True, exist_ok=True)
    for folder in ("spec", "tests", "qa/questions", "qa/answers", "records", "reports"):
        (clean / folder).mkdir(parents=True, exist_ok=True)
    api.install_local_tools(dirty, clean)
    closed = [api.git(repo, "remote", "get-url", "origin").stdout.strip()
              for repo in (api.SKILL_DIR, ctx.clean)]
    if not api.install_dirty_prepush(dirty, closed):
        raise SystemExit("Cannot reinstall the research push guard.")
    if "blocked" in source:
        rel = ".git/spite-closed-destinations"
        previous = ordinary(ctx.dirty / rel).read_text(encoding="utf-8").splitlines()
        current = (dirty / rel).read_text(encoding="utf-8").splitlines()
        (dirty / rel).write_text("".join(line + "\n" for line in sorted(set(previous + current))),
                                 encoding="utf-8", newline="\n")
    cfg = api.load_json(dirty / "spite.json")
    if cfg.get("auto_push") or cfg.get("dirty_backup") or cfg.get("clean_path"):
        cfg.update(auto_push=False, clean_path=None)
        cfg.pop("dirty_backup", None)
        atomic(dirty / "spite.json", cfg)
        git(dirty, "add", "--", "spite.json")
        git(dirty, "commit", "-qm", "Relocate product and disable backups in migrated copy")
    state = stage / ".spite" / ctx.target
    state.mkdir(parents=True)
    for name in source["state"]:
        if name != "run.json":
            shutil.copyfile(ordinary(ctx.state / name), state / name)
            continue
        run = api.load_json(ctx.state / name)
        run["identity"]["clean"] = str(clean)
        run["identity"].setdefault("fallbacks", {})
        for key in ("from_dir", "tuning"):
            run["options"].pop(key, None)
        atomic(state / name, run)
    copied = inspect(api.Ctx(argparse.Namespace(root=stage, target=ctx.target)), api)
    if "run.json" in source["state"]:
        run["identity"]["clean"] = str(dest / clean.name)
        atomic(state / "run.json", run)
    for name, digest in source["state"].items():
        if name != "run.json" and copied["state"].get(name) != digest:
            raise SystemExit("Workspace settings changed during migration.")
    for side in ("dirty", "clean"):
        expected, actual = source[side]["files"].copy(), copied[side]["files"].copy()
        if side == "dirty":
            expected.pop("spite.json")
            actual.pop("spite.json")
        if expected != actual:
            raise SystemExit("Historical evidence changed during migration.")
    atomic(state / "migration.json", {"schema": 1, "original": checks.snapshot_digest(source)})


def migrate(ctx, api):
    dest = Path(ctx.args.to).absolute()
    if not dest.parent.is_dir() or (os.path.lexists(dest) and linked(dest)):
        raise SystemExit("Choose a destination under an existing directory.")
    dest = dest.resolve()
    if any(dest.is_relative_to(p.resolve()) for p in (ctx.root, ctx.clean, ctx.dirty)):
        raise SystemExit("Choose a new root outside the original workspace.")
    source = inspect(ctx, api)
    if ctx.args.check_rollback:
        marker = api.load_json(ordinary(dest / ".spite" / ctx.target / "migration.json"))
        if marker != {"schema": 1, "original": checks.snapshot_digest(source)}:
            raise SystemExit("Original state differs from the migration checkpoint.")
        print("Original checkpoint verified. Use the original --root to roll back. New work stays in the copy.")
        return
    if os.path.lexists(dest):
        raise SystemExit("Migration requires a new destination.")
    if ctx.args.plan:
        print("Ready to copy both Git histories and verified evidence. Remotes and automatic backup stay off.")
        return
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".spite-migrate-") as tmp:
        stage = Path(tmp) / "workspace"
        stage.mkdir(mode=0o700)
        prepare(ctx, api, stage, dest, source)
        if inspect(ctx, api) != source or os.path.lexists(dest):
            raise SystemExit("Source or destination changed during migration.")
        stage.rename(dest)
    print("Verified copy ready. Select its --root explicitly. Supply saved pages and tuning again if needed.")


def command(ctx, api):
    try:
        migrate(ctx, api)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError) as exc:
        raise SystemExit("Migration stopped. Check local files, Git and saved state (" + type(exc).__name__ + ").") from None


def register(add, api):
    p = add("migrate", lambda ctx: command(ctx, api), "verify and migrate a workspace into a new local root")
    p.add_argument("--to", required=True)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--plan", action="store_true")
    mode.add_argument("--check-rollback", action="store_true")
