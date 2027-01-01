"""Local agent views and operator-approved single-stage jobs. MCP is optional."""
import argparse
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import time
import uuid
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spite
import spite_roadmap as roadmap
import spite_run as controller
import spite_optimize as optimize
from spite_optimize import atomic

STAGES = ("survey", "partition", "review", "build", "test")
VIEWS = ("status", "plan", "coverage", "releases", "readiness", "update_preview", "verify")
ACTIONS = ("run", "resume", "job_status", "pause", "cancel")
PROMPTS = {
    "plan_replacement": "List the behaviors the user needs, public documentation they can supply, "
                        "unknowns and synthetic acceptance checks. Ask before starting a job.",
    "check_portability": "Propose a round-trip test using synthetic rows. Include formats, missing "
                         "fields and duplicates. Never request real records or credentials.",
    "resume_safely": "Inspect status and plan. Explain the last gate, interruptions and the next "
                     "operator decision. Do not recover, restart or grant approval.",
    "prepare_handoff": "Summarize status, coverage and verification with timestamps. Distinguish "
                       "unverified claims and missing checks. Omit private paths and research.",
}


def require(ok):
    if not ok:
        raise ValueError("Check project, state and permissions locally")


def git(repo, *args):
    # The server owns stdin. Git must never inherit the protocol pipe.
    return subprocess.run(["git", "--no-optional-locks", "-c", "core.fsmonitor=false", *args],
                          cwd=repo, stdin=subprocess.DEVNULL, capture_output=True, check=True,
                          timeout=15, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}).stdout


def clean(repo):
    return not git(repo, "status", "--porcelain=v1", "-z", "--untracked-files=normal",
                   "--ignore-submodules=none")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def ordinary(path):
    if os.path.lexists(path):
        info = path.lstat()
        require(not roadmap.linked(path) and (stat.S_ISDIR(info.st_mode) or
                (stat.S_ISREG(info.st_mode) and info.st_nlink == 1)))


def files(directory):
    ordinary(directory)
    if directory.exists():
        for path in directory.iterdir():
            ordinary(path)
            if path.name == ".git":
                require(path.is_dir())
            elif path.is_dir():
                yield from files(path)
            else:
                yield path


def checksum(directory):
    return digest({p.relative_to(directory).as_posix(): spite.sc.sha256_file(p) for p in files(directory)})


def read(path, absent=None):
    ordinary(path)
    return json.loads(path.read_bytes()) if path.exists() else absent


def result(alias, kind, fields):
    return dict(schema="spite-agent-1", project=alias, view=kind,
                observed_at=int(time.time()), **fields)


def probe(routes):
    """Only the registered loopback Ollama service, never cloud endpoints."""
    models = {model for provider, model in routes if provider in spite.providers.LOCAL and model}
    if not models:
        return dict(runtime="not applicable", memory="unknown")
    try:
        base = spite.providers.CATALOG["ollama-native"].address("").split("/api/")[0]
        installed = optimize.local(base, "/api/tags", timeout=3)["models"]
        names = {row["name"] for row in installed}
        missing = sum(not {model, model + ":latest"} & names for model in models)
        memory = "unknown"
        if not missing and optimize.hardware().get("gpus"):
            memory = ("pressure" if any(optimize.memory_warning(m) for m in models)
                      else "no warning reported")
        return dict(runtime="reachable", missing_local_models=missing, memory=memory)
    except (OSError, ValueError, TypeError, KeyError):
        return dict(runtime="unavailable", memory="unknown")


def render(data):
    lines = ["# SPITE project report", "", "Project **" + data["project"] + "**", "",
             "Observed " + time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(data["observed_at"]))]

    def rows(values):
        for key, value in values.items():
            if key in ("project", "schema", "view", "observed_at"):
                continue
            label = key.replace("_", " ").capitalize()
            if isinstance(value, dict):
                lines.extend(["", "## " + label, ""])
                rows(value)
            else:
                text = ", ".join(value) if isinstance(value, list) else str(value)
                if value is None:
                    text = "unknown" if key not in ("next_stage", "decision") else "none"
                lines.append("- **" + label + "** " + text)

    lines.append("")
    rows(data)
    lines.extend(["", "Snapshot only. To recheck the evidence offline, run `spite verify PROVENANCE_FOLDER`."])
    return "\n".join(lines)


