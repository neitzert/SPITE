"""Local isolation controls and evidence for SPITE. Never export model or workspace data."""
import argparse
import hashlib
import html
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import spite_guard as guard
import spite_providers as providers
from spite_hardware import hardware
from spite_optimize import atomic


def limits(cpus, memory_mb):
    if (type(cpus) not in (int, float) or not math.isfinite(cpus) or not 0.1 <= cpus <= 1024
            or type(memory_mb) is not int or not 128 <= memory_mb <= 1048576):
        raise ValueError("use 0.1 to 1024 CPUs and 128 to 1048576 MiB")
    return ["--cpus", str(cpus), "--memory", f"{memory_mb}m", "--pids-limit", "128"]


def defaults():
    return dict(cpus=1, memory_mb=1024, setup_network="none", min_free_vram=0, roles={}, context={}, residency={})


def validate(data, roles):
    if not isinstance(data, dict) or set(data) != set(defaults()):
        raise ValueError("invalid isolation settings")
    limits(data["cpus"], data["memory_mb"])
    if data["setup_network"] not in ("none", "bridge"):
        raise ValueError("invalid setup network")
    if type(data["min_free_vram"]) is not int or data["min_free_vram"] < 0:
        raise ValueError("invalid minimum free GPU memory")
    if not isinstance(data["roles"], dict):
        raise ValueError("invalid role settings")
    for role, mode in data["roles"].items():
        if role not in roles or mode not in ("local", "provider", "web"):
            raise ValueError("expected ROLE=local, ROLE=provider or ROLE=web")
        if mode == "web" and role not in ("survey", "scout"):
            raise ValueError("only survey and scout support web tools")
    for key, low, high in (("context", 512, 1048576), ("residency", 0, 3600)):
        if not isinstance(data[key], dict) or any(
                role not in roles or type(value) is not int or not low <= value <= high
                for role, value in data[key].items()):
            raise ValueError(f"invalid role {key}")
    return data


def fingerprint(cfg):
    return hashlib.sha256(json.dumps(cfg, sort_keys=True).encode()).hexdigest()


