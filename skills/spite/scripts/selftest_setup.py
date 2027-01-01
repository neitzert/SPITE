"""Offline onboarding regressions. Run in an extracted skill with Python -IB."""
import argparse
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spite
import spite_setup as wizard


class SetupTests(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="setup space "))).resolve()
        self.folder = self.root / ".spite-setup"
        self.output = stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        stack.enter_context(patch.dict(os.environ, {"SPITE_MODEL": "", "SPITE_PROVIDER": ""}))
        self.info = dict(models=["model:1"], git_identity=True, docker=True, mcp=False)
        stack.enter_context(patch.object(wizard, "inventory", return_value=self.info))
        self.local = stack.enter_context(patch.object(wizard.api, "check_local"))
        self.opts = argparse.Namespace(root=self.root, mode="local", provider=None, model=None,
            local_model="model:1", preset="balanced", inspect=False, mcp=False, budget=None,
            contexts=None, tuning=None, out=None, compare=[])

    def test_inventory_privacy(self):
        with patch.dict(os.environ, OPENAI_API_KEY="sk-test-hidden"):
            self.opts.inspect = True
            wizard.setup(self.opts)
            self.assertFalse(self.folder.exists())
            self.local.assert_not_called()
            self.assertNotIn("sk-test-hidden", self.output.getvalue())

    def test_local_and_mcp(self):
        self.opts.mcp = True
        wizard.setup(self.opts)
        data = spite.read_profile(self.folder / "routes.json", {})
        self.assertTrue(data["local_only"])
        config = json.loads((self.folder / "mcp.json").read_bytes())["mcpServers"]["spite"]
        self.assertEqual(config["args"][-1], "serve")
        self.assertNotIn("--operator", config["args"])
        with self.assertRaises(SystemExit):
            wizard.setup(self.opts)

    def test_unknown_local(self):
        self.opts.local_model = "missing"
        with self.assertRaises(SystemExit):
            wizard.setup(self.opts)
        self.assertFalse(self.folder.exists())

    def test_hybrid(self):
        self.opts.mode, self.opts.provider, self.opts.model = "hybrid", "openai", "remote"
        wizard.setup(self.opts)
        settings = spite.read_profile(self.folder / "routes.json", {})
        self.assertEqual(settings["dirty_provider"], "ollama-native")
        self.assertEqual(settings["clean_provider"], "openai")
        self.assertFalse(settings["local_only"])

    def test_hosted_no_calibration(self):
        self.opts.mode, self.opts.provider, self.opts.model = "hosted", "openai", "remote"
        wizard.setup(self.opts)
        self.opts.provider = None
        with self.assertRaises(SystemExit), patch.object(wizard.opt, "calibrate", side_effect=AssertionError):
            wizard.optimize(self.opts)
        self.local.assert_not_called()

    def test_reject_secret(self):
        self.opts.mode, self.opts.provider, self.opts.model = "hosted", "openai", "sk-fake"
        with self.assertRaises(SystemExit):
            wizard.setup(self.opts)
        self.assertFalse(self.folder.exists())

    @staticmethod
    def calibrate(options):
        rows = [dict(context=c, decode_tps=t) for c, t in zip([8192, 12288, 16384], [30, 94, 100])]
        wizard.opt.atomic(options.out, dict(model=options.model, contexts=[r["context"] for r in rows],
                                            fingerprint="a" * 64, measurements=rows))

    def test_suggest_preserves_hybrid(self):
        self.opts.mode, self.opts.provider, self.opts.model = "hybrid", "openai", "remote"
        wizard.setup(self.opts)
        profile = wizard.load(self.opts)[3]
        suggestion = wizard.suggest(profile, [dict(model="reader", decode_tps=5), dict(model="fast", decode_tps=7)])
        self.assertEqual(profile["providers"]["local"]["model"], "model:1")
        self.assertEqual(suggestion["providers"]["local"]["model"], "fast")
        self.assertEqual(suggestion["providers"]["hosted"]["model"], "remote")
        self.assertEqual(suggestion["clean"], "hosted")
        self.assertEqual(suggestion["roles"]["auditor"], "alternate_reader")

    def test_presets(self):
        wizard.setup(self.opts)
        for preset, expected in (("eco", 8192), ("balanced", 12288), ("brrr", 16384)):
            self.opts.preset = preset
            with patch.object(wizard.opt, "calibrate", self.calibrate), \
                    patch.object(spite, "exercise_provider", return_value=(True, "ok")):
                wizard.optimize(self.opts)
            self.assertEqual(wizard.load(self.opts)[2]["recommended"], expected)

    def test_tool_failure(self):
        wizard.setup(self.opts)
        self.opts.compare = ["other:2"]
        with patch.object(wizard.opt, "calibrate", self.calibrate), \
                patch.object(spite, "exercise_provider", side_effect=[(False, "bad"), (True, "ok")]), \
                self.assertRaises(SystemExit):
            wizard.optimize(self.opts)
        _, _, report, profile = wizard.load(self.opts)
        self.assertEqual(report["winner"], "other:2")
        self.assertEqual(profile["providers"]["local"]["model"], "model:1")
        self.assertEqual(report["exercise"], "fail")

    def test_demo_requires_setup(self):
        with self.assertRaises(SystemExit):
            wizard.demo(self.opts)
        self.assertFalse(list(self.root.iterdir()))

    def test_existing_demo(self):
        wizard.setup(self.opts)
        (self.root / "spite-tally").mkdir()
        with self.assertRaises(SystemExit):
            wizard.demo(self.opts)

    def test_no_override(self):
        wizard.setup(self.opts)
        with patch.dict(os.environ, SPITE_PROVIDER="openai"), self.assertRaises(SystemExit):
            wizard.demo(self.opts)
        self.assertFalse((self.root / "spite-demo-dirty").exists())

    def test_options(self):
        for command in (["optimize", "--local", "--auto"], ["benchmark", "--auto"],
                        ["demo", "--local-only"], ["optimize", "--local", "--preset", "brrr"]):
            result = subprocess.run([sys.executable, "-IB", str(wizard.SCRIPT), *command],
                                    capture_output=True, timeout=15)
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn(b"Traceback", result.stderr)


if __name__ == "__main__":
    unittest.main()
