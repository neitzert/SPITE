"""Rehearse a matching local SPITE archive without installing it into a user profile."""
import argparse
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spite


PUBLISHED = {
    "50c3402776c49c64acd8a6c580980908f7afabad5701a77e938f14aa4bedb1ee": "0.8.0",
    "ac98d393aa1bb19aaaa8e93fe7342ed98a7477944b7fafd4826c62ff4733390d": "0.9.0",
    "aeb53dda0588b8e0388f9d85707c81b9ae11f1138638406a4add68d7d30e7e67": "1.0.0",
    "dccead0282fec253c340ccf779b08c2c20a5639a272469f7670d58ecccd88a73": "1.1.0",
}


def install_previous(archive, root):
    """Extract only the same bytes whose digest identifies a published release."""
    data = archive.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest not in PUBLISHED:
        raise ValueError("previous archive must match a pinned release: " + ", ".join(PUBLISHED.values()))
    target = root / "previous"
    target.mkdir()
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        package.extractall(target)
    return target / "spite/scripts/spite.py", digest


def install(archive, expected, root):
    """Only unpack exact bytes reproduced by this trusted checkout."""
    data = archive.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected.lower():
        raise ValueError("archive SHA-256 mismatch")
    with contextlib.redirect_stdout(io.StringIO()):
        spite.cmd_package(argparse.Namespace(out=root / "reference"))
    if data != (root / "reference/spite.skill").read_bytes():
        raise ValueError("archive does not match this checkout")
    base = root / "temporary profile/.agents/skills"
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        for name in spite.PACKAGE_FILES:
            target = base / "spite" / name
            entry = package.getinfo("spite/" + name)
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as stream:
                stream.write(package.read(entry))
            target.chmod((entry.external_attr >> 16) & 0o777)
    return base / "spite/scripts"


def run(command, cwd, env, *, reject=False):
    result = subprocess.run(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                            capture_output=True, timeout=300)
    if reject:
        if result.returncode != 1 or b"RESULT: PROBLEMS FOUND" not in result.stdout.splitlines():
            raise ValueError("expected the verifier to reject altered evidence")
    elif result.returncode:
        phase = ("export verification" if command[0] == "docker" else
                 "scripted pipeline" if "-c" in command else "installation check")
        raise ValueError(f"{phase} exited with status {result.returncode}")
    return result.stdout


def verify_pair(scripts, root, env):
    first, second = root / "first", root / "second"
    previous = spite.updates.latest_file(first / "records", "clean-11-emit-*.json")
    latest = spite.updates.latest_file(second / "records", "clean-11-emit-*.json")
    record = json.loads(latest.read_bytes())
    if (record["result"] != "pass" or record["checks"].get("update_number") != 2 or
            record["checks"].get("previous_release_record_sha256") != spite.sc.sha256_file(previous)):
        raise ValueError("release predecessor mismatch")
    for path in (first / "records").glob("*.json"):
        if path.read_bytes() != (second / "records" / path.name).read_bytes():
            raise ValueError("historical record changed")
    altered = root / "altered"
    shutil.copytree(second, altered)
    with (altered / "frozen-spec.md").open("ab") as stream:
        stream.write(b"\nchanged\n")
    for bundle in (first, second, altered):
        if (bundle / "verify.py").read_bytes() != (scripts / "spite_checks.py").read_bytes():
            raise ValueError("unexpected verifier")
        # Mount only one evidence directory. No provider settings or workspace are required.
        cmd = ["docker", "run", "--rm", "--pull=never", "--network", "none", "--read-only",
               "--cap-drop", "ALL", "--security-opt=no-new-privileges", "--cpus", "1",
               "--memory", "512m", "-v", str(bundle) + ":/proof:ro", "python:3.12-slim",
               "python", "-I", "-B", "/proof/verify.py", "/proof"]
        output = run(cmd, root, env, reject=bundle == altered)
        if bundle != altered and b"RESULT: consistent" not in output.splitlines():
            raise ValueError("missing verification verdict")


def rehearse(archive, expected, root, install_only=False, previous=None):
    if previous is not None and install_only:
        raise ValueError("--previous requires the full pipeline")
    scripts = install(archive, expected, root)
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("SPITE_", "GIT_", "PYTHON"))}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_AUTHOR_NAME="SPITE", GIT_AUTHOR_EMAIL="fixture@example.invalid",
               GIT_COMMITTER_NAME="SPITE", GIT_COMMITTER_EMAIL="fixture@example.invalid",
               NO_PROXY="localhost,127.0.0.1", no_proxy="localhost,127.0.0.1")
    runner = [sys.executable, "-IB", str(scripts / "spite.py")]
    run([*runner, "providers"], root, env)
    if os.name == "posix":
        run([str(scripts / "spite"), "providers"], root, env)
    run([*runner, "package", "--out", str(root / "rebuilt")], root, env)
    if (root / "reference/spite.skill").read_bytes() != (root / "rebuilt/spite.skill").read_bytes():
        raise ValueError("installed package did not reproduce")
    report = dict(schema=1, platform=platform.system(), python=platform.python_version(),
                  sha256=expected.lower(), install=True, reproduced=True, mode="install-only")
    if install_only:
        return report
    prior = install_previous(previous, root) if previous is not None else None
    print("Exercising a fresh release and a migrated update with a scripted local provider.", flush=True)
    fixture = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from selftest_api import ProviderTests
case = ProviderTests()
try:
    case.setUp()
    case.pipeline(True, Path(sys.argv[2]), Path(sys.argv[3]) if len(sys.argv) == 4 else None)
finally:
    case.doCleanups()
"""
    command = [sys.executable, "-IB", "-c", fixture, str(scripts), str(root)]
    if prior:
        cli, digest = prior
        command.append(str(cli))
        report.update(previous_version=PUBLISHED[digest], previous_sha256=digest)
    run(command, root, env)
    print("Checking both exports and a changed copy with Docker networking disabled.", flush=True)
    verify_pair(scripts, root, env)
    recovery = json.loads((root / "recovery.json").read_bytes())
    if recovery != {"update_start": True, "release_closure": True, "original_export_unchanged": True}:
        raise ValueError("incomplete recovery checks")
    report.update(mode="full", provider="scripted loopback", migration=True, rollback=True,
                  verified_exports=2, predecessor=True, altered_export_rejected=True,
                  recovery=recovery)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--sha256", required=True, help="expected digest from the trusted build")
    parser.add_argument("--previous", type=Path, help="published archive for the first release (" + ", ".join(PUBLISHED.values()) + ")")
    parser.add_argument("--out", type=Path, help="new JSON report outside the temporary install")
    parser.add_argument("--install-only", action="store_true", help="skip the Docker release pipeline")
    args = parser.parse_args()
    if args.out and os.path.lexists(args.out):
        parser.error("choose a new report file")
    try:
        with tempfile.TemporaryDirectory(prefix="spite rehearsal ") as folder:
            result = rehearse(args.archive, args.sha256, Path(folder).resolve(), args.install_only, args.previous)
        text = json.dumps(result, indent=2)
        if args.out:
            with args.out.open("x", encoding="utf-8") as stream:
                stream.write(text + "\n")
        print(text)
    except (ValueError, OSError, subprocess.SubprocessError, zipfile.BadZipFile) as exc:
        raise SystemExit(f"Rehearsal failed: {exc}") from None


if __name__ == "__main__":
    main()
