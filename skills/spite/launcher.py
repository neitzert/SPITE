"""Keep the CLI and its worker imports isolated from the caller's directory."""
from pathlib import Path
import subprocess
import sys


def main():
    script = Path(__file__).resolve().parent / "scripts" / "spite.py"
    return subprocess.call([sys.executable, "-IB", str(script), *sys.argv[1:]])