class Project:
    """One trusted workspace per process. No caller-supplied paths or destinations."""
    def __init__(self, args):
        self.args = args
        require(spite.SLUG.fullmatch(args.project) and spite.SLUG.fullmatch(args.target))
        self.alias = args.project
        self.root = Path(args.root).resolve(strict=True)
        self.pages = None
        if args.pages:
            ordinary(Path(args.pages))
            self.pages = Path(args.pages).resolve(strict=True)
        self.ctx = self.context()
        self.product = self.ctx.clean
        self.jobs = self.ctx.state / "agent"
        self.operator = getattr(args, "operator", False)

    def context(self):
        ctx = spite.Ctx(argparse.Namespace(root=str(self.root), target=self.args.target,
                                          model=None, provider=None, from_dir=self.pages))
        for path in (ctx.dirty, self.root / ".spite", ctx.state, ctx.dirty / "spite.json"):
            ordinary(path)
        require(ctx.cfg.get("kind") != "scout" and ctx.cfg["target"] == self.args.target)
        # A separate product root must never be discovered through mutable project data.
        require(self.root.resolve() == self.root and ctx.clean.parent == self.root and ctx.clean.name.startswith("spite-")
                and ctx.clean != ctx.dirty and ctx.clean == getattr(self, "product", ctx.clean))
        ordinary(ctx.clean)
        require(ctx.clean.is_dir() and ctx.clean.resolve() == ctx.clean)
        for folder in (ctx.dirty, ctx.clean):
            if folder.exists():
                for _ in files(folder):
                    pass
        if self.pages:
            ordinary(self.pages)
            require(self.pages.resolve() == self.pages)
            for folder in (ctx.dirty, ctx.clean, self.root / ".spite"):
                require(not self.pages.is_relative_to(folder) and not folder.is_relative_to(self.pages))
        return ctx

    def snapshot(self):
        ctx = self.context()

        def records(repo):
            rows = [read(p) for p in (repo / "records").glob("*.json")]
            require(all(type(r["seq"]) is int and r["result"] in ("pass", "fail") for r in rows))
            return rows

        dirty, clean = records(ctx.dirty), records(ctx.clean)
        state = read(ctx.state / "run.json", {})
        status = state.get("status", "idle")
        require(status in ("idle", "paused", "blocked", "cancelled", "failed", "verified",
                           "waiting", "running", "completed") and (not state or state["schema"] == 1))
        stage, why = controller.decide(dirty, clean, ctx.cfg.get("survey_mode"),
                                       spite.pending_questions(ctx), self.pages)
        if spite.updates.interrupted_start(ctx, spite):
            stage, why = None, "repeat approved update"
        elif (ctx.state / "survey-swap.json").exists() or (why == "verify" and spite.update_cycle(ctx)):
            stage, why = None, "inspect update recovery"
        elif status == "cancelled":
            stage, why = None, "inspect before restarting locally"
        elif status == "running":
            stage, why = None, "check active run or interruption"
        releases = [r for r in clean if r["step"] == "emit" and controller.passed(r)]
        state_view = dict(state=status, next_stage=stage, decision=None if stage else why,
                          release_count=len(releases), updating=bool(spite.update_cycle(ctx)))
        return ctx, state_view, clean

    def view(self, name):
        require(name in VIEWS)
        ctx, data, clean = self.snapshot()
        emit = controller.current(clean, "emit")
        proof = ctx.clean / "provenance"
        if name == "plan":
            data.update(saved_inputs=bool(self.pages), operator_gates=["gate", "terms", "qa", "freeze", "emit", "publish"],
                        max_stages_per_approval=1)
        elif name == "readiness":
            routes = [spite.session_route(ctx, role)[:2] for role in spite.ROLES if role != "scout"]
            sandbox = read(ctx.clean / "spite.json", {}).get("sandbox", {})
            data = dict(local_only=bool(ctx.cfg.get("local_only")),
                        ollama_routes_only=all(p in spite.providers.LOCAL for p, _ in routes),
                        roles_without_model=sum(not model for _, model in routes),
                        docker_configured=sandbox.get("kind") == "docker",
                        docker_cli=bool(shutil.which("docker")), git_cli=bool(shutil.which("git")),
                        saved_inputs=bool(self.pages), runtime="unprobed", memory="unknown",
                        external_access="check host, provider, registry and backup settings")
            data["overrides_present"] = bool(os.getenv("SPITE_MODEL") or os.getenv("SPITE_PROVIDER"))
            data["auto_push"] = bool(ctx.cfg.get("auto_push"))
            data["fallbacks_present"] = bool(ctx.cfg.get("fallbacks"))
            data["saved_pages_only"] = ctx.cfg.get("survey_mode") == "saved"
            if getattr(self.args, "probe_local", False):
                data.update(probe(routes))
        elif name == "coverage":
            test = controller.current(clean, "test")
            data = dict(recorded_test=test["result"] if test else "unknown",
                        synthetic_check="unknown", affected_without_test=None)
            if test:
                checks = test["checks"]
                if checks.get("synthetic_check") in ("pass", "fail"):
                    data["synthetic_check"] = checks["synthetic_check"]
                coverage = checks.get("requirement_coverage") or {}
                if isinstance(coverage.get("core_without_a_test"), list):
                    data["core_without_test"] = len(coverage["core_without_a_test"])
                impact = coverage.get("update") or {}
                if isinstance(impact.get("affected_without_test"), list):
                    data["affected_without_test"] = len(impact["affected_without_test"])
        elif name in ("releases", "verify"):
            record = spite.updates.latest_file(ctx.clean / "records", "11-emit-*.json") if emit else None
            data = dict(release_count=data["release_count"], updating=data["updating"],
                        latest=emit["result"] if emit else "unknown",
                        record_sha256=spite.sc.sha256_file(record) if record else None)
            if name == "verify":
                data.update(verdict="unknown", predecessor="unknown", export_sha256=None)
                if proof.is_dir() and emit:
                    require(not (proof / "provenance").exists())
                    before = checksum(proof)
                    ok = spite.sc.verify_bundle(proof)[0] and controller.passed(emit)
                    verifier = proof / "verify.py"
                    ok = ok and verifier.is_file() and verifier.read_bytes().replace(b"\r\n", b"\n") == (
                        Path(__file__).with_name("spite_checks.py").read_bytes().replace(b"\r\n", b"\n")
                    )
                    archived = proof / "records" / ("clean-" + record.name)
                    ok = ok and archived.is_file() and archived.read_bytes() == record.read_bytes()
                    require(checksum(proof) == before)
                    data.update(verdict="consistent" if ok else "failed", export_sha256=before)
                    if ok:
                        data["predecessor"] = "linked" if emit["checks"].get(
                            "previous_release_record_sha256") else "initial"
        elif name == "update_preview":
            require(self.pages and controller.passed(emit) and not spite.update_cycle(ctx))
            require(not git(ctx.clean, "status", "--porcelain=v1", "-z", "--ignore-submodules=none"))
            spite.require_gate(ctx)
            spite.require_terms(ctx, True)
            require(spite.verify_spec(ctx) == emit["checks"]["spec_sha256"])
            record = spite.updates.latest_file(ctx.clean / "records", "11-emit-*.json")
            plan = spite.updates.plan(ctx, spite.sha256_file(record))
            data = dict(changes=plan["changes"], baseline=plan["release_sha256"],
                        inputs=plan["snapshot_sha256"])
        return result(self.alias, name, data)

    def binding(self, action, stage, seconds):
        ctx, data, _ = self.snapshot()
        require(action in ("run", "resume") and stage in STAGES and stage == data["next_stage"])
        require(type(seconds) is int and 5 <= seconds <= 3600)
        require(not ctx.cfg.get("auto_push") and not ctx.cfg.get("fallbacks") and not os.getenv("SPITE_MODEL")
                and not os.getenv("SPITE_PROVIDER") and ctx.cfg.get("survey_mode") == "saved")
        require(clean(ctx.dirty) and clean(ctx.clean))
        require(data["state"] in (("idle", "verified") if action == "run" else ("paused", "waiting")))
        saved = read(ctx.state / "run.json", {})
        opts = saved.get("options", {}) if action == "resume" else {}
        require(not opts.get("tuning") and (not opts.get("from_dir") or
                (self.pages and str(self.pages) == opts["from_dir"])))
        require(not os.path.lexists(ctx.state / "control.json") or
                (action == "resume" and read(ctx.state / "control.json") == "pause"))
        if stage == "test":
            require(read(ctx.clean / "spite.json")["sandbox"]["kind"] == "docker")
        inputs = roadmap.inventory(self.pages) if self.pages else {}
        if stage == "survey":
            require(inputs)
        heads = [git(repo, "rev-parse", "HEAD").decode("ascii").strip()
                 for repo in (ctx.dirty, ctx.clean)]
        return digest([heads, self.alias, str(self.root), ctx.target, str(self.pages), action, stage, seconds,
                       controller.identity(ctx, spite), checksum(ctx.clean), checksum(ctx.dirty),
                       saved, inputs, read(ctx.state / "control.json")])

    def guard(self):
        ordinary(self.jobs)
        ordinary(self.jobs / "jobs.lock")
        return controller.lock(self.jobs / "jobs.lock")

    def approve(self, action, stage, seconds):
        pin = self.binding(action, stage, seconds)
        ticket = uuid.uuid4().hex
        with self.guard():
            # Only the most recent unclaimed approval is valid.
            atomic(self.jobs / "approval.json", dict(project=self.alias, ticket=ticket, action=action, stage=stage,
                   seconds=seconds, binding=pin, expires=int(time.time()) + 600))
        return dict(ticket=ticket, stage=stage, action=action, seconds=seconds, expires_in=600)

    def job(self, operation, ticket):
        require(self.operator and operation in ACTIONS and re.fullmatch("[a-f0-9]{32}", ticket))
        ordinary(self.root / ".spite")
        ordinary(self.ctx.state)
        ordinary(self.jobs)
        path = self.jobs / (ticket + ".json")
        if operation == "job_status":
            record = read(path)
            require(record and record["ticket"] == ticket)
            return self.public_job(record)
        with self.guard():
            record = read(path)
            if record:
                require(record["project"] == self.alias and record["ticket"] == ticket)
            if operation in ("pause", "cancel"):
                require(record and record["status"] in ("queued", "running", "pause_requested",
                                                         "cancel_requested"))
                require(record["status"] != "cancel_requested" or operation == "cancel")
                record["status"] = operation + "_requested"
                atomic(path, record)
            elif record:
                require(record["action"] == operation)
            else:
                record = read(self.jobs / "approval.json")
                require(record and record["ticket"] == ticket and operation == record["action"])
                self.validate(record)
                active = self.jobs / "active.json"
                require(not os.path.lexists(active))
                record["status"] = "queued"
                atomic(path, record)
                atomic(active, ticket)
                (self.jobs / "approval.json").unlink()
                try:
                    self.launch(ticket)
                except OSError:
                    self.finish(path, record, "failed")
                    raise
            return self.public_job(record)

    def validate(self, record):
        require(record["project"] == self.alias and time.time() < record["expires"]
                and record["binding"] == self.binding(
            record["action"], record["stage"], record["seconds"]))

    def public_job(self, record):
        require(record and record["project"] == self.alias and record["stage"] in STAGES and record["status"] in (
            "queued", "running", "pause_requested", "cancel_requested", "completed",
            "paused", "cancelled", "failed", "interrupted"))
        require(re.fullmatch("[a-f0-9]{32}", record["ticket"]))
        return result(self.alias, "job", dict(job_id=record["ticket"], stage=record["stage"],
                                               status=record["status"]))

    def launch(self, ticket):
        command = [sys.executable, "-IB", str(Path(__file__).resolve()), "--root", str(self.root),
                   "--target", self.ctx.target, "--project", self.alias]
        if self.pages:
            command.extend(["--pages", str(self.pages)])
        command.extend(["worker", ticket])
        flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
        subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, close_fds=True, **flags)

    def finish(self, path, record, status):
        record["status"] = status
        atomic(path, record)
        active = self.jobs / "active.json"
        if read(active) == record["ticket"]:
            active.unlink()

    def reconcile(self):
        with controller.lock(self.root / ".spite/assisted.lock"), self.guard():
            ticket = read(self.jobs / "active.json")
            require(ticket and re.fullmatch("[a-f0-9]{32}", ticket))
            path = self.jobs / (ticket + ".json")
            record = read(path)
            require(record["project"] == self.alias)
            self.finish(path, record, "interrupted")
            return self.public_job(record)

    def worker(self, ticket):
        require(re.fullmatch("[a-f0-9]{32}", ticket))
        path = self.jobs / (ticket + ".json")
        with self.guard():
            record = read(path)
            require(record and record["project"] == self.alias and record["ticket"] == ticket
                    and read(self.jobs / "active.json") == ticket)
            if record["status"] in ("cancel_requested", "pause_requested"):
                self.finish(path, record, "cancelled" if record["status"] == "cancel_requested" else "paused")
                return
            require(record["status"] == "queued")
            record["status"] = "running"
            atomic(path, record)

        def admit():
            # The controller holds the root lock and has not mutated the run yet.
            with self.guard():
                require(read(self.jobs / "active.json") == ticket and read(path)["status"] == "running")
                self.validate(record)

        status = "failed"
        try:
            ctx = self.context()
            ctx.args = argparse.Namespace(cmd=record["action"], seconds=record["seconds"],
                timeout=record["seconds"], target=ctx.target, max_steps=1, retries=0, plan=False,
                recover=False, restart=False, gpu_slot=None, review_note=None,
                from_dir=self.pages, model=None, provider=None)

            def request():
                with self.guard():
                    return {"pause_requested": "pause", "cancel_requested": "cancel"}.get(
                        read(path)["status"])

            controller.assisted(ctx, spite, admit=admit, request=request)
            state = read(ctx.state / "run.json")
            event = state["events"][-1]
            if state["status"] == "paused" and event["stage"] == record["stage"] and event["exit"] == 0:
                status = "completed"
        finally:
            with self.guard():
                if read(self.jobs / "active.json") == ticket:
                    current = read(path)
                    status = {"cancel_requested": "cancelled", "pause_requested": "paused"}.get(
                        current["status"], status)
                    self.finish(path, current, status)


