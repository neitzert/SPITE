"""Offline checks for assisted runs and local calibration."""
import argparse
import json
import os
import subprocess
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spite
import spite_run as run
import spite_optimize as opt
import spite_providers as providers


def record(step, n, result="pass", **checks):
    return dict(seq=n, step=step, result=result, checks=checks)


class TestPlan(unittest.TestCase):
    def setUp(self):
        self.d = [record(name, i+1, sha256="abc") for i, name in enumerate(
            ("gate", "survey", "partition", "review", "freeze"))]
        self.c = [record("spec-received", 1, sha256="abc"), record("build", 2),
                  record("test", 3), record("emit", 4)]

    def decide(self, d=5, c=4, mode="saved", pending=False, pages="inputs", retry=False):
        return run.decide(self.d[:d], self.c[:c], mode, pending, pages, retry)

    def test_manual(self):
        self.assertEqual(self.decide(0)[1], "gate")
        for mode in (None, "stop"):
            self.assertEqual(self.decide(mode=mode)[1], "terms")
        self.assertEqual(self.decide(pending=True)[1], "qa")
        self.assertEqual(self.decide(4)[1], "freeze")
        self.assertEqual(self.decide(c=3)[1], "emit")
        self.assertEqual(self.decide()[1], "verify")
        self.assertIsNone(self.decide(c=0)[0])
        self.assertIsNone(self.decide(1, pages=None)[0])

    def test_resume(self):
        for i, name in enumerate(("survey", "partition", "review"), 1):
            self.assertEqual(self.decide(i)[0], name)
        self.assertEqual(self.decide(c=1)[0], "build")
        self.assertEqual(self.decide(c=2)[0], "test")
        self.c.append(record("build", 5))
        self.assertEqual(self.decide(c=5)[0], "test")
        self.d.append(record("update-start", 6))
        self.assertEqual(self.decide(d=6)[0], "survey")

    def test_retry(self):
        for reason, expected in (("coverage", "test"), ("discovery", "test"),
                                 ("provenance", "build"), ("assertion", None), ("setup", None)):
            self.c[2] = record("test", 3, "fail", diagnosis=reason)
            self.assertIsNone(self.decide()[0])
            self.assertEqual(self.decide(retry=True)[0], expected)

    def test_repair_never_becomes_rebuild(self):
        self.c[1] = record("build", 2, "fail", mode="fix")
        self.assertEqual(self.decide(retry=True), ("build", "fix"))

    def test_failed_blind_check_needs_review(self):
        self.d[4] = record("blind-test", 5, "fail")
        self.assertEqual(self.decide(), (None, "review after blind identification"))

    def test_summary(self):
        data = run.summary(dict(status="completed", events=[dict(stage="build", exit=0, action="ready",
                           seconds=12, sessions=[dict(requests=4, model="private", output_tokens=300)])]))
        self.assertEqual(data["requests"], 4)
        self.assertIsNone(data["input_tokens"])
        self.assertNotIn("private", str(data))

        self.assertIsNone(data["decode_tps"])
        self.assertIsNone(data["load_seconds"])
        self.assertEqual(data["stage_tps"], 25)

    def test_weighted_throughput(self):
        sessions = [dict(output_tokens=n, eval_duration_ns=t * 10**9, load_duration_ns=500000000)
                    for n, t in [(200, 1), (300, 3)]]
        report = run.summary(dict(status="completed", events=[
            dict(stage="review", exit=0, action="ready", seconds=10, sessions=sessions)]))
        self.assertEqual(report["decode_tps"], 125)
        self.assertEqual(report["stage_tps"], 50)
        self.assertEqual(report["load_seconds"], 1)
        self.assertIsNone(report["prompt_seconds"])

    def test_local_fallback_profile(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "routes.json"
            profile = dict(providers={"a": dict(type="ollama-native", model="primary"),
                                      "b": dict(type="ollama", model="secondary")},
                           dirty="a", clean="a", local_only=True, fallbacks={"builder": "b"})
            path.write_text(json.dumps(profile))
            self.assertEqual(spite.read_profile(path, {})["fallbacks"]["builder"]["model"], "secondary")
            profile["providers"]["b"]["type"] = "openai"
            path.write_text(json.dumps(profile))
            with self.assertRaises(SystemExit):
                spite.read_profile(path, {})

    def test_opencode(self):
        with patch.dict(os.environ, SPITE_OPENCODE_IMAGE="worker@sha256:" + "c"*64), \
                patch("shutil.which", return_value="docker"), patch("subprocess.run") as proc:
            providers.endpoint("opencode", "local/example")
            proc.return_value = subprocess.CompletedProcess([], 0, '{"content":"done"}')
            choice = providers.worker_turn("opencode", dict(model="local/example", messages=[]), 10)
            self.assertEqual(choice["message"]["content"], "done")
            argv = proc.call_args.args[0]
            for option in ("--standalone", "--pull=never", "opencode", "--read-only"):
                self.assertIn(option, argv)
            for option in ("--mount", "-v", "CODEX_API_KEY"):
                self.assertNotIn(option, argv)

    def test_lock(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "lease"
            with run.lock(path):
                with self.assertRaises(SystemExit):
                    with run.lock(path):
                        self.fail()
            with run.lock(path):
                pass

    def test_stage_interruptions(self):
        # Exit after the controller saves "running" but before a worker returns.
        child = """
import os, sys, types
sys.path.insert(0,sys.argv[1])
import spite, spite_run
def interrupt(cmd):
    os._exit(73 if sys.argv[3] in cmd else 74)
spite_run.subprocess=types.SimpleNamespace(run=interrupt)
spite.main(["--root",sys.argv[2],"run","sample","--restart","--from-dir",sys.argv[2]])
"""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            cli = lambda *args: spite.main(["--root", d, *args])
            cli("--provider", "ollama-native", "--model", "offline", "demo", "sample")
            ctx = spite.Ctx(argparse.Namespace(root=d, target="sample"))
            cfg = spite.load_json(ctx.clean / "spite.json")
            cfg["sandbox"]["kind"] = "docker"
            spite.save_json(ctx.clean / "spite.json", cfg)
            state = ctx.state / "run.json"
            for stage in ("survey", "partition", "review", "build", "test"):
                with self.subTest(stage=stage):
                    proc = subprocess.run([sys.executable, "-I", "-c", child, str(Path(__file__).parent),
                                           d, stage], timeout=30)
                    self.assertEqual(proc.returncode, 73)
                    before = state.read_bytes()
                    self.assertEqual(json.loads(before)["next"], stage)
                    with self.assertRaises(SystemExit):
                        cli("resume", "sample")
                    self.assertEqual(state.read_bytes(), before)
                    side = "clean" if stage in ("build", "test") else "dirty"
                    with patch.object(run, "subprocess") as worker:
                        worker.run.return_value.returncode = 0
                        cli("resume", "sample", "--recover", "--max-steps", "1")
                        worker.run.assert_called_once()
                        self.assertIn(stage, worker.run.call_args.args[0])
                    # Crash after the stage record but before the progress file is saved.
                    spite.write_record(getattr(ctx, side), stage, side, [], [], {}, "pass")
                    state.write_bytes(before)
                    with patch.object(run, "subprocess") as worker:
                        worker.run.return_value.returncode = 0
                        cli("resume", "sample", "--recover", "--max-steps", "1")
                        if stage in ("review", "test"):
                            worker.run.assert_not_called()
                            expected = "freeze" if stage == "review" else "emit"
                            self.assertEqual(json.loads(state.read_bytes())["next"], expected)
                        else:
                            worker.run.assert_called_once()
                            expected = {"survey": "partition", "partition": "review", "build": "test"}[stage]
                            self.assertIn(expected, worker.run.call_args.args[0])
                    if stage == "review":
                        spite.write_record(ctx.dirty, "freeze", "dirty", [], [], {"sha256": "abc"}, "pass")
                        spite.write_record(ctx.clean, "spec-received", "clean", [], [], {"sha256": "abc"},
                                           "pass", other=ctx.dirty)

    def test_cli(self):
        with tempfile.TemporaryDirectory() as d:
            def cli(*args):
                spite.main(["--root", d, *args])
            cli("--provider", "ollama-native", "--model", "fake", "demo", "sample", "--local-only")
            path = Path(d) / ".spite/sample/run.json"
            cli("run", "sample", "--plan")
            self.assertFalse(path.exists())
            cli("run", "sample")
            self.assertEqual(json.loads(path.read_text())["next"], "saved pages required")
            cli("cancel", "sample")
            with self.assertRaises(SystemExit):
                cli("resume", "sample")
            cli("run", "sample", "--restart")
            with self.assertRaises(SystemExit):
                cli("--model", "other", "resume", "sample")


class TestOptimization(unittest.TestCase):
    def test_memory_pressure(self):
        tag = dict(name="model:latest", digest="same", size=18 * 1048576)
        active = []
        def inventory(base, endpoint, timeout):
            return dict(models=[tag] if endpoint == "/api/tags" else active)
        with patch.object(opt, "hardware", return_value=dict(gpus=[dict(free_mib=10)])), \
                patch.object(opt, "local", side_effect=inventory):
            with self.assertRaisesRegex(SystemExit, "18 MiB"):
                opt.check_memory("model", "stop")
            active.append(dict(name="alias", digest="same", size_vram=9 * 1048576))
            self.assertIsNone(opt.memory_warning("model"))
            active[0]["size_vram"] = 4 * 1048576
            self.assertIn("14 MiB", opt.memory_warning("model"))
        with patch.object(opt, "hardware", return_value=dict(gpus=[])):
            self.assertIsNone(opt.memory_warning("model"))

    def test_live_calibration_fixture(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "tune.json"
            args = ["--model", "local", "--vram-guard", "off", "optimize", "--local", "--out", str(path),
                    "--contexts", "8192", "12288", "--trials", "1"]
            measured = []
            def fake(base, endpoint, body=None, timeout=None):
                if endpoint == "/api/chat":
                    n = body["options"]["num_ctx"]
                    measured.append(n)
                    return dict(done=True, eval_count=100, eval_duration=10**9 if n == 8192 else 2*10**9,
                                prompt_eval_count=200, prompt_eval_duration=10**9)
                self.assertEqual(endpoint, "/api/ps")
                return dict(models=[{"name":"local", "context_length":measured[-1]}])
            with patch.object(spite.spite_api, "check_local"), patch.object(opt, "fingerprint", return_value="key"), \
                    patch.object(opt, "local", side_effect=fake):
                spite.main(args)
                spite.main(args)
                self.assertEqual(measured, [8192, 8192, 12288, 12288])
                self.assertEqual(opt.read_profile(path, "key")["recommended"], 8192)

    def test_resident_context(self):
        rows = [dict(context=c, decode_tps=t) for c, t in [(8192, 200), (12288, 180), (24576, 175)]]
        profile = dict(contexts=[8192, 12288, 24576], recommended=8192, measurements=rows)
        item = dict(name="local:latest", size=100, size_vram=100, context_length=12288)
        with patch.object(opt, "local", return_value={"models": [item]}):
            self.assertEqual(opt.resident_context("base", "local", profile), 12288)
            self.assertEqual(opt.resident_context("base", "other", profile), 0)
            for ctx in (24576, 32768, None):
                item["context_length"] = ctx
                self.assertEqual(opt.resident_context("base", "local", profile), 0)
            item.update(context_length=12288, size_vram=90)
            self.assertEqual(opt.resident_context("base", "local", profile), 0)
        with patch.object(opt, "local", side_effect=TimeoutError):
            self.assertEqual(opt.resident_context("base", "local", profile), 0)

    def test_budget(self):
        profile = dict(contexts=[8192, 12288], recommended=8192)
        p = {"messages": ["small"]}
        self.assertEqual(opt.context_for(profile, p), 8192)
        self.assertEqual(opt.context_for(profile, p, 12288), 12288)
        p["messages"] = ["x"*6000]
        self.assertEqual(opt.context_for(profile, p), 12288)
        p["messages"] = ["x"*14000]
        with self.assertRaisesRegex(ValueError, r"Estimated requirement \d+ tokens.*largest measured context 12288"):
            opt.context_for(profile, p)

    def test_native_context_budget(self):
        profile = dict(contexts=[8192, 12288], recommended=8192)
        native = {"role": "assistant", "content": "x" * 4700}
        message = dict(native, _native=native)
        payload = {"messages": [message]}
        self.assertEqual(opt.context_for(profile, payload), 8192)
        self.assertEqual(opt.context_for(profile, payload, prefix=(0, 100)), 8192)
        self.assertIs(payload["messages"][0]["_native"], native)
        native["thinking"] = "y" * 2000
        self.assertEqual(opt.context_for(profile, payload), 12288)
        native["thinking"] *= 5
        with self.assertRaises(ValueError):
            opt.context_for(profile, payload)

    def test_duplicate_compaction(self):
        old = dict(role="tool", content="a"*300, tool_call_id="read1")
        new = dict(old, tool_call_id="read2")
        other = dict(old, content="b"*300)
        compact = opt.compact([old, new, other])
        self.assertEqual(compact[0], old)
        self.assertIn("read1", compact[1]["content"])
        self.assertEqual(compact[2], other)
        self.assertEqual(new["content"], old["content"])

    def test_native(self):
        _, data = providers.encode("ollama", dict(model="a", messages=[], _context=8192, _keep_alive=30, max_tokens=1024), None)
        self.assertEqual(data["keep_alive"], 30)
        self.assertEqual(data["options"], dict(num_ctx=8192, num_predict=1024))

    def test_speed(self):
        self.assertEqual(opt.choose([dict(context=n, decode_tps=t) for n, t in
                                     [(8192, 100), (12288, 93), (24576, 8)]]), 8192)
        with self.assertRaises(ValueError):
            opt.rate(100, 0)
        self.assertEqual(opt.rate(50, 500000000), 100)

    def test_cache(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "profile"
            opt.atomic(path, dict(format="spite-tuning-1", fingerprint="key", contexts=[8192], recommended=8192))
            self.assertEqual(opt.read_profile(path, "key")["recommended"], 8192)
            with self.assertRaises(ValueError):
                opt.read_profile(path, "different")


if __name__ == "__main__":
    unittest.main()
