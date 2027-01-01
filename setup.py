"""Use the same explicit data-file list for the wheel and the portable skill."""
import ast
from pathlib import Path
from setuptools import setup

source = Path("skills/spite/scripts/spite.py").read_text(encoding="utf-8")
files = next(node.value.func.value.value.splitlines() for node in ast.parse(source).body
             if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
             and node.targets[0].id == "PACKAGE_FILES")
setup(package_data={"spite_cli": files})
