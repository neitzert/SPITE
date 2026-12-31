"""Independent behavior probes for the two synthetic qualification cases only."""
import json
from pathlib import Path
import subprocess
import sys


def require(condition, label):
    if not condition:
        raise AssertionError(label)


def invoke(*args, data=b"", status=0):
    proc = subprocess.run([sys.executable, "main.py", *args], input=data, capture_output=True, timeout=5)
    if proc.returncode != status:
        detail = f"expected status {status}, got {proc.returncode} for " + " ".join(args)
        if proc.stderr:
            detail += f" stderr tail {proc.stderr[-190:]!r}"
        raise AssertionError(detail)
    return proc


def words():
    for text, count in (("", 0), ("   \t\n", 0), ("mountain", 1), ("red,blue!", 1),
                        ("a\t b\nc", 3), ("hi!\u2002\u00a0there", 2), ("x " * 20000, 20000)):
        result = invoke(data=text.encode())
        require(result.stdout == f"{count}\n".encode() and not result.stderr,
                f"count, newline or stderr for {text[:25]!r}, expected {count}")
    with subprocess.Popen([sys.executable, "main.py", "bad"], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
        try:
            require(p.wait(4) == 2 and not p.stdout.read() and p.stderr.read().strip(),
                    "usage must reject arguments without reading stdin")
        finally:
            p.kill()


def words_update():
    words()
    for data, count in ((b"", 0), (b"single", 2), (b"red blue\nthree", 6), ("a\u2002b".encode(), 4)):
        result = invoke("--double", data=data)
        require(result.stdout == f"{count}\n".encode() and not result.stderr,
                "double mode returned an incorrect count or output format")
    for args in (("--double", "extra"), ("--double", "--double"), ("--dou",)):
        result = invoke(*args, status=2)
        require(not result.stdout and result.stderr.strip(), "malformed option must produce usage")


def habits():
    def run(*args, day=1, store="a", status=0):
        return invoke("--store", f"/tmp/{store}.json", "--today", f"2026-03-{day:02d}", *args,
                      status=status).stdout.strip()

    require(run("add", "Orchard") == b"h1", "first add must print h1, with the literal h prefix. Preserve the prefix on every command")
    run("add", "orchard", status=2)
    run("check", "h1")
    run("check", "h1", status=2)
    run("check", "h1", "--date", "2026-03-02", status=2)
    run("check", "h1", "--date", "2026-02-28", status=2)
    run("check", "h99", status=3)
    run("check", "h1", day=3)
    failures = []

    def check_streak(store, days, end, expected):
        try:
            actual = run("streak", "h1", day=end, store=store)
            require(actual == str(expected).encode(), f"got {actual[:40]!r}")
        except AssertionError as exc:
            failures.append(f"checks {days}, today {end}, expected {expected}: {exc}")

    check_streak("a", (1, 3), 4, 2)
    run("check", "h1", day=5)
    check_streak("a", (1, 3, 5), 5, 2)
    for store, days, end, expected_count in (
            ("open", (1, 2, 3), 5, 3),
            ("single", (1, 2, 4, 5), 5, 4),
            ("two", (1, 3, 4, 5, 6, 7, 8, 10), 10, 8),
            ("adjacent", (1, 4, 5), 5, 2)):
        require(run("add", "Orchard", store=store) == b"h1", "new stores start with h1")
        for day in days:
            run("check", "h1", day=day, store=store)
        check_streak(store, days, end, expected_count)
    if failures:
        failures.append("Convert stored ISO strings to dates before membership tests. Skip empty today. "
                        "While walking backward, the last forgiven gap is LATER than the current day. "
                        "Stop if that gap is 1 to 6 days later. A completion never resets gap history.")
    try:
        transfer(run)
    except (AssertionError, ValueError, OSError) as exc:
        failures.insert(0, f"Transfer: {exc}")
    if failures:
        raise AssertionError("Independent failures (creation day 1):\n" + "\n".join(failures))


def transfer(run):
    path = Path("/tmp/transfer.json")
    run("export", "--out", str(path), day=5)
    saved = path.read_bytes()
    expected = dict(format="pebblecount-export", version=2, exported="2026-03-05",
                    habits=[dict(name="Orchard", created="2026-03-01",
                                 checkins=["2026-03-01", "2026-03-03", "2026-03-05"])])
    for output in (saved, run("export", day=5)):
        decoded = json.loads(output)
        require(decoded == expected and type(decoded["version"]) is int, "v2 must have format/version/exported/habits, rows name/created/checkins only, exact dates")
    run("import", str(path), day=5, store="b")
    require(path.read_bytes() == saved, "import must preserve input")
    require(json.loads(run("export", day=5, store="b")) == expected, "export after import into another empty store must preserve every v2 field")
    require(b"Orchard" in run("list", day=5, store="b"), "imported item missing")
    run("remove", "h1", day=5)
    require(run("add", "Forest", day=5) == b"h2", "after removing h1 the next add must print h2, never reuse h1")


if __name__ == "__main__":
    try:
        {"words": words, "words-update": words_update, "habits": habits}[sys.argv[1]]()
    except (AssertionError, ValueError, OSError, subprocess.TimeoutExpired) as exc:
        print("Probe failed:", str(exc)[:3000])
        sys.exit(1)
    print("Independent probes passed")
