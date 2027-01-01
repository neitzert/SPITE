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
import qualify
import rehearse
import hashlib
import benchmark
import spite_run
import spite_updates as updates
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

    def test_qualification_timings(self):
        session = dict(role="tester", model="local", ok=True, seconds=2, load_duration_ns=100000000,
                       eval_duration_ns=1000000000, output_tokens=100)
        failed = dict(session, ok=False, eval_duration_ns=2000000000, output_tokens=50)
        timings = qualify.role_timings({"stages": [{"sessions": [session, failed]}]})["tester"]
        self.assertEqual((timings["sessions"], timings["failed"], timings["decode_tps"],
                          timings["load_seconds"]), (2, 1, 50, 0.2))

    def test_bounded_recovery(self):
        budget = dict(fixture=1, implementation=1)
        checks = dict(sandboxed=True, synthetic_check="pass", diagnosis="assertion", problems=[])
        self.assertEqual(benchmark.next_repair(checks, budget), "fixture")
        self.assertEqual(benchmark.next_repair(dict(checks, synthetic_check="fail"), budget), "implementation")
        for override in (dict(synthetic_check="error"), dict(sandboxed=False), dict(problems=["timeout"]),
                         dict(diagnosis="execution"), dict(synthetic_check=None)):
            self.assertIsNone(benchmark.next_repair(dict(checks, **override), budget))
        self.assertIsNone(benchmark.next_repair(checks, dict(budget, fixture=0)))
        progress = dict(budget, previous_failures=3)
        self.assertIsNone(benchmark.next_repair(dict(checks, failed_cases=3), progress))
        self.assertIsNone(benchmark.next_repair(dict(checks, failed_cases=4), progress))
        self.assertEqual(benchmark.next_repair(dict(checks, failed_cases=1), progress), "fixture")

    def test_implementation_progress(self):
        suite = [{"path": "tests/a.py", "sha256": "abc"}]
        history = [(suite, 19), (suite, 9)]
        checks = dict(sandboxed=True, synthetic_check="fail", failed_cases=6)
        budget = dict(implementation=2, history=history)
        self.assertEqual(benchmark.next_repair(checks, budget, suite), "implementation")
        for changed in ([], [{"path": "tests/a.py", "sha256": "def"}]):
            self.assertIsNone(benchmark.next_repair(checks, budget, changed))
        for n in (0, 9, 10):
            self.assertIsNone(benchmark.next_repair(dict(checks, failed_cases=n), budget, suite))
        self.assertIsNone(benchmark.next_repair(checks, dict(budget, implementation=0), suite))

    def test_registry_choice(self):
        for case in ("words", "habits"):
            for enabled in (True, False):
                args = argparse.Namespace(case=case, provider="ollama-native", role=[], resume=True,
                                          corrections=1, direct_review=True, check_name=enabled)
                commands = list(benchmark.stages(self.root, args))
                self.assertEqual(commands[-2][0], "emit")
                self.assertEqual("--no-name-check" in commands[-2], not enabled)
                self.assertEqual(commands[-1][0], "verify")

    def test_qualification_threshold(self):
        names = "survey partition review freeze build test emit verify".split()
        stages = [{"stage": name, "exit": 0} for name in names]
        report = {"passed": True, "stages": stages}
        with patch.object(spite.sc, "verify_bundle", return_value=(True, [])) as verify:
            self.assertTrue(qualify.verified(report, "words", 899.99, self.root))
            self.assertFalse(qualify.verified(report, "words", 900, self.root))
            self.assertTrue(qualify.verified(report, "habits", 901, self.root))
            stages.insert(5, {"stage": "test", "exit": 1})
            stages.insert(6, {"stage": "interface-repair", "exit": 0})
            self.assertTrue(qualify.verified(report, "words", 30, self.root))
            verify.return_value = (False, [])
            self.assertFalse(qualify.verified(report, "words", 30, self.root))
            verify.return_value = (True, [])
            stages.pop(2)
            self.assertFalse(qualify.verified(report, "words", 30, self.root))

    def test_qualification_environment(self):
        args = argparse.Namespace(model="one", auditor="two", role=[("emit", "three")],
                                  tuning=self.root / "tune.json")
        args.tuning.write_text("{}")
        models = [{"name": name + ":latest", "digest": name} for name in ("one", "two", "three")]
        with patch.object(qualify, "local", side_effect=lambda base, path: (
                {"models": models} if path == "/api/tags" else {"version": "test"})):
            original = qualify.environment(args)
            self.assertEqual(original["roles"], {"auditor": "two", "emit": "three"})
            self.assertEqual(original, qualify.environment(args))
            models[-1]["digest"] = "new"
            self.assertNotEqual(original, qualify.environment(args))
            models.pop()
            with self.assertRaises(ValueError):
                qualify.environment(args)

    def test_streak_boundaries(self):
        count = spite.sc.streak_count
        self.assertEqual(count(4, 8, set()), 0)
        self.assertEqual(count(4, 8, {4, 5, 6}), 3)
        self.assertEqual(count(1, 10, set(range(1, 11)) - {2, 8}), 7)
        self.assertEqual(count(1, 10, set(range(1, 11)) - {2, 9}), 8)
        self.assertEqual(count(1, 5, {1, 3, 5}), 2)
        self.assertEqual(count(1, 5, {1, 4, 5}), 2)

    def test_count_repair(self):
        old = "C7. streak(1,10,[1,2,4,5,6,8,9,10])=8"
        fixed, log = spite.sc.calculate_examples(old)
        self.assertEqual(fixed, old[:-1] + "6")
        self.assertEqual(log, [old[4:] + " -> " + fixed[4:]])
        for item in (fixed, "streak(1,2,[1,1])=3", "streak(2,3,[4])=1",
                     "streak(1,1,[1])=0.5", "streak(1,2,[x])=1"):
            self.assertEqual(spite.sc.calculate_examples(item), (item, []))

    def test_reviewed_streak_cases(self):
        lint = spite.sc.habit_failures
        ok = "\n".join(spite.sc.HABIT_EXAMPLES)
        self.assertFalse(lint(ok))
        self.assertFalse(lint(ok + "\n| streak | ID | number of days | 0 on success, 3 on unknown ID |"))
        self.assertTrue(lint(ok + "\nC9. streak(1,2,[1 2])=1"))
        self.assertTrue(lint(""))
        for extra in ("streak(1,5,[1,3,5])=2.1", "streak(1,5,[1,3,5])=3", "streak(1,4,[2,2])=1", "streak(1,2,[3])=0",
                      "streak(2,3,[1])=0", "streak(1,3,[2,1])=2", "streak(1,2,[x])=1",
                      "C14. Two gaps in 14 days give a streak of 14."):
            with self.subTest(extra=extra):
                self.assertTrue(lint(ok + "\n" + extra))
        self.assertFalse(lint(ok + "\nC12 (core). streak(1, 2, []) = 0"))

    def test_draft_clarification(self):
        args = argparse.Namespace(case="habits", provider="ollama-native", role=[], corrections=2,
                                  check_name=True, qualification=True, direct_review=True)
        plan = list(benchmark.stages(self.root, args))
        draft = next(cmd for cmd in plan if cmd[0] == "partition")
        review = next(cmd for cmd in plan if cmd[0] == "review")
        self.assertIn("--check-streaks", review)
        self.assertEqual(draft[2:4], review[2:4])
        self.assertIn("through day 5 yield 2", draft[3])
        args.qualification = False
        self.assertIn(["partition", "demo"], list(benchmark.stages(self.root, args)))

    def test_qualification_fail_fast(self):
        argv = ["qualify", "--model", "local", "--auditor", "reader", "--fail-fast",
                "--tuning", "tune.json", "--out", str(self.root)]
        with patch.object(sys, "argv", argv), patch.object(qualify, "environment", return_value={}), \
                patch.object(qualify.subprocess, "run", return_value=subprocess.CompletedProcess([], 1)) as run:
            self.assertEqual(qualify.main(), 1)
        self.assertEqual(run.call_count, 1)
        report = json.loads(next(self.root.glob("qualification-*/results.json")).read_text())
        self.assertFalse(report["passed"])
        self.assertFalse(report["cases"]["habits"][0]["passed"])

    def test_qualification_drift(self):
        argv = ["qualify", "--model", "local", "--auditor", "reader",
                "--tuning", "tune.json", "--out", str(self.root)]
        def simulate(cmd, stdout, stderr):
            path = Path(cmd[cmd.index("--out") + 1]) / "synthetic"
            path.mkdir()
            (path / "benchmark.json").write_text(json.dumps({"passed": True, "stages": [{"stage": "verify"}]}))
            return subprocess.CompletedProcess(cmd, 0)
        with patch.object(sys, "argv", argv), patch.object(qualify, "environment", side_effect=[{}, {"server": "new"}]), patch.object(qualify.subprocess, "run", simulate):
            with self.assertRaisesRegex(SystemExit, "environment changed"):
                qualify.main()
        report = json.loads(next(self.root.glob("qualification-*/results.json")).read_text())
        self.assertFalse(report["passed"])
        self.assertFalse(report["cases"]["habits"][0]["passed"])

    def test_wire_bindings(self):
        mapping = spite.sc.wire_map(["cloud-export", "vendor-tag"])
        original = b'{"a": "cloud-export", "b": "vendor-tag"}'
        neutral = spite.sc.wire_view(original, mapping)
        self.assertEqual(neutral, b'{"a": "wiretoken0001", "b": "wiretoken0002"}')
        self.assertEqual(spite.sc.wire_view(neutral, mapping, restore=True), original)
        for ambiguous in (["foo", "foo-bar"], ["a/b"], ["wiretoken0001"], ["tag\\nvalue"]):
            with self.assertRaises(ValueError):
                spite.sc.wire_map(ambiguous)
        for data in (b"wiretoken0001", b"Cloud-Export", b"cloud-export2"):
            with self.assertRaises(ValueError):
                spite.sc.wire_view(data, mapping)
        for data in (b"wiretoken0003", b"wiretoken00010", b"vendor-tag", b"WIRETOKEN0001"):
            with self.assertRaises(ValueError):
                spite.sc.wire_view(data, mapping, restore=True)

    def test_blind_names(self):
        self.ctx._cfg.update(target_name="Nimbus Notes", marks=["Lists made easy", "Cloud Quill", "nb.io"])
        for name in ("Nimbus", "NIMBUS-NOTES", "sample", "CloudQuill Suite", "Lists made easy", "nb.io"):
            self.assertTrue(spite.blind_match(self.ctx, name), name)
        for name in ("Lists", "unknown", "Other"):
            self.assertFalse(spite.blind_match(self.ctx, name), name)
        for invalid in ("GUESS: | 99 | empty", "GUESS: !!! | 70 | blank", "GUESS: Other | 110 | too high"):
            with patch.object(spite, "run_session", return_value={"ok": True, "final": invalid}):
                self.assertFalse(spite.blind_identification(self.ctx, "spec")["ran"])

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

    def test_inventory_rejects_nested_env(self):
        pages = self.root / "pages"
        (pages / "sub").mkdir(parents=True)
        (pages / "sub/.env").write_text("PRIVATE=synthetic")
        with self.assertRaises(SystemExit):
            roadmap.inventory(pages)

    def test_inventory_rejects_hardlinks(self):
        pages = self.root / "pages"
        pages.mkdir()
        original = self.root / "other"
        original.write_text("outside")
        try:
            os.link(original, pages / "copy")
        except OSError:
            self.skipTest("filesystem does not support hard links")
        with self.assertRaises(SystemExit):
            roadmap.inventory(pages)

    def test_interrupted_renames(self):
        # The child has its own patched rename. os._exit deliberately bypasses cleanup.
        child = """
import argparse, os, sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import spite, spite_updates as updates
ctx=spite.Ctx(argparse.Namespace(root=sys.argv[2],target="sample",from_dir=Path(sys.argv[2])/"pages"))
original=Path.rename
def rename(src,dst):
    if sys.argv[4]=="before" and src==ctx.dirty/"survey":
        os._exit(73)
    result=original(src,dst)
    if ((sys.argv[4]=="between" and src==ctx.dirty/"survey") or
            (sys.argv[4]=="after" and dst==ctx.dirty/"survey")):
        os._exit(73)
    return result
Path.rename=rename
updates.install(ctx,sys.argv[3],spite.SOURCES_HEADER)
"""
        for point in ("before", "between", "after"):
            with self.subTest(point=point):
                root = self.root / point
                pages = root / "pages"
                pages.mkdir(parents=True)
                (pages / "new").write_text("approved")
                ctx = spite.Ctx(argparse.Namespace(root=str(root), target="sample", from_dir=pages))
                survey = ctx.dirty / "survey"
                survey.mkdir(parents=True)
                (survey / "old").write_text("prior")
                pin = spite.sc.snapshot_digest(roadmap.inventory(pages))
                proc = subprocess.run([sys.executable, "-I", "-c", child, str(Path(__file__).parent),
                                       str(root), pin, point], timeout=30)
                self.assertEqual(proc.returncode, 73)
                self.assertEqual(survey.exists(), point != "between")
                updates.install(ctx, pin, spite.SOURCES_HEADER)
                self.assertEqual((survey / "raw/new").read_text(), "approved")
                saved = list((ctx.dirty / "set-aside").glob("update-*/survey/old"))
                self.assertEqual([p.read_text() for p in saved], ["prior"])
                self.assertFalse((ctx.state / "survey-swap.json").exists())

    def test_interrupted_start(self):
        child = """
import argparse, os, sys
sys.path.insert(0,sys.argv[1])
import spite, spite_updates as updates
ctx=spite.Ctx(argparse.Namespace(root=sys.argv[2],target="sample"))
ctx._cfg={"clean_dir":"product"}
updates.atomic=lambda *args: os._exit(73)
updates.record_start(ctx,spite,{"update_cycle":{}},{"previous_release_record_sha256":"prior"})
"""
        proc = subprocess.run([sys.executable, "-I", "-c", child, str(Path(__file__).parent), str(self.root)],
                              timeout=30)
        self.assertEqual(proc.returncode, 73)
        fields = {"previous_release_record_sha256": "prior"}
        for stage in ("survey", "partition", "review", "freeze", "build", "test", "emit"):
            with self.subTest(stage=stage), self.assertRaisesRegex(SystemExit, "Repeat the original update"):
                updates.require_stage(self.ctx, spite, stage)
        with self.assertRaises(SystemExit):
            updates.record_start(self.ctx, spite, {"update_cycle": {}}, dict(fields, snapshot_sha256="drift"))
        updates.record_start(self.ctx, spite, {"update_cycle": {}}, fields)
        self.assertEqual(len(spite.records_of(self.ctx.dirty, "update-start")), 1)
        self.assertIn("started", self.ctx.cfg["update_cycle"])

    def test_swap_journal_escape(self):
        marker = self.ctx.state / "survey-swap.json"
        spite.save_json(marker, {"snapshot": "pin", "backup": "../outside"})
        with self.assertRaises(SystemExit):
            updates.recover_swap(self.ctx, "pin")
        self.assertTrue(marker.exists())

    def test_reviewed_delta(self):
        old = "C1. first\nC2. prior\nC3. withdrawn"
        new = "C1. first\nC2. revised\nC4. new"
        good = "## Added\nC4. extra\n## Changed\nC2. now revised\n## Removed\nC3."
        self.assertFalse(roadmap.delta_errors(old, new, good))
        for bad in (good.replace("C4", "C1"), good.replace("C3", "C2"),
                    good.replace("Changed", "Added"), good + "\nC1."):
            self.assertTrue(roadmap.delta_errors(old, new, bad))
        self.assertTrue(roadmap.delta_errors(old, new + "\nC1. duplicate", good))

    def test_changed_behavior(self):
        tests = self.ctx.clean / "tests"
        tests.mkdir()
        path = tests / "test_product.py"
        path.write_text("def test_C1():\n    assert count('a') == 1\ndef test_C2():\n    assert count('') == 0\n")
        before = updates.test_evidence(tests)
        impact = dict(added=["C3"], changed=["C1"], removed=["C2"])
        path.write_text("def test_C1_renamed():\n    'new label'\n    assert count('a') == 1  # C3\n")
        self.assertEqual(updates.missing_changes(before, updates.test_evidence(tests), impact), ["C1", "C3"])
        path.write_text("def test_C1():\n    assert count('a b') == 2\ndef test_C3():\n    pass\n")
        self.assertEqual(updates.missing_changes(before, updates.test_evidence(tests), impact), ["C3"])
        path.write_text(path.read_text().replace("pass", "assert count('x y z') == 3"))
        self.assertEqual(updates.missing_changes(before, updates.test_evidence(tests), impact), [])
        delta = roadmap.impact("C1. old\nC2. stale", "C1. new\nC3. extra", tests)
        self.assertEqual(delta["removed_still_cited"], [])
        path.write_text(path.read_text() + "# C2\n")
        self.assertEqual(roadmap.impact("C2. stale", "C3. extra", tests)["removed_still_cited"], ["C2"])

    def test_snapshot_rollback(self):
        pages = self.root / "pages"
        pages.mkdir()
        (pages / "new").write_text("current")
        self.ctx.args.from_dir = pages
        survey = self.ctx.dirty / "survey"
        survey.mkdir()
        (survey / "old").write_text("preserved")
        rename = Path.rename

        def fail_install(src, dest):
            if src.parent.name.startswith("stage-"):
                raise OSError("simulated failure")
            return rename(src, dest)

        pin = spite.sc.snapshot_digest(roadmap.inventory(pages))
        with patch.object(Path, "rename", fail_install), self.assertRaises(OSError):
            updates.install(self.ctx, pin, spite.SOURCES_HEADER)
        self.assertEqual((survey / "old").read_text(), "preserved")
        self.assertFalse((survey / "raw").exists())
        updates.install(self.ctx, pin, spite.SOURCES_HEADER)
        self.assertEqual(roadmap.inventory(survey / "raw"), roadmap.inventory(pages))

    def test_approval_evidence(self):
        path = self.root / "release.json"
        path.write_text("initial")
        clean = [(1, path, dict(step="emit", result="pass", checks={"spec_sha256": "prior"}))]
        info = dict(snapshot_sha256=spite.sc.snapshot_digest({"page": "original"}),
                    previous_release_record_sha256=spite.sc.sha256_file(path),
                    previous_frozen_spec_sha256="prior")
        dirty = [(i, path, dict(step=name, result="pass", checks=info)) for i, name in enumerate(
            ("update-start", "survey", "partition", "review", "freeze"), 1)]
        output = {"path": "survey/raw/page", "sha256": "original"}
        dirty[1][2]["outputs"] = [output]
        self.assertFalse(list(spite.sc.snapshot_errors(dirty, clean)))
        self.assertTrue(list(spite.sc.snapshot_errors(dirty[:-1], clean)))
        self.assertTrue(list(spite.sc.snapshot_errors(dirty[:2] + dirty[3:], clean)))
        output["sha256"] = "changed"
        self.assertTrue(list(spite.sc.snapshot_errors(dirty, clean)))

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
        view = roadmap.render(dict(roadmap.run_view(state), releases=[], isolation={}, updating=False,
                                   working_tree="clean", opening_interrupted=False, next_action="Review"))
        self.assertIn("USD 0.005000", view)
        self.assertNotIn("private", view)
        state["status"] = state["events"][0]["stage"] = "<script>private</script>"
        session.pop("cost_usd")
        view = roadmap.render(dict(roadmap.run_view(state), releases=[], isolation={}, updating=False,
                                   working_tree="clean", opening_interrupted=False, next_action="Review"))
        self.assertNotIn("private", view)
        self.assertNotIn("USD", view)
        self.assertNotIn("<script", view)
        self.ctx.args.out = self.ctx.clean / "dashboard.html"
        with self.assertRaises(SystemExit):
            roadmap.dashboard(self.ctx, spite)

    def test_combined_dashboard(self):
        secret = "<script>PRIVATE_TOKEN /synthetic/operator/source.txt</script>"
        state = dict(status=secret, next=secret, events=[
            dict(stage=secret, seconds=3, exit=0, action=secret,
                 sessions=[dict(requests=1, output_tokens=60, eval_duration_ns=2000000000,
                                model=secret, error=secret, source=secret)])])
        spite.save_json(self.ctx.state / "run.json", state)
        spite.save_json(self.ctx.clean / "spite.json", {})
        spite.save_json(self.ctx.dirty / "spite.json", dict(clean_dir="product", auto_push=True))
        for ext in ("html", "json"):
            path = self.root / ("summary." + ext)
            args = ["--root", str(self.root), "dashboard", "sample", "--out", str(path)]
            with patch.object(spite, "anchor") as anchor:
                spite.main(args)
                anchor.assert_not_called()
            text = path.read_text(encoding="utf-8")
            for marker in ("PRIVATE_TOKEN", "operator/source", "<script", str(self.root), "sample"):
                self.assertNotIn(marker, text)
            self.assertIn("Review the project gate", text)
            self.assertIn("separate roots", text)
            with self.assertRaises(SystemExit):
                spite.main(args)
            self.assertEqual(path.read_text(encoding="utf-8"), text)
        data = json.loads(text)
        self.assertEqual(data["metrics"]["decode_tps"], 30)
        self.assertEqual(data["events"][0]["stage"], "other")
        self.assertEqual(data["status"], "unavailable")

    def test_dashboard_without_assisted_run(self):
        spite.save_json(self.ctx.clean / "spite.json", {})
        data = roadmap.snapshot(self.ctx, spite)
        self.assertIsNone(data["metrics"]["requests"])
        self.assertEqual(data["releases"], [])
        self.assertFalse(data["isolation"]["export verification"])
        self.assertFalse((self.ctx.state / "run.json").exists())
        for folder in (self.ctx.state, self.ctx.clean, self.ctx.dirty):
            self.ctx.args.out = folder / "blocked.json"
            with self.assertRaises(SystemExit):
                roadmap.dashboard(self.ctx, spite)

    def test_dashboard_working_tree(self):
        spite.save_json(self.ctx.clean / "spite.json", {})
        (self.ctx.clean / ".git").mkdir()
        for code, output, state in ((0, "", "clean"), (0, "?? secrets.env\0", "modified"),
                                    (0, "M  secrets.env\0", "modified"), (1, "", "unavailable")):
            result = subprocess.CompletedProcess([], code, output, "private-error")
            with self.subTest(state=state), patch.object(spite, "git", return_value=result), \
                    patch.object(spite_run, "decide", return_value=(None, "verify")):
                data = roadmap.snapshot(self.ctx, spite)
                self.assertEqual(data["working_tree"], state)
                if state == "modified":
                    self.assertIn("uncommitted", data["next_action"])
                for view in (json.dumps(data), roadmap.render(data)):
                    self.assertNotIn("secrets.env", view)
                    self.assertNotIn("private-error", view)
                    self.assertIn(state, view)
        with patch.object(spite, "git", side_effect=FileNotFoundError):
            self.assertEqual(roadmap.working_tree(self.ctx.clean, spite), "unavailable")

    def test_dashboard_decisions(self):
        spite.save_json(self.ctx.clean / "spite.json", {})
        for reason, expected in (("freeze", "before freezing"), ("qa", "Answer"),
                                 ("verify", "Check Git access"), ("failed test", "Diagnose")):
            with self.subTest(reason=reason), patch.object(spite_run, "decide", return_value=(None, reason)):
                self.assertIn(expected, roadmap.workspace_view(self.ctx, spite, "waiting")["next_action"])
        self.assertIn("active run", roadmap.workspace_view(self.ctx, spite, "running")["next_action"])
        self.ctx.args.out = self.root / "invalid.json"
        (self.ctx.state / "run.json").write_text("invalid")
        with self.assertRaises(SystemExit):
            roadmap.dashboard(self.ctx, spite)
        self.assertFalse(self.ctx.args.out.exists())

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

    def test_workspace_migration(self):
        source, dest = self.root / "source", self.root / "copy"
        source.mkdir()

        def cli(*args):
            spite.main(["--root", str(source), *args])

        cli("--provider", "ollama-native", "--model", "offline", "demo", "legacy", "--local-only")
        cli("run", "legacy")
        dirty = source / "spite-legacy-dirty"
        settings = dirty / "spite.json"
        cfg = json.loads(settings.read_bytes())
        cfg.update(auto_push=True, dirty_backup={"branch": "old"})
        spite.save_json(settings, cfg)
        spite.commit(dirty, "old settings")
        blocked = ".git/spite-closed-destinations"
        (dirty / blocked).write_text("example/product\n")
        state = source / ".spite/legacy/run.json"
        old = json.loads(state.read_bytes())
        old["identity"].pop("fallbacks")
        old["status"] = "running"
        old["options"]["from_dir"] = str(source / "pages")
        spite.save_json(state, old)
        before = state.read_bytes()
        args = ("migrate", "legacy", "--to", str(dest))
        with patch.object(spite, "anchor") as anchor:
            cli(*args, "--plan")
            self.assertFalse(dest.exists())
            with patch.object(spite.spite_migrate, "copy_repo", side_effect=OSError):
                with self.assertRaises(SystemExit):
                    cli(*args)
            self.assertFalse(dest.exists())
            self.assertEqual(state.read_bytes(), before)
            cli(*args)
            cli(*args, "--check-rollback")
            anchor.assert_not_called()
        migrated = json.loads((dest / ".spite/legacy/run.json").read_bytes())
        self.assertNotIn("from_dir", migrated["options"])
        self.assertEqual(migrated["identity"]["fallbacks"], {})
        self.assertEqual(migrated["events"], old["events"])
        self.assertFalse(json.loads((dest / dirty.name / "spite.json").read_bytes())["auto_push"])
        self.assertTrue((dest / dirty.name / ".git/hooks/pre-push").exists())
        self.assertIn("example/product", (dest / dirty.name / blocked).read_text().splitlines())
        for name in (dirty.name, cfg["clean_dir"]):
            self.assertFalse(spite.git(dest / name, "remote", check=True).stdout)
            for record in (source / name / "records").glob("*.json"):
                self.assertEqual(record.read_bytes(), (dest / record.relative_to(source)).read_bytes())
        with self.assertRaises(SystemExit):
            cli(*args)
        with self.assertRaises(SystemExit):
            spite.main(["--root", str(dest), "resume", "legacy"])
        spite.main(["--root", str(dest), "resume", "legacy", "--recover"])
        self.assertEqual(state.read_bytes(), before)
        cli(*args, "--check-rollback")
        state.write_bytes(before + b" ")
        with self.assertRaisesRegex(SystemExit, "differs"):
            cli(*args, "--check-rollback")

    def test_migration_refusals(self):
        source, dest = self.root / "original", self.root / "next"
        source.mkdir()
        spite.main(["--root", str(source), "demo", "legacy"])
        args = ["--root", str(source), "migrate", "legacy", "--to"]
        with self.assertRaisesRegex(SystemExit, "outside"):
            spite.main(args + [str(source / "inside")])
        dirty = source / "spite-legacy-dirty"
        state = source / ".spite/legacy/run.json"
        spite.save_json(state, {"schema": 999})
        with self.assertRaisesRegex(SystemExit, "Unsupported assisted"):
            spite.main(args + [str(dest)])
        state.unlink()
        file = next((dirty / "records").glob("*.json"))
        file.write_text("invalid")
        with self.assertRaisesRegex(SystemExit, "uncommitted"):
            spite.main(args + [str(dest)])
        spite.commit(dirty, "bad record")
        with self.assertRaises(SystemExit):
            spite.main(args + [str(dest)])
        self.assertFalse(dest.exists())

    def test_rehearsal_install(self):
        with contextlib.redirect_stdout(io.StringIO()):
            spite.cmd_package(argparse.Namespace(out=self.root / "build"))
        archive = self.root / "build/spite.skill"
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        report = rehearse.rehearse(archive, digest, self.root / "install dir", True)
        self.assertEqual(report["mode"], "install-only")
        self.assertNotIn("previous_sha256", report)
        self.assertNotIn("previous_version", report)
        self.assertTrue(report["reproduced"])
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            rehearse.install(archive, "0" * 64, self.root)
        with zipfile.ZipFile(archive, "a") as package:
            package.writestr("../unexpected", "changed")
        with self.assertRaisesRegex(ValueError, "checkout"):
            rehearse.install(archive, hashlib.sha256(archive.read_bytes()).hexdigest(), self.root)
        self.assertFalse((self.root / "temporary profile").exists())
        with patch.object(sys, "argv", ["rehearse.py", str(archive), "--sha256", digest,
                                       "--out", str(archive)]), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as exc:
                rehearse.main()
            self.assertEqual(exc.exception.code, 2)

    def test_previous_archive_selection(self):
        self.assertCountEqual(rehearse.PUBLISHED.values(), ["0.8.0", "0.9.0", "1.0.0", "1.1.0"])
        for index, version in enumerate(list(rehearse.PUBLISHED.values())):
            folder = self.root / str(index)
            folder.mkdir()
            archive = folder / "renamed.skill"
            with zipfile.ZipFile(archive, "w") as package:
                package.writestr("spite/scripts/spite.py", version)
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            with patch.dict(rehearse.PUBLISHED, {digest: version}):
                cli, selected = rehearse.install_previous(archive, folder)
                self.assertEqual(selected, digest)
                self.assertEqual(cli.read_text(), rehearse.PUBLISHED[selected])

    def test_previous_archive_pin(self):
        previous = self.root / "previous.skill"
        with zipfile.ZipFile(previous, "w") as archive:
            archive.writestr("spite/scripts/spite.py", "raise SystemExit(0)")
        with self.assertRaisesRegex(ValueError, "pinned release"):
            rehearse.install_previous(previous, self.root)
        self.assertFalse((self.root / "previous").exists())
        with self.assertRaisesRegex(ValueError, "full pipeline"):
            rehearse.rehearse(previous, "bad", self.root, True, previous)

    def test_rehearsal_verdict(self):
        for status, output in [(125, b"RESULT: PROBLEMS FOUND"), (1, b""), (0, b"RESULT: consistent")]:
            with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], status, output)):
                with self.assertRaises(ValueError):
                    rehearse.run([], self.root, {}, reject=True)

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
