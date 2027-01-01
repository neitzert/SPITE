"""First-run discovery, restricted local calibration and synthetic demo setup."""
import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import spite_api as api
import spite_optimize as opt
import spite_providers as providers

SCRIPT = Path(__file__).resolve().with_name("spite.py")
PAGES = SCRIPT.parent.parent / "assets" / "demo-target"
PRESETS = {"eco": ([8192, 16384], 5), "balanced": ([8192, 12288, 24576], 60),
           "brrr": ([8192, 12288, 24576, 32768], 300)}
ERRORS = (OSError, ValueError, TypeError, KeyError, AttributeError, EOFError, subprocess.SubprocessError, api.SessionError)


def register(sub):
    p = sub.add_parser("setup", help="discover dependencies and prepare a private routing profile")
    p.add_argument("--mode", choices=("local", "hosted", "hybrid"))
    p.add_argument("--local-model", help="exact installed Ollama name")
    p.add_argument("--preset", choices=PRESETS)
    p.add_argument("--inspect", action="store_true", help="inventory only, no writes or model requests")
    p.add_argument("--mcp", action="store_true", help="also save an example read-only demo client configuration")
    p.set_defaults(standalone=True, fn=setup)


def location(args):
    root = Path(args.root or os.getenv("SPITE_ROOT") or ".").resolve()
    folder = root / ".spite-setup"
    if folder.resolve() != folder:
        raise ValueError("use an ordinary setup directory")
    return root, folder


def works(*cmd):
    try:
        return subprocess.run(cmd, capture_output=True, timeout=5, stdin=subprocess.DEVNULL).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def inventory():
    hw = opt.hardware()
    info = dict(cpu_count=hw["cpu_count"], ram_mib=hw["ram_mib"],
                gpu_free_mib=[g["free_mib"] for g in hw["gpus"]],
                git_identity=all(works("git", "config", "--get", "user." + k) for k in ("name", "email")),
                docker=works("docker", "info"), mcp=importlib.util.find_spec("mcp") is not None,
                commands=[x for x in ("git", "docker", "ollama", "claude", "codex", "opencode") if shutil.which(x)],
                credentials_present=[n for n, p in providers.CATALOG.items() if p.key and os.getenv(p.key)],
                ollama=False, models=[])
    try:
        base = providers.CATALOG["ollama-native"].address("").split("/api/")[0]
        tags = opt.local(base, "/api/tags", timeout=3)["models"]
        info["ollama"] = True
        for item in tags:
            name = item["name"]
            if not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,199}", name):
                continue
            if "cloud" not in name.lower() and not (item.get("remote_host") or item.get("remote_model")):
                info["models"].append(name)
    except ERRORS:
        pass
    return info


def ask(value, label, default=None):
    if value:
        return value
    if sys.stdin.isatty():
        value = input(label + (f" [{default}]" if default else "") + " > ").strip()
    if not (value or default):
        raise ValueError("missing " + label)
    return value or default


def model_id(name):
    if (not name.isprintable() or name.startswith(("-", "sk-", "ghp-", "github_pat_", "Bearer "))
            or "://" in name or any(x.isspace() for x in name) or len(name) > 200):
        raise ValueError("enter a model ID only, never a URL or key")
    return name


def routes(args, info, mode):
    if mode not in ("local", "hybrid", "hosted"):
        raise ValueError("choose local, hybrid or hosted")
    entries = {}
    if mode != "hosted":
        choices = info["models"]
        if not choices:
            raise ValueError("start local Ollama and install a tool-capable model, then check ollama list")
        if mode == "local" and args.provider not in (None, "ollama-native"):
            raise ValueError("local setup uses ollama-native")
        name = ask(args.local_model or (args.model if mode == "local" else None),
                   "--local-model (exact name)", choices[0] if len(choices) == 1 else None)
        if name not in choices:
            raise ValueError("choose an exact installed model name")
        api.check_local("ollama-native", name)
        entries["local"] = dict(type="ollama-native", model=model_id(name))
    if mode != "local":
        kinds = [n for n, p in providers.CATALOG.items() if p.key and not p.port] + ["claude"]
        kind = ask(args.provider, "--provider (" + ", ".join(kinds) + ")")
        if kind not in kinds:
            raise ValueError("choose a hosted API or claude, see spite providers for advanced routes")
        model = None if kind == "claude" else model_id(ask(args.model, "--model (ID only)"))
        entries["hosted"] = dict(type=kind, model=model)
    return dict(providers=entries, dirty="hosted" if mode == "hosted" else "local",
                clean="local" if mode == "local" else "hosted", local_only=mode == "local")