def server(project):
    from mcp.server.fastmcp import FastMCP
    app = FastMCP("SPITE", log_level="ERROR")

    def safe(fn, *args):
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                return fn(*args)
        except (Exception, SystemExit):
            return {"schema": "spite-agent-1", "error": "unavailable", "ok": False}

    @app.resource("spite://projects")
    def projects() -> str:
        return json.dumps([project.alias])

    @app.resource("spite://capabilities")
    def capabilities() -> str:
        return json.dumps(dict(schema="spite-agent-1", views=VIEWS,
                               actions=ACTIONS if project.operator else [], max_steps=1))

    def register_view(name):
        def query() -> dict[str, Any]:
            return safe(project.view, name)
        query.__name__ = "spite_" + name
        query.__doc__ = "Read the authorized project's " + name.replace("_", " ") + " without starting a job."
        app.tool()(query)
        app.resource("spite://projects/" + project.alias + "/" + name, mime_type="application/json")(query)

    def register_action(name):
        def command(job_id: str) -> dict[str, Any]:
            return safe(project.job, name, job_id)
        command.__name__ = "spite_" + name
        command.__doc__ = ("Use the operator's single-use approval ID for one stage." if name in ("run", "resume")
                           else "Check or request a stage-boundary change to an approved job.")
        app.tool()(command)

    def register_prompt(name, text):
        def template() -> str:
            return text
        template.__name__ = name
        app.prompt()(template)

    for name in VIEWS:
        register_view(name)
    for name, text in PROMPTS.items():
        register_prompt(name, text)
    if project.operator:
        for name in ACTIONS:
            register_action(name)
    return app


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--project", required=True, help="public alias for this one workspace")
    parser.add_argument("--pages", help="operator-selected, dedicated saved input folder")
    parser.add_argument("--probe-local", action="store_true", help="probe local Ollama readiness")
    sub = parser.add_subparsers(dest="command", required=True)
    view = sub.add_parser("view")
    view.add_argument("name", choices=(*VIEWS, "handoff"))
    view.add_argument("--markdown", action="store_true")
    sub.add_parser("prompts")
    serve = sub.add_parser("serve")
    serve.add_argument("--operator", action="store_true", help="enable ticketed single-stage operations")
    approval = sub.add_parser("approve")
    approval.add_argument("action", choices=("run", "resume"))
    approval.add_argument("stage", choices=STAGES)
    approval.add_argument("--seconds", type=int, default=600)
    sub.add_parser("reconcile")
    sub.add_parser("worker").add_argument("ticket")
    args = parser.parse_args(argv)
    try:
        project = Project(args)
        if args.command == "serve":
            try:
                app = server(project)
            except ImportError:
                raise ValueError("Install the optional MCP package") from None
            app.run(transport="stdio")
            return
        if args.command == "worker":
            project.worker(args.ticket)
            return
        if args.command == "approve":
            data = project.approve(args.action, args.stage, args.seconds)
        elif args.command == "reconcile":
            data = project.reconcile()
        elif args.command == "prompts":
            data = PROMPTS
        elif args.name == "handoff":
            before = project.view("releases")
            data = result(project.alias, "handoff", {n: project.view(n) for n in
                          ("status", "coverage", "verify")})
            require(before["record_sha256"] == data["verify"]["record_sha256"])
        else:
            data = project.view(args.name)
        print(render(data) if getattr(args, "markdown", False) else json.dumps(data, indent=2))
        if args.command == "view" and args.name == "verify" and (data["verdict"] != "consistent" or data["updating"]):
            raise SystemExit(2)
    except (Exception, SystemExit) as exc:
        if isinstance(exc, SystemExit) and exc.code == 2:
            raise
        if args.command == "serve" and isinstance(exc, ValueError) and str(exc).startswith("Install the optional"):
            raise SystemExit("Install mcp>=1.30,<2 in the server environment.") from None
        raise SystemExit("SPITE agent request unavailable. Check the workspace and permissions locally.") from None


if __name__ == "__main__":
    main()
