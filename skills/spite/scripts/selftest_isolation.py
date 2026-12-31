"""Offline boundary regressions. Set SPITE_TEST_DOCKER=1 to probe the installed image."""
import argparse
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spite
import spite_isolation as iso


class Isolation(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.ctx = spite.Ctx(argparse.Namespace(root=folder.name, target="synthetic"))
        self.ctx._cfg = {"clean_dir": "product"}
        self.ctx.clean.mkdir()
        self.ctx.dirty.mkdir()
        self.cfg = iso.defaults()

    def test_budget(self):
        for cpu, memory in ((0, 512), (True, 1024), (float("nan"), 512), (1, 0), (1, "512")):
            with self.assertRaises(ValueError):
                iso.limits(cpu, memory)
        for key, value in (("context", 10), ("residency", -1), ("roles", "web")):
            with self.assertRaises(ValueError):
                iso.validate(dict(self.cfg, **{key: {"builder": value}}), spite.ROLES)

    def test_network(self):
        self.cfg["roles"]["survey"] = "local"
        for provider, tools in (("openai", []), ("ollama-native", ["WebSearch"])):
            with self.assertRaises(SystemExit):
                iso.enforce(self.cfg, "survey", provider, tools)
        self.assertEqual(iso.enforce(self.cfg, "survey", "ollama-native", []), "local")

    def test_headroom(self):
        with patch.object(iso, "hardware", return_value={"gpus": []}), self.assertRaises(SystemExit):
            iso.enforce(dict(self.cfg, min_free_vram=500), "builder", "ollama-native", [])

    def test_snapshot(self):
        file = self.ctx.clean / "source"
        file.write_text("private")
        os.link(file, self.root / "other")
        try:
            (self.ctx.clean / "link").symlink_to(file)
        except OSError:
            if os.name != "nt":
                raise
        snapshot = self.root / "snapshot"
        spite.container_snapshot(self.ctx.clean, snapshot)
        self.assertFalse(list(snapshot.iterdir()))

    def test_bad_settings(self):
        iso.atomic(self.ctx.state / "isolation.json", {"cpus": 1})
        with self.assertRaises(SystemExit):
            iso.settings(self.ctx, spite.ROLES)

    def test_setup_network(self):
        spec = dict(kind="docker", image="python", limits=self.cfg)
        for value in ("none", "bridge"):
            self.cfg["setup_network"] = value
            for phase in ("test", "setup"):
                cmd = spite.sandboxed_argv(self.ctx, spec, ["true"], phase, self.root)
                self.assertEqual(cmd[cmd.index("--network") + 1], value if phase == "setup" else "none")
                self.assertIn("--read-only", cmd)
                self.assertIn("--pids-limit", cmd)
        with self.assertRaises(SystemExit):
            spite.sandboxed_argv(self.ctx, dict(spec, env={"API_TOKEN": "bad"}), ["true"], "test", self.root)

    def test_policy_matrix(self):
        for name in spite.spite_api.PROVIDERS:
            checks = iso.synthetic(spite, name, False, "")
            self.assertTrue(all(checks.values()), (name, checks))

    def test_dashboard(self):
        page = iso.dashboard(dict(scope="<script>", checks={"<script>": False}))
        self.assertNotIn("<script>", page)
        self.assertIn("FAIL", page)

    def test_records(self):
        self.assertFalse(iso.inspect_records(self.ctx, spite)[0])
        records = self.ctx.clean / "records"
        records.mkdir()
        (records / "x.json").write_text('{"side":"clean","seq":2,"prev_sha256":null}')
        with self.assertRaises(ValueError):
            iso.inspect_records(self.ctx, spite)

    @unittest.skipUnless(os.getenv("SPITE_TEST_DOCKER") == "1", "requires Docker")
    def test_docker(self):
        checks = iso.synthetic(spite, "ollama-native", True, "python:3.12-slim")
        self.assertTrue(all(checks.values()), checks)


if __name__ == "__main__":
    unittest.main()
