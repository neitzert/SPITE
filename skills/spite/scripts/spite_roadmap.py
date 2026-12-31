"""Offline workspace inspection, update impact and shareable run summaries."""
import html
import json
import re
import stat
from pathlib import Path

import spite_checks as checks
import spite_guard as guard


def linked(path):
    # Path.is_junction is unavailable on Python 3.11.
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def inventory(folder):
    root = Path(folder)
    if not root.is_dir() or linked(root):
        raise SystemExit("Expected a saved-pages directory.")
    result = {}
    for path in sorted(root.iterdir()):
        if (linked(path) or guard.sensitive(path.name) or path.name.casefold() in
                {".git", ".claude", ".agents", ".codex", ".spite", "__pycache__", "node_modules", ".venv", "target", "dist"}
                or (not path.is_dir() and (not path.is_file() or path.stat().st_nlink != 1))):
            raise SystemExit("Saved pages must be ordinary files without private settings or links.")
        if path.is_dir():
            result.update({path.name + "/" + key: value for key, value in inventory(path).items()})
        elif path.is_file():
            result[path.name] = checks.sha256_file(path)
    return result


def compare(before, after):
    return {"added": sorted(after.keys() - before.keys()),
            "changed": sorted(k for k in before.keys() & after.keys() if before[k] != after[k]),
            "removed": sorted(before.keys() - after.keys())}


def requirements(text):
    result = {}
    key = None
    for line in text.splitlines():
        match = checks.CHECK_ID.match(line)
        if match:
            key = match[1]
            if key in result:
                raise ValueError("Duplicate checklist ID")
            result[key] = line.strip()
        elif line.lstrip().startswith("#"):
            key = None
        elif key and line.strip():
            result[key] += "\n" + line.strip()
    return result


def delta_errors(previous, current, delta):
    """Match the reviewed delta's ID groups to the actual checklist comparison."""
    try:
        diff = compare(requirements(previous), requirements(current))
    except ValueError as exc:
        return [str(exc)]
    groups = {key: set() for key in diff}
    section = None
    for line in delta.splitlines():
        match = re.match(r"^\W*(Added|Changed|Removed)\b", line, re.I)
        if match:
            section = match[1].lower()
        if section:
            groups[section].update("C" + n for n in checks.CITED_ID.findall(line))
    return [f"delta {key} must list exactly {', '.join(ids) or 'no IDs'}"
            for key, ids in diff.items() if groups[key] != set(ids)]


def impact(previous, current, tests):
    diff = compare(requirements(previous), requirements(current))
    ids = set(diff["added"] + diff["changed"])
    citations = checks.cited_ids(tests)
    diff["affected_without_test"] = sorted(ids - citations)
    diff["removed_still_cited"] = sorted(set(diff["removed"]) & citations)
    return diff


def changes(ctx, api):
    record = next((r for r in sorted(api.records_of(ctx.dirty, "survey"),
                   key=lambda r: r["seq"], reverse=True) if r["result"] == "pass"), None)
    if not record:
        raise SystemExit("No passing survey for comparison.")
    base = {item["path"][11:]: item["sha256"] for item in record["outputs"]
            if item["path"].startswith("survey/raw/")}
    if not base:
        raise SystemExit("The latest passing survey has no saved pages.")
    report = compare(base, inventory(ctx.args.from_dir))
    print(json.dumps(report, indent=2))
    if ctx.args.check and any(report.values()):
        raise SystemExit(1)


def measure(value):
    return value if type(value) in (float, int) and 0 <= value < 1e15 else None


def number(value, suffix=""):
    value = measure(value)
    return "Unknown" if value is None else f"{value:,.2f}".rstrip("0").rstrip(".") + suffix


def model_cost(sessions):
    costs = [measure(s.get("cost_usd")) for s in sessions]
    return round(sum(costs), 6) if costs and None not in costs else None


def snapshot(ctx, api):
    """Project workspace data onto fixed labels, numeric metrics and booleans only."""
    path = ctx.state / "run.json"
    state = {"events": [], "status": "unavailable"}
    if path.exists():
        if linked(path) or path.stat().st_nlink != 1:
            raise ValueError("linked run state")
        state = json.loads(path.read_bytes())
    data = run_view(state)
    return dict(data, **workspace_view(ctx, api, data["status"]))