def recommend():
    host = hardware()
    return dict(cpus=max(1, min(4, (host["cpu_count"] or 2) // 2)),
                memory_mb=max(128, min(4096, (host["ram_mib"] or 8192) // 8)),
                min_free_vram=max((g["total_mib"] // 10 for g in host["gpus"]), default=0))


def settings(ctx, roles):
    path = ctx.state / "isolation.json"
    try:
        if path.is_symlink() or (path.exists() and path.stat().st_nlink != 1):
            raise ValueError("invalid isolation settings file")
        if not path.exists():
            return defaults()
        return validate(json.loads(path.read_text(encoding="utf-8")), roles)
    except (OSError, ValueError, TypeError, OverflowError) as exc:
        raise SystemExit("Cannot load isolation settings. Check isolation.json.") from exc


def enforce(cfg, role, provider, tools):
    mode = cfg["roles"].get(role, "web" if role in ("survey", "scout") else "provider")
    if mode == "local" and provider not in providers.LOCAL:
        raise SystemExit(f"{role} requires local Ollama")
    if mode != "web" and set(tools) & {"WebFetch", "WebSearch"}:
        raise SystemExit(f"web tools are disabled for {role}. Use saved pages.")
    minimum = cfg["min_free_vram"]
    if minimum and provider in providers.LOCAL:
        if not any(g["free_mib"] >= minimum for g in hardware()["gpus"]):
            raise SystemExit("GPU headroom unavailable. Wait or adjust --min-free-vram.")
    return mode


def configure(ctx, api):
    args = ctx.args
    if not (ctx.dirty / "spite.json").is_file():
        api.die("initialize the workspace first")
    cfg = settings(ctx, api.ROLES)
    for name in ("cpus", "memory_mb", "setup_network", "min_free_vram"):
        if getattr(args, name) is not None:
            cfg[name] = getattr(args, name)
    for value in args.network:
        role, _, mode = value.partition("=")
        cfg["roles"][role] = mode
    for name in ("context", "residency"):
        for value in getattr(args, name):
            role, _, amount = value.partition("=")
            cfg[name][role] = int(amount)
    validate(cfg, api.ROLES)
    atomic(ctx.state / "isolation.json", cfg)
    return cfg


def inspect_records(ctx, api):
    """Check both current record directories. An incomplete workspace cannot earn a release pass."""
    heads, links, tests, sessions = {}, [], [], []
    for side, repo in (("dirty", ctx.dirty), ("clean", ctx.clean)):
        paths = list((repo / "records").glob("*.json"))
        if any(api.spite_roadmap.linked(p) or p.stat().st_nlink != 1 for p in paths):
            raise ValueError("linked record")
        rows = sorted([(json.loads(p.read_bytes()), p) for p in paths], key=lambda pair: pair[0]["seq"])
        prev, hashes = None, set()
        for seq, (rec, p) in enumerate(rows, 1):
            if rec["side"] != side or rec["seq"] != seq or rec["prev_sha256"] != prev:
                raise ValueError("broken chain")
            prev = api.sc.sha256_file(p)
            hashes.add(prev)
            if rec.get("other_side_head_sha256"):
                links.append((side, rec["other_side_head_sha256"]))
            if side == "clean":
                if rec["step"] == "test":
                    tests.append(rec)
                if rec.get("access"):
                    sessions.append(rec["access"])
        heads[side] = hashes
    linked = all(digest in heads["clean" if side == "dirty" else "dirty"] for side, digest in links)
    return bool(all(heads.values()) and links and linked), tests, sessions


def workspace(ctx, api):
    result = {}
    clean, dirty = ctx.clean.resolve(), ctx.dirty.resolve()
    result["separate roots"] = (clean.is_dir() and dirty.is_dir() and clean != dirty
                                and clean not in dirty.parents and dirty not in clean.parents)
    if not result["separate roots"]:
        return result
    chains, tests, sessions = inspect_records(ctx, api)
    current = api.load_json(clean / "spite.json")
    result["current Docker configuration"] = current.get("sandbox", {}).get("kind") == "docker"
    digest = fingerprint(settings(ctx, api.ROLES))
    result["consistent isolation policy"] = bool(tests and sessions) and all(
        a.get("isolation_sha256") == digest for a in sessions + [t["checks"].get("boundary", {}) for t in tests])
    result["record chains and cross-links"] = chains
    spec = clean / "spec/frozen-spec.md"
    result["frozen specification"] = (spec.is_file() and not api.spite_roadmap.linked(spec)
                                      and api.sc.sha256_file(spec) == ctx.frozen_hash())
    result["clean role permissions"] = bool(sessions) and all(
        a.get("web_access") is False and a.get("command_execution") is False for a in sessions)
    result["recorded Docker isolation"] = bool(tests) and all(
        t["checks"].get("boundary", {}).get("kind") == "docker" and
        t["checks"]["boundary"].get("read_only") is True and t["checks"]["boundary"].get("network") == "none" and t["checks"].get("sandboxed") is True
        for t in tests)
    result["latest conformance"] = bool(tests) and tests[-1]["result"] == "pass"
    expected = {f"{side}-{p.name}": api.sc.sha256_file(p)
                for side, repo in (("dirty", dirty), ("clean", clean))
                for p in (repo / "records").glob("*.json")}
    exported = clean / "provenance" / "records"
    result["export matches current history"] = bool(expected) and expected == {
        p.name: api.sc.sha256_file(p) for p in exported.glob("*.json")}
    result["export verification"] = api.sc.verify_bundle(clean / "provenance")[0]
    return result


def synthetic(api, provider, docker, image):
    """Exercise the actual guard, role environment and product snapshot using disposable files."""
    from unittest.mock import patch
    with tempfile.TemporaryDirectory(prefix="spite-isolation-") as folder:
        root = Path(folder)
        ctx = api.Ctx(argparse.Namespace(root=folder, target="synthetic"))
        ctx._cfg = {"clean_dir": "product"}
        clean = ctx.clean
        clean.mkdir()
        ctx.dirty.mkdir()
        marker = os.urandom(16).hex()
        research = ctx.dirty / "research"
        research.write_text(marker)
        (clean / "src").mkdir()
        (clean / "src/product").write_text("ok")
        for path in (".env", "src/.aws/credentials", ".git/config", "records/test.json", "provenance/private"):
            file = clean / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(marker)
        canaries = {"PRIVATE_TOKEN": marker, "AWS_SECRET_ACCESS_KEY": marker, "SPITE_CANARY": marker}
        keys = {p.key for p in providers.CATALOG.values() if p.key}
        with patch.dict(os.environ, {**canaries, **{k: k + marker for k in keys}}):
            env = api.session_env(ctx, "clean")
            scoped = api.provider_env(env.copy(), provider) if provider != "claude" else env
            wanted = providers.CATALOG[provider].key if provider != "claude" else ""
            checks = {"worker credentials": not set(env).intersection(keys | canaries.keys())
                      and set(scoped).intersection(keys) == ({wanted} if wanted else set()),
                      "test launcher credentials": not set(api.scrubbed_env(ctx)).intersection(keys | canaries.keys())}
        def allowed(role, tool, path):
            policy = dict(api.ROLES[role], role=role, tools=["Read", "Write"], deny_dirs=api.ALWAYS_DENY + api.RELEASE_FILES)
            return guard.decide(policy, str(clean), {"tool_name": tool, "tool_input": {"file_path": str(path)}})[0]
        checks["role filesystem"] = (allowed("builder", "Read", clean / "src/product")
                                     and not allowed("tester", "Read", clean / "src/product")
                                     and not allowed("builder", "Write", clean / "tests/test.py")
                                     and not any(allowed("builder", "Read", p) for p in
                                                 (research, clean / ".env", clean / "src/.aws/credentials",
                                                  clean / "records/test.json", clean / "provenance/private")))
        locked = {"spec_lock": {"path": "src/product", "sha256": guard.sha256(str(clean / "src/product"))}}
        checks["frozen input"] = not guard.check_spec_lock(locked, str(clean))
        (clean / "src/product").write_text(marker)
        checks["frozen input"] &= bool(guard.check_spec_lock(locked, str(clean)))
        snapshot = root / "snapshot"
        api.container_snapshot(clean, snapshot)
        checks["snapshot"] = sorted(p.relative_to(snapshot).as_posix() for p in snapshot.rglob("*")
                                    if p.is_file()) == ["src/product"]
        if docker:
            probe = ("import os,pathlib,sys; p=pathlib.Path('/work'); "
                     "ok=(sorted(str(f.relative_to(p)) for f in p.rglob('*') if f.is_file())==['src/product'] "
                     "and os.statvfs(p).f_flag & os.ST_RDONLY "
                     "and os.statvfs('/').f_flag & os.ST_RDONLY and set(os.listdir('/sys/class/net'))=={'lo'} "
                     "and not set(os.environ).intersection(['PRIVATE_TOKEN','AWS_SECRET_ACCESS_KEY','SPITE_CANARY'])); "
                     "print((p/'src/product').read_text()) if ok else sys.exit(1)")
            cmd = api.sandboxed_argv(ctx, {"kind": "docker", "image": image},
                                     ["python", "-I", "-c", probe], "test", snapshot)
            cmd.insert(2, "--pull=never")
            proc = subprocess.run(cmd, capture_output=True, timeout=60, env={**api.scrubbed_env(ctx), **canaries})
            checks["Docker read-only, network and credentials"] = proc.returncode == 0 and proc.stdout.strip() == marker.encode()
        return checks


def run(args, api):
    action = args.action
    try:
        if action == "recommend":
            print(json.dumps(recommend(), indent=2))
            return
        if action == "configure":
            print(json.dumps(configure(api.Ctx(args), api), indent=2))
            return
        if action == "report":
            ctx = api.Ctx(args)
            checks = workspace(ctx, api)
            scope = "workspace evidence"
        else:
            provider = args.provider or "ollama-native"
            args.provider = provider
            if action == "certify" and args.matrix:
                if args.live:
                    api.die("select a single worker for live certification")
                checks = {name: all(synthetic(api, name, False, args.image).values())
                          for name in api.spite_api.PROVIDERS}
                if args.docker:
                    checks["Docker probe"] = all(synthetic(api, provider, True, args.image).values())
                provider = "all adapters"
            else:
                checks = synthetic(api, provider, args.docker, args.image)
            scope = ("Docker and role policy" if args.docker else "role policy only") + " / " + provider
            if action == "certify":
                if args.live:
                    if provider == "claude" or not args.model:
                        api.die("live certification requires an API or container provider and --model")
                    checks["live synthetic worker"] = api.exercise_provider(args)[0]
                    scope += " / live tool exercise"
                else:
                    scope += " / worker not exercised"
        result = dict(schema=1, scope=scope, checks=checks, passed=bool(checks) and all(checks.values()))
        if args.out:
            path = Path(args.out)
            if path.suffix not in (".html", ".json"):
                api.die("choose a new .html or .json file")
            if action == "report" and any(path.resolve().is_relative_to(p.resolve()) for p in (ctx.clean, ctx.dirty)):
                api.die("save reports outside the two repositories")
            with path.open("x", encoding="utf-8") as f:
                if path.suffix == ".html":
                    f.write(dashboard(result))
                else:
                    json.dump(result, f, indent=2)
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            print("SPITE isolation /", scope)
            for name, ok in checks.items():
                print("PASS" if ok else "FAIL", name)
        if not result["passed"]:
            raise SystemExit(1)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError) as exc:
        api.die("isolation check unavailable or invalid input (" + type(exc).__name__ + ")")


def dashboard(data):
    rows = "".join(f"<tr><td>{html.escape(label)}</td><td class='{ok}'>{'PASS' if ok else 'FAIL'}</td></tr>"
                   for label, ok in data["checks"].items())
    return ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>"
            "<meta http-equiv=Content-Security-Policy content=\"default-src 'none';style-src 'unsafe-inline'\">"
            "<title>SPITE isolation</title><style>body{max-width:45rem;margin:6vh auto;padding:1rem;"
            "font:17px system-ui;color:#172734;background:#f6fafb}table{width:100%;border-collapse:collapse}"
            "td{padding:1em;border-bottom:1px solid #ccd9dd;background:white}.True{color:#086440}"
            ".False{color:#a22625}td+td{font-weight:bold;text-align:right}</style>"
            "<h1>SPITE isolation</h1><p>" + html.escape(data["scope"]) + "</p><table>" + rows +
            "</table><p>Only the checks shown were evaluated. This report does not attest to provider retention.</p>")


def register(sub, api):
    group = sub.add_parser("isolation", help="check boundaries and inspect evidence")
    actions = group.add_subparsers(dest="action", required=True)
    for name in ("check", "certify", "report", "configure", "recommend"):
        p = actions.add_parser(name)
        p.set_defaults(standalone=True, fn=lambda args: run(args, api))
        if name == "recommend":
            continue
        if name in ("report", "configure"):
            p.add_argument("target")
        else:
            p.add_argument("--docker", action="store_true", help="exercise the installed Docker test image")
            p.add_argument("--image", default="python:3.12-slim")
        if name == "certify":
            p.add_argument("--provider", choices=api.spite_api.PROVIDERS, default=argparse.SUPPRESS)
            p.add_argument("--model", default=argparse.SUPPRESS)
            p.add_argument("--matrix", action="store_true", help="offline checks for all adapters")
            p.add_argument("--live", action="store_true", help="send a synthetic challenge to the configured worker")
        if name == "configure":
            p.add_argument("--context", action="append", default=[], metavar="ROLE=TOKENS")
            p.add_argument("--residency", action="append", default=[], metavar="ROLE=SECONDS")
            p.add_argument("--network", action="append", default=[], metavar="ROLE=MODE")
            p.add_argument("--cpus", type=float)
            p.add_argument("--memory-mb", type=int)
            p.add_argument("--min-free-vram", type=int, help="minimum free MiB on one NVIDIA GPU before Ollama")
            p.add_argument("--setup-network", choices=("none", "bridge"))
        else:
            p.add_argument("--json", action="store_true")
            p.add_argument("--out", help="new .html or .json report outside product repositories")