def setup(args):
    try:
        root, folder = location(args)
        info = inventory()
        print(json.dumps(info, indent=2))
        if args.inspect:
            return
        if folder.exists():
            raise ValueError("setup exists, use a fresh --root or inspect .spite-setup")
        mode = ask(args.mode, "--mode (local, hosted, hybrid)", "local")
        if mode == "hybrid":
            print("Research stays on Ollama. Hosted product workers receive the frozen spec and product files.")
        profile = routes(args, info, mode)
        preset = (args.preset or "balanced") if mode == "hosted" else ask(
            args.preset, "--preset (eco, balanced, brrr)", "balanced")
        if preset not in PRESETS:
            raise ValueError("invalid preset")
        if not args.mode and not args.mcp:
            args.mcp = ask(None, "Save an optional read-only MCP example? (y/n)", "n").lower() in ("y", "yes")
        root.mkdir(parents=True, exist_ok=True)
        folder.mkdir(mode=0o700)
        opt.atomic(folder / "routes.json", profile)
        opt.atomic(folder / "readiness.json", dict(info, preset=preset, mode=mode, exercise="untested"))
        if args.mcp:
            launch = dict(command=sys.executable, args=["-IB", str(SCRIPT), "agent", "--root", str(root),
                          "--target", "demo", "--project", "sample", "--pages", str(PAGES), "serve"])
            opt.atomic(folder / "mcp.json", {"mcpServers": {"spite": launch}})
            print("Review .spite-setup/mcp.json after creating the demo. No client settings changed.")
            if not info["mcp"]:
                print("The optional MCP SDK is missing. Install the mcp extra in this CLI's environment.")
        if set(info.get("commands", [])) & {"codex", "claude"}:
            print("Agent skill directory:", SCRIPT.parent.parent, "See references/start.md for installation.")
        print("Saved .spite-setup/routes.json. Research:", profile["dirty"], "| product:", profile["clean"])
        if not info["git_identity"]:
            print("Configure Git user.name and user.email before the demo.")
        if not info["docker"]:
            print("Start Docker before running product tests.")
        if mode != "hosted":
            print("Next: spite optimize --auto (local synthetic measurements and a guarded tool test)")
        print("Preview without inference: spite demo. Keep the same working directory or --root.")
    except ERRORS as exc:
        raise SystemExit(f"Setup failed: {exc}") from exc


def load(args):
    root, folder = location(args)
    if not folder.is_dir():
        raise ValueError("run spite setup in this directory first")
    report = json.loads((folder / "readiness.json").read_bytes())
    profile = json.loads((folder / "routes.json").read_bytes())
    return root, folder, report, profile


def measure(options, model, path, preset):
    import spite
    args = copy.copy(options)
    if path.resolve() != path:
        raise ValueError("unsafe tuning path")
    args.out, args.model = str(path), model
    opt.calibrate(args)
    data = json.loads(path.read_bytes())
    rows = data["measurements"]
    if data["model"] != model or sorted(row["context"] for row in rows) != data["contexts"]:
        raise ValueError("invalid calibration, refresh it")
    if preset == "eco":
        chosen = min(data["contexts"])
    elif preset == "brrr":
        chosen = max(rows, key=lambda row: row["decode_tps"])["context"]
    else:
        chosen = opt.choose(rows)
    data["recommended"] = chosen
    opt.atomic(path, data)
    args.tuning = str(path)
    passed, detail = spite.exercise_provider(args)
    print(f"{model} {preset} context {chosen}. Tool exercise: {detail}")
    return dict(model=model, recommended=chosen, fingerprint=data["fingerprint"],
                exercise="pass" if passed else "fail", tuning=path.name,
                decode_tps=next(row["decode_tps"] for row in rows if row["context"] == chosen))


def suggest(profile, eligible):
    """Offer speed-based assignments only for local defaults. Preserve explicit overrides."""
    ranked = sorted(eligible, key=lambda row: row["decode_tps"], reverse=True)
    suggested = copy.deepcopy(profile)
    suggested["providers"]["local"]["model"] = ranked[0]["model"]
    if len(ranked) > 1 and "auditor" not in profile.get("roles", {}):
        alias = "alternate_reader"
        if alias not in profile["providers"]:
            suggested["providers"][alias] = dict(type="ollama-native", model=ranked[1]["model"])
            suggested.setdefault("roles", {})["auditor"] = alias
    return suggested


