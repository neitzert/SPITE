"""Assisted runs. Gate records, never the progress file, authorize the next step."""
from contextlib import contextmanager, ExitStack
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from spite_optimize import atomic


@contextmanager
def lock(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as f:
        if not f.tell():
            f.write(b"0")
            f.flush()
        f.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise SystemExit("Another assisted run holds this workspace lock.") from None
        yield


def current(records, step, after=0):
    return max((r for r in records if r["step"] == step and r["seq"] > after),
               key=lambda r: r["seq"], default=None)


def passed(record):
    return record and record["result"] == "pass"


def decide(dirty, clean, mode, pending, pages, retry=False):
    """Only compare sequence numbers inside the same repository."""
    if not passed(current(dirty, "gate")):
        return None, "gate"
    if mode not in ("saved", "live"):
        return None, "terms"
    if pending:
        return None, "qa"
    cursor = (current(dirty, "update-start") or {}).get("seq", 0)
    for step in ("survey", "partition", "review", "freeze"):
        record = current(dirty, step, cursor)
        if not passed(record):
            if step == "freeze":
                if current(dirty, "blind-test", cursor):
                    return None, "review after blind identification"
                return None, step
            if record and not retry:
                return None, "failed " + step
            if step == "survey" and not pages:
                return None, "saved pages required"
            return step, "retry" if record else "ready"
        cursor = record["seq"]
    receipt = current(clean, "spec-received")
    if not passed(receipt) or receipt["checks"].get("sha256") != record["checks"].get("sha256"):
        return None, "check frozen spec receipt"
    cursor = receipt["seq"]
    for step in ("build", "test", "emit"):
        if step == "test":
            for event in ("config", "qa"):
                cursor = max(cursor, (current(clean, event) or {}).get("seq", 0))
        record = current(clean, step, cursor)
        if not passed(record):
            if step == "emit":
                return None, "emit"
            if record and not retry:
                return None, "failed " + step
            if step == "test" and record:
                reason = record["checks"].get("diagnosis")
                if reason in ("coverage", "discovery", "tester"):
                    return "test", "write-tests"
                if reason == "provenance":
                    return "build", "fix"
                return None, "diagnose"
            if step == "build" and record and record["checks"].get("mode") == "interface":
                return None, "diagnose"
            if step == "build" and record and record["checks"].get("mode") == "fix":
                return step, "fix"
            return step, "retry" if record else "ready"
        cursor = record["seq"]
    return None, "verify"


def report(ctx):
    path = ctx.state / "run.json"
    if path.exists():
        state = json.loads(path.read_text(encoding="utf-8"))
        print("Assisted run", state["status"], state.get("next", ""), flush=True)
        flag = ctx.state / "control.json"
        if flag.exists():
            print("Operator request", json.loads(flag.read_text()))
        print("Totals", json.dumps(summary(state)))
        for event in state["events"][-12:]:
            print(f"  {event['stage']:12} {event['seconds']:7.1f}s  exit {event['exit']}")


def summary(state):
    events = state["events"]
    sessions = [s for event in events for s in event.get("sessions", [])]
    def total(key):
        if any(s.get(key) is None for s in sessions):
            return None
        return sum(s[key] for s in sessions)
    def seconds(key):
        value = total(key)
        return round(value / 1e9, 3) if sessions and value is not None else None
    active = sum(e["seconds"] for e in events)
    tokens = total("output_tokens")
    decode = total("eval_duration_ns")
    from spite_roadmap import model_cost
    return dict(cost_usd=model_cost(sessions), status=state["status"], stages=len(events), failed=sum(bool(e["exit"]) for e in events),
                active_seconds=round(active, 2), sessions=len(sessions),
                load_seconds=seconds("load_duration_ns"), prompt_seconds=seconds("prompt_eval_duration_ns"),
                decode_seconds=seconds("eval_duration_ns"),
                decode_tps=round(tokens * 1e9 / decode, 2) if decode and tokens is not None else None,
                stage_tps=round(tokens / active, 2) if sessions and active and tokens is not None else None,
                requests=total("requests"), input_tokens=total("input_tokens"),
                output_tokens=total("output_tokens"), retries=sum(e["action"] != "ready" for e in events))


def metrics(ctx):
    path = ctx.state / "run.json"
    if not path.exists():
        raise SystemExit("No assisted run for this target.")
    data = json.loads(path.read_text(encoding="utf-8"))
    print(json.dumps(summary(data), indent=2))


def control(ctx):
    if not (ctx.state / "run.json").exists():
        raise SystemExit("No assisted run for this target.")
    flag = ctx.state / "control.json"
    if flag.exists() and json.loads(flag.read_text()) == "cancel":
        raise SystemExit("Already cancelled. Start a new run to reuse passed gates.")
    atomic(flag, ctx.args.cmd)
    print("Requested", ctx.args.cmd, "at the next stage boundary.")


def identity(ctx, api):
    routes = {}
    for role in api.ROLES:
        if role == "scout":
            continue
        provider, model = api.session_route(ctx, role)[:2]
        adapter = api.providers.CATALOG.get(provider)
        location = adapter.address(model or "") if adapter else provider
        if provider in ("codex", "opencode"):
            location += os.environ.get("SPITE_" + provider.upper() + "_IMAGE", "")
        routes[role] = [provider, model, hashlib.sha256(location.encode()).hexdigest()]
    return {"isolation": api.isolation.fingerprint(api.isolation.settings(ctx, api.ROLES)),
            "routes": routes, "fallbacks": ctx.cfg.get("fallbacks", {}), "local_only": bool(ctx.cfg.get("local_only")), "clean": str(ctx.clean)}


def assisted(ctx, api, *, admit=None, request=None):
    api.updates.require_started(ctx, api)
    a = ctx.args
    path = ctx.state / "run.json"
    flag = ctx.state / "control.json"
    if a.seconds < 1:
        api.die("--seconds must be positive")
    if ctx.cfg.get("kind") == "scout":
        api.die("assisted runs need a product workspace")
    profile = api.read_profile(a.profile, ctx.cfg) if getattr(a, "profile", None) else None
    if a.plan:
        if profile:
            ctx._cfg = {**ctx.cfg, **profile}
        api.show_effective(ctx)
        stage, why = decide(api.records_of(ctx.dirty), api.records_of(ctx.clean), ctx.cfg.get("survey_mode"),
                            api.pending_questions(ctx), a.from_dir, bool(a.retries))
        print("Plan: gate > terms > saved survey > partition > review > freeze > build > test > emit > verify")
        print("Operator decisions: gate, terms, QA, freeze, emission and publication")
        print("Next", stage or why)
        return
    with ExitStack() as locks:
        locks.enter_context(lock(ctx.root / ".spite" / "assisted.lock"))
        old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
        resume = a.cmd == "resume"
        if resume and old and old.get("schema") != 1:
            api.die("unknown run state format")
        if resume and not old:
            api.die("no saved run")
        if not resume and old and old["status"] not in ("cancelled", "verified") and not a.restart:
            api.die("use resume or run --restart to begin a new run from existing gates")
        if resume and (old["status"] == "cancelled" or (flag.exists() and json.loads(flag.read_text()) == "cancel")):
            api.die("cancelled. Use run --restart to reuse completed gates")
        if resume and old["status"] == "running" and not a.recover:
            api.die("interrupted stage. Inspect the repositories then use resume --recover")
        if profile:
            api.main(["--root", str(ctx.root), "config", ctx.target, "--profile", a.profile])
            ctx._cfg = None
        route = identity(ctx, api)
        if resume:
            old["identity"].setdefault("fallbacks", {})
        if resume and old["identity"] != route:
            api.die("routing or workspace changed. Inspect config --effective and use run --restart")
        if admit is not None:
            admit()
        if not resume and flag.exists():
            flag.unlink()
        if resume and flag.exists() and json.loads(flag.read_text()) == "pause":
            flag.unlink()
        opts = old["options"] if resume else {}
        for key in ("from_dir", "direct_review", "tuning", "vram_guard", "temperature", "keep_alive", "max_requests", "max_tokens", "budget"):
            value = getattr(a, key, None)
            if value is not None:
                if key in ("from_dir", "tuning"):
                    value = str(Path(value).resolve())
                opts[key] = value
        if a.gpu_slot is not None:
            opts["gpu_slot"] = a.gpu_slot
        if opts.get("gpu_slot") is not None:
            locks.enter_context(lock(Path.home() / ".spite" / ("gpu-" + str(int(opts["gpu_slot"])) + ".lock")))
        state = old if resume else dict(schema=1, identity=route, options=opts, events=[])
        retries = a.retries
        start = time.monotonic()

        def save(status, step):
            state.update(status=status, next=step)
            atomic(path, state)
            print(status, step, flush=True)

        for _ in range(a.max_steps):
            if flag.exists():
                save("cancelled" if json.loads(flag.read_text()) == "cancel" else "paused", "operator")
                return
            ctx._cfg = None
            if identity(ctx, api) != route:
                save("blocked", "routing changed")
                api.die("routing changed during the run")
            stage, reason = decide(api.records_of(ctx.dirty), api.records_of(ctx.clean), ctx.cfg.get("survey_mode"),
                                   api.pending_questions(ctx), opts.get("from_dir"), retries > 0)
            if not stage:
                if reason == "verify":
                    ok, lines = api.sc.verify_bundle(ctx.clean / "provenance")
                    print("\n".join(lines))
                    if not ok:
                        save("blocked", "verify")
                        api.die("provenance verification failed")
                    save("verified", "publication requires the operator")
                else:
                    save("waiting", reason)
                    if reason.startswith("failed ") or reason == "diagnose":
                        api.die("inspect the failed stage before retrying")
                return
            if reason == "fix" and stage == "build" and api.scan_fix_list(ctx, in_tests=True):
                save("waiting", "diagnose test provenance")
                return
            if reason != "ready":
                retries -= 1
            if stage == "test" and api.load_json(ctx.clean / "spite.json").get("sandbox", {}).get("kind") != "docker":
                save("waiting", "operator test with configured sandbox")
                return
            remaining = a.seconds - (time.monotonic() - start)
            if remaining < 1:
                save("paused", "time limit")
                return
            cmd = [sys.executable, "-I", str(Path(__file__).with_name("spite.py")), "--root", str(ctx.root),
                   "--timeout", str(min(a.timeout, int(remaining)))]
            for key in ("provider", "model", "max_requests", "max_tokens", "budget", "tuning", "vram_guard", "temperature", "keep_alive"):
                value = getattr(a, key, None) if key in ("provider", "model") else opts.get(key)
                if value is not None:
                    cmd += ["--" + key.replace("_", "-"), str(value)]
            cmd += [stage, ctx.target]
            if stage == "survey":
                cmd += ["--from-dir", opts["from_dir"]]
            if stage == "review" and a.review_note:
                cmd += ["--note", a.review_note]
            if stage == "review" and opts.get("direct_review"):
                cmd.append("--direct-review")
            if reason in ("fix", "write-tests"):
                cmd.append("--" + reason)
            save("running", stage)
            then = time.monotonic()
            before = set((ctx.root / ".spite").glob("*/sessions/*/metrics.json"))
            result = subprocess.run(cmd)
            after = set((ctx.root / ".spite").glob("*/sessions/*/metrics.json"))
            metrics = [json.loads(f.read_text(encoding="utf-8")) for f in sorted(after - before)
                       if f.parents[2].name in (ctx.target, "clean-" + ctx.clean.name)]
            state["events"].append(dict(stage=stage, action=reason, exit=result.returncode, sessions=metrics,
                                        seconds=round(time.monotonic() - then, 2)))
            save("failed" if result.returncode else "completed", stage)
            if request is not None:
                signal = request()
                if signal and not flag.exists():
                    atomic(flag, signal)
            if flag.exists():
                save("cancelled" if json.loads(flag.read_text()) == "cancel" else "paused", "operator")
                return
            if result.returncode and not metrics and stage != "test":
                api.die("stage failed before a session completed. Inspect workspace setup")
            if result.returncode and not retries:
                api.die("stage failed. Inspect status and diagnose before retrying")
        save("paused", "step limit")


def register(add, api):
    for name in ("run", "resume"):
        p = add(name, lambda ctx: assisted(ctx, api), "advance approved stages until the next operator decision")
        p.add_argument("--plan", action="store_true")
        if name == "run":
            p.add_argument("--profile", help="apply a routing profile before starting, preview only with --plan")
        p.add_argument("--from-dir")
        p.add_argument("--review-note", help="operator instructions for review during this invocation")
        p.add_argument("--direct-review", action="store_true", default=None)
        p.add_argument("--restart" if name == "run" else "--recover", action="store_true")
        p.add_argument("--gpu-slot", type=int, choices=range(16), help="cooperative per-user lease across roots")
        p.add_argument("--max-steps", type=int, default=8, choices=range(1, 33))
        p.add_argument("--seconds", type=int, default=7200, help="stop launching stages after this many seconds")
        p.add_argument("--retries", type=int, default=0, choices=range(4))
    add("metrics", metrics, "aggregate assisted-run counters without model names, paths or prompts")
    for name in ("pause", "cancel"):
        add(name, control, "stop an assisted run at a stage boundary")