def run_view(state):
    from spite_run import summary
    totals = summary(state)
    status = state.get("status")
    if status not in ("running", "completed", "failed", "cancelled", "waiting", "paused", "blocked", "verified", "unavailable"):
        status = "unavailable"
    metrics = {k: measure(v) for k, v in totals.items() if k != "status"}
    if not totals["sessions"]:
        for key in ("requests", "input_tokens", "output_tokens"):
            metrics[key] = None
    events = []
    for event in state["events"]:
        stage = event["stage"]
        if stage not in ("survey", "partition", "review", "build", "test", "verify", "emit"):
            stage = "other"
        events.append(dict(stage=stage, seconds=measure(event["seconds"]), exit=int(bool(event["exit"]))))
    return dict(schema=1, status=status, metrics=metrics, events=events)


def working_tree(repo, api):
    """Report only a fixed state. Never expose Git paths, diagnostics or filenames."""
    if not (repo / ".git").exists():
        return "unavailable"
    try:
        result = api.git(repo, "--no-optional-locks", "-c", "core.fsmonitor=false", "status",
                         "--porcelain=v1", "-z", "--untracked-files=normal", "--ignore-submodules=none")
    except OSError:
        return "unavailable"
    if result.returncode:
        return "unavailable"
    return "modified" if result.stdout else "clean"


def workspace_view(ctx, api, status):
    evidence = api.isolation.workspace(ctx, api)
    dirty, clean = api.records_of(ctx.dirty), api.records_of(ctx.clean)
    releases = [r for r in clean if r["step"] == "emit" and r["result"] == "pass"]
    history = [dict(number=i, updated=bool(r["checks"].get("previous_release_record_sha256")))
               for i, r in enumerate(sorted(releases, key=lambda x: x["seq"]), 1)]
    stage, reason = api.spite_run.decide(dirty, clean, ctx.cfg.get("survey_mode"), api.pending_questions(ctx), None)
    instructions = {
        "gate": "Review the project gate.", "terms": "Review survey permissions.",
        "qa": "Answer outstanding questions.", "saved pages required": "Supply the approved pages for survey.",
        "freeze": "Review the specification before freezing.", "emit": "Review the tests and choose release settings.",
        "review after blind identification": "Review the specification again.",
        "check frozen spec receipt": "Check the frozen specification receipt.",
        "verify": ("Review the verified export before publishing." if evidence and all(evidence.values())
                   else "Inspect isolation and export evidence before publishing."),
    }
    action = instructions.get(reason, "Diagnose the failed stage before retrying.")
    if stage:
        action = "Run " + stage + "."
    if stage == "test" and not evidence.get("current Docker configuration"):
        action = "Review the configured sandbox before testing."
    tree = working_tree(ctx.clean, api)
    interrupted = api.updates.interrupted_start(ctx, api)
    if interrupted:
        action = "Update opening was interrupted. Repeat the original update command with the same inputs."
    elif tree == "modified":
        action = "Inspect uncommitted changes in the product repository before continuing."
    elif tree == "unavailable" and (releases or stage in ("build", "test") or reason in ("emit", "verify")):
        action = "Check Git access to the product repository before continuing."
    elif (ctx.state / "survey-swap.json").exists() or (reason == "verify" and api.update_cycle(ctx)):
        action = "Inspect the interrupted update and run update --recover."
    elif status == "running":
        action = "Check the active run before starting another stage."
    return dict(releases=history, working_tree=tree, opening_interrupted=interrupted,
                isolation=evidence, next_action=action, updating=bool(api.update_cycle(ctx)))


def overview(data):
    history = data["releases"]
    current = "Release " + str(len(history)) if history else "No release yet"
    if data["opening_interrupted"]:
        current += " / Update interrupted"
    elif data["updating"]:
        current += " / Update open"
    checks = data["isolation"]
    rows = "".join(f"<tr><th scope='row'>{html.escape(label)}</th><td>{'Pass' if ok else '<strong>Check</strong>'}</td></tr>"
                   for label, ok in checks.items())
    items = "".join(f"<li>Release {r['number']} &middot; {'Linked update' if r['updated'] else 'Initial export'}</li>"
                    for r in history)
    return (f"<h1>{current}</h1><aside>Next action<b>{html.escape(data['next_action'])}</b></aside>"
            f"<p>Product working tree &middot; <b>{html.escape(data['working_tree'])}</b></p>"
            f"<h2>Isolation and evidence &middot; {sum(checks.values())}/{len(checks)}</h2>"
            f"<table>{rows}</table><p>Check indicates missing or failing evidence.</p>"
            + (f"<h2>Recorded releases</h2><ol>{items}</ol>" if items else ""))