def optimize(args):
    try:
        _, folder, report, profile = load(args)
        if args.provider not in (None, "ollama-native") or profile["dirty"] != "local":
            raise ValueError("automatic calibration requires a local or hybrid setup")
        route = profile["providers"]["local"]
        if route["type"] != "ollama-native" or (args.model and args.model != route["model"]):
            raise ValueError("remove conflicting overrides or use --local with an explicit model")
        args.model, args.provider = model_id(route["model"]), "ollama-native"
        preset = args.preset or report["preset"]
        sizes, keep = PRESETS[preset]
        args.contexts = args.contexts or sizes
        if args.out or args.tuning or args.budget:
            raise ValueError("--auto manages its own tuning file and does not use a hosted budget")
        others = list(dict.fromkeys(model_id(name) for name in args.compare or [] if name != args.model))
        if len(others) > 3:
            raise ValueError("compare at most three additional models")
        for key in ("recommended", "winner", "fingerprint", "model", "decode_tps", "tuning", "reason",
                    "suggested_profile"):
            report.pop(key, None)
        report.update(exercise="untested", preset=preset, keep_alive=keep, candidates=[])
        opt.atomic(folder / "readiness.json", report)
        for name in [args.model, *others]:
            filename = "tuning.json" if name == args.model else hashlib.sha256(name.encode()).hexdigest() + ".json"
            try:
                row = measure(args, name, folder / filename, preset)
            except ERRORS as exc:
                print(f"{name} unavailable: {exc}")
                row = dict(model=name, exercise="unavailable", reason=type(exc).__name__)
            report["candidates"].append(row)
        report.update(report["candidates"][0])
        eligible = [r for r in report["candidates"] if r["exercise"] == "pass"]
        if eligible:
            winner = max(eligible, key=lambda row: row["decode_tps"])
            report["winner"] = winner["model"]
            report["suggested_profile"] = "suggested-" + winner["fingerprint"][:16] + ".json"
            if not re.fullmatch(r"suggested-[a-f0-9]{16}\.json", report["suggested_profile"]):
                raise ValueError("invalid calibration fingerprint")
            opt.atomic(folder / report["suggested_profile"], suggest(profile, eligible))
            print("Fastest tool-capable candidate for local roles:", winner["model"],
                  "at", round(winner["decode_tps"], 1), "tokens/s. Routes unchanged.")
            print("Optional role profile:", folder / report["suggested_profile"])
        opt.atomic(folder / "readiness.json", report)
        if report["exercise"] != "pass":
            raise ValueError("selected model did not pass, inspect .spite-setup/readiness.json")
        if (folder.parent / "spite-demo-dirty").exists():
            print("Use --tuning .spite-setup/tuning.json on a new run. Keep active run settings unchanged.")
        else:
            print("Next: spite demo")
    except ERRORS as exc:
        raise SystemExit(f"Automatic calibration failed: {exc}") from exc


def demo(args):
    import spite
    try:
        root, folder, report, profile = load(args)
        if os.getenv("SPITE_PROVIDER") or os.getenv("SPITE_MODEL"):
            raise ValueError("clear SPITE_PROVIDER and SPITE_MODEL to use saved routes")
        settings = spite.read_profile(folder / "routes.json", {})
        if any((root / p).exists() for p in ("spite-demo-dirty", "spite-tally", ".spite/demo")):
            raise ValueError("demo exists, inspect it with spite status demo or use a fresh --root")
        if not all(works("git", "config", "--get", "user." + k) for k in ("name", "email")):
            raise ValueError("configure Git user.name and user.email for new repositories")
        def run(*cmd, quiet=False):
            subprocess.run([sys.executable, "-IB", str(SCRIPT), "--root", str(root), *cmd],
                           check=True, stdout=subprocess.DEVNULL if quiet else None)
        route = profile["providers"][profile["dirty"]]
        run("--provider", route["type"], *(["--model", route["model"]] if route.get("model") else []),
            "demo", "demo", *(["--local-only"] if settings["local_only"] else []), quiet=True)
        run("config", "demo", "--profile", str(folder / "routes.json"), quiet=True)
        run("run", "demo", "--from-dir", str(PAGES), "--plan")
        flags = ""
        if report.get("exercise") == "pass" and report.get("model") == route.get("model"):
            flags = "--tuning .spite-setup/tuning.json --keep-alive " + str(PRESETS[report["preset"]][1]) + " "
        print("From the workspace root, review the plan before starting the survey:")
        print(f'spite {flags}run demo --from-dir "{PAGES}" --max-steps 1')
    except ERRORS as exc:
        raise SystemExit(f"Demo setup failed: {exc}") from exc
