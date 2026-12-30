"""Offline release checks. SPITE_TEST_DOCKER=1 also tests a real isolated snapshot."""
import argparse
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spite
import spite_run
import spite_roadmap as roadmap


class RoadmapTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.ctx = spite.Ctx(argparse.Namespace(target="sample", root=str(self.root)))
        self.ctx._cfg = {"clean_dir": "product"}
        for path in (self.ctx.dirty, self.ctx.clean, self.ctx.state):
            path.mkdir(parents=True)
        self.env = patch.dict(os.environ, {"PRIVATE_TOKEN": "fixture",
                                           "OPENAI_API_KEY": "fixture", "SPITE_SECRET": "fixture"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_isolation(self):
        (self.ctx.dirty / "survey").mkdir()
        (self.ctx.dirty / "survey/notes").write_text("private research")
        for name in (".env", ".env.local", ".aws/config", ".git/config", ".netrc",
                     ".npmrc", ".spite/data", "provenance/file", "records/log"):
            f = self.ctx.clean / name
            f.parent.mkdir(exist_ok=True)
            f.write_text("private")
        (self.ctx.clean / "public.py").write_text("print('ok')")
        snapshot = self.root / "snapshot"
        spite.container_snapshot(self.ctx.clean, snapshot)
        self.assertEqual(list(snapshot.iterdir()), [snapshot / "public.py"])
        env = spite.scrubbed_env(self.ctx)
        self.assertFalse({"PRIVATE_TOKEN", "OPENAI_API_KEY", "SPITE_SECRET"} & env.keys())
        custom = {"sandbox": {"kind": "custom", "prefix": [sys.executable, "-I", "-c"]}}
        sandbox = spite.test_environment(self.ctx, custom, False)
        probe = "import os; assert 'PRIVATE_TOKEN' not in os.environ; assert os.listdir()==['public.py']"
        command = spite.sandboxed_argv(self.ctx, sandbox, [probe], "test", snapshot)
        subprocess.run(command, cwd=snapshot, env=env, check=True, timeout=15)
        with self.assertRaises(SystemExit):
            spite.test_environment(self.ctx, {"sandbox": {"kind": "custom"}}, False)
        self.assertFalse(spite.test_environment(self.ctx, {}, True)["sandboxed"])

    @unittest.skipUnless(os.getenv("SPITE_TEST_DOCKER") == "1", "requires Docker")
    def test_docker_boundary(self):
        (self.ctx.clean / ".env").write_text("private")
        (self.ctx.dirty / "survey.txt").write_text("private")
        (self.ctx.clean / "product").write_text("public")
        snapshot = self.root / "snapshot"
        spite.container_snapshot(self.ctx.clean, snapshot)
        env = spite.test_environment(self.ctx, {"sandbox": {"kind": "docker"}}, False)
        probe = ("import os; assert os.listdir('/work') == ['product']; "
                 "assert not {'OPENAI_API_KEY','PRIVATE_TOKEN','SPITE_SECRET'} & os.environ.keys(); "
                 "assert set(os.listdir('/sys/class/net')) <= {'lo'}; "
                 "assert os.statvfs('/work').f_flag & os.ST_RDONLY")
        command = spite.sandboxed_argv(self.ctx, env, ["python", "-I", "-c", probe], "test", snapshot)
        subprocess.run(command, cwd=snapshot, env=spite.scrubbed_env(self.ctx), check=True, timeout=60)

    def test_changes(self):
        pages = self.root / "pages"
        pages.mkdir()
        (pages / "first").write_text("before")
        (pages / "same").write_text("no change")
        (pages / "old").write_text("gone")
        before = roadmap.inventory(pages)
        record = {"step": "survey", "seq": 1, "result": "pass", "outputs": [
            {"path": "survey/raw/" + name, "sha256": value} for name, value in before.items()]}
        (self.ctx.dirty / "records").mkdir()
        spite.save_json(self.ctx.dirty / "records/02-survey-test.json", record)
        self.ctx.args.from_dir = pages
        self.ctx.args.check = True
        with contextlib.redirect_stdout(io.StringIO()):
            roadmap.changes(self.ctx, spite)
        (pages / "first").write_text("after")
        (pages / "old").unlink()
        (pages / "new").write_text("new")
        with contextlib.redirect_stdout(io.StringIO()) as capture, self.assertRaises(SystemExit) as exc:
            roadmap.changes(self.ctx, spite)
        self.assertEqual(exc.exception.code, 1)
        self.assertEqual(json.loads(capture.getvalue()), {"added": ["new"], "changed": ["first"], "removed": ["old"]})

    def test_impact(self):
        before = "C1 (core). Read\none file\nC2. Old\nC4. Unchanged"
        after = "C1 (core). Read\ntwo files\nC3. Export\nC4. Unchanged"
        (self.ctx.clean / "checks").write_text("C1 C2")
        delta = roadmap.impact(before, after, self.ctx.clean)
        self.assertEqual(delta, dict(added=["C3"], changed=["C1"], removed=["C2"],
                                     affected_without_test=["C3"], removed_still_cited=["C2"]))

    def test_private_dashboard(self):
        session = dict(requests=4, model="private", output_tokens=120, cost_usd=0.005)
        state = dict(status="verified", events=[dict(stage="build", exit=0, action="ready", seconds=5,
                                                     sessions=[session])])
        view = roadmap.render(state, spite_run.summary)
        self.assertIn("USD 0.005000", view)
        self.assertNotIn("private", view)
        state["status"] = state["events"][0]["stage"] = "<script>private</script>"
        session.pop("cost_usd")
        view = roadmap.render(state, spite_run.summary)
        self.assertNotIn("private", view)
        self.assertNotIn("USD", view)
        self.assertNotIn("<script", view)
        self.ctx.args.out = self.ctx.clean / "dashboard.html"
        with self.assertRaises(SystemExit):
            roadmap.dashboard(self.ctx, spite_run.summary)

    def test_release_order(self):
        path = self.root / "first.json"
        path.write_text("first release")
        def row(step, **checks):
            return 1, path, dict(step=step, result="pass", checks=checks)
        first = [row("test"), row("emit", spec_sha256="first")]
        update = row("emit", update_number=2, previous_release_record_sha256=spite.sc.sha256_file(path),
                     previous_frozen_spec_sha256="first")
        self.assertFalse(list(spite.sc.release_errors(first + [row("build"), row("test"), update])))
        self.assertTrue(list(spite.sc.release_errors(first + [row("build"), update])))
        repeated = row("emit", spec_sha256="first")
        self.assertFalse(list(spite.sc.release_errors(first + [repeated])))
        self.assertTrue(list(spite.sc.release_errors(first + [row("spec-received"), row("test"), repeated])))
        self.assertTrue(list(spite.sc.release_errors(first + [row("test"), row("emit", spec_sha256="second")])))
        path.write_text("changed")
        self.assertTrue(list(spite.sc.release_errors(first + [row("test"), update])))
        (self.root / "frozen-spec.md").write_text("test")
        (self.root / "frozen-spec.sha256").write_text("")
        self.assertFalse(spite.sc.verify_bundle(self.root)[0])

    def test_legacy_recovery(self):
        def cli(*args):
            spite.main(["--root", str(self.root), *args])
        cli("--provider", "ollama-native", "--model", "offline", "demo", "legacy", "--local-only")
        cli("run", "legacy")
        path = self.root / ".spite/legacy/run.json"
        state = json.loads(path.read_text())
        state["identity"].pop("fallbacks")
        state["status"] = "running"
        spite.save_json(path, state)
        before = path.read_bytes()
        with self.assertRaises(SystemExit):
            cli("resume", "legacy")
        self.assertEqual(before, path.read_bytes())
        cli("resume", "legacy", "--recover")
        migrated = json.loads(path.read_text())
        self.assertEqual(migrated["identity"]["fallbacks"], {})
        self.assertEqual(migrated["next"], "saved pages required")
        self.assertEqual(migrated["events"], state["events"])
        migrated["schema"] = 999
        spite.save_json(path, migrated)
        before = path.read_bytes()
        with self.assertRaises(SystemExit):
            cli("resume", "legacy")
        self.assertEqual(before, path.read_bytes())

    def test_reproducible_package(self):
        source = self.root / "spite"
        shutil.copytree(spite.SKILL_DIR, source)
        (source / "notes.md").write_text("private")
        (source / "scripts/extra.py").write_text("private")
        with patch.object(spite, "SKILL_DIR", source):
            args = argparse.Namespace(out=self.root)
            spite.cmd_package(args)
            target = self.root / "spite.skill"
            first = target.read_bytes()
            os.utime(source / "scripts/spite.py", (1000000000, 1000000000))
            spite.cmd_package(args)
            self.assertEqual(first, target.read_bytes())
            with zipfile.ZipFile(target) as z:
                self.assertEqual(z.namelist(), ["spite/" + name for name in spite.PACKAGE_FILES])
                self.assertNotIn("spite/notes.md", z.namelist())
                self.assertNotIn("spite/scripts/extra.py", z.namelist())


if __name__ == "__main__":
    unittest.main()