def render(data):
    summary_data = data["metrics"]
    status, events = html.escape(data["status"]), data["events"]
    introduction = overview(data)
    longest = max([measure(e["seconds"]) or 0 for e in events] + [1])
    cards = [("Active time", number(summary_data["active_seconds"], " s")),
             ("Failed stages", str(summary_data["failed"])),
             ("Requests", number(summary_data["requests"])),
             ("Output tokens", number(summary_data["output_tokens"])),
             ("Decode rate", number(summary_data["decode_tps"], " t/s")),
             ("Reported cost", "Unknown" if summary_data["cost_usd"] is None else
              f'USD {summary_data["cost_usd"]:.6f}')]
    metrics = "".join(f"<div>{k}<b>{v}</b></div>" for k, v in cards)
    rows = []
    for i, event in enumerate(events, 1):
        stage = html.escape(event["stage"])
        seconds = measure(event["seconds"])
        pct = 100 * (seconds or 0) / longest
        result = '<strong>Failed</strong>' if event["exit"] else "Passed"
        rows.append(f"<tr><td>{i}</td><td>{stage}</td><td>{result}</td>"
                    f'<td><meter value="{pct:.2f}" max="100"></meter> {number(seconds, " s")}</td></tr>')
    if not events:
        rows.append('<tr><td colspan="4">No assisted stages recorded.</td></tr>')
    return """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>SPITE | Local dashboard</title>
<style>body{font:16px/1.5 system-ui;background:#101922;color:#e3edf6;max-width:950px;margin:auto;padding:5vw}
aside{border-left:4px solid #7ee5c3;background:#1b2b39;padding:16px}aside b{font-size:1.15rem}header{color:#7ee5c3;letter-spacing:2px}h1{text-transform:capitalize}
section{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px}
div{background:#1b2b39;border-radius:10px;padding:18px;color:#b1c8dd}
b{display:block;color:white;font-size:1.55rem}strong{color:#ffad98}
table{width:100%;border-collapse:collapse;text-align:left}td,th{padding:10px 4px;border-bottom:1px solid #354453}
meter{width:clamp(35px,18vw,220px)}p{color:#b1c8dd}</style>
<header>SPITE / LOCAL DASHBOARD</header>""" + introduction + f"""<h2>Assisted run &middot; {status}</h2><section>{metrics}</section>
<h2>Stage history</h2><table><thead><tr><th>#</th><th>Stage</th><th>Result</th><th>Elapsed</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table><p>Snapshot of completed assisted stages. Pauses are excluded.
Unknown means complete measurements were unavailable.</p></html>"""


def dashboard(ctx, api):
    output = Path(ctx.args.out)
    if output.suffix.lower() not in (".html", ".json"):
        raise SystemExit("Choose an .html or .json output file.")
    if any(output.resolve().is_relative_to(repo.resolve()) for repo in (ctx.clean, ctx.dirty, ctx.state)):
        raise SystemExit("Export the dashboard outside both repositories and the target state directory.")
    try:
        data = snapshot(ctx, api)
        content = (json.dumps(data, indent=2, allow_nan=False) if output.suffix.lower() == ".json"
                   else render(data))
        with output.open("x", encoding="utf-8", newline="\n") as f:
            f.write(content)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError, RecursionError) as exc:
        raise SystemExit("Cannot export dashboard. Check state and use a new file.") from exc
    print("Saved offline dashboard", output)


def register(add, api):
    p = add("dashboard", lambda ctx: dashboard(ctx, api), "export offline release, isolation and run evidence as HTML or JSON")
    p.add_argument("--out", required=True)
    p = add("changes", lambda ctx: changes(ctx, api), "compare a full saved-page snapshot with the last passing survey")
    p.add_argument("--from-dir", required=True)
    p.add_argument("--check", action="store_true", help="exit 1 for differences")
