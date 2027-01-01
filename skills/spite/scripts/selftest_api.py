"""Exercise the API worker and the runner without credentials or external network access."""
import argparse
import contextlib
import urllib.error
import io
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import sys
import subprocess
import shutil
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spite
import benchmark
import spite_api as api


def call(name, path, **kwargs):
    return {"type": "function", "function": {"name": name, "arguments": json.dumps(dict(path=path, **kwargs))}}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append((self.path, self.headers.get("Authorization"), data))
        if hasattr(self.server, "steps") and (len(data["messages"]) == 2
                                              or getattr(self.server, "per_request", False)):
            self.server.calls, self.server.reply = self.server.steps.pop(0)
        calls = self.server.calls
        self.server.calls = []
        for i, tool in enumerate(calls):
            tool["id"] = str(i)
        choice = {"message": {"content": None, "tool_calls": calls}, "finish_reason": "tool_calls"} if calls else {
            "message": {"content": getattr(self.server, "reply", "done")}, "finish_reason": "stop"}
        if getattr(self.server, "finishes", None):
            choice["finish_reason"] = self.server.finishes.pop(0)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({"choices": [choice]}).encode())


class ProviderTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        server = self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(server.shutdown)
        server.requests = []
        server.calls = []
        env = patch.dict(os.environ, SPITE_BASE_URL=f"http://127.0.0.1:{server.server_port}/v1",
                         SPITE_API_KEY="test-token", OPENAI_API_KEY="different-token")
        env.start()
        self.addCleanup(env.stop)
        self.ctx = ctx = spite.Ctx(argparse.Namespace(root=folder.name, target="widget", provider=None,
                                                       model=None, budget=None, timeout=15))
        ctx._cfg = dict(dirty_provider="compatible", clean_provider="compatible", dirty_model="a",
                        clean_model="b", clean_dir="spite-cedar")
        ctx.dirty.mkdir()
        (ctx.clean / "spec").mkdir(parents=True)
        self.spec = ctx.clean / "spec/frozen-spec.md"
        self.spec.write_bytes(b"frozen")
        digest = spite.sha256_file(self.spec)
        ctx.frozen_hash = lambda: digest

    def test_bound_worker(self):
        ctx = self.ctx
        ctx.cfg.update(interop_literals=["widget-export"])
        self.spec.write_bytes(b'Format: "widget-export"')
        digest = spite.sha256_file(self.spec)
        mapping = spite.sc.wire_map(ctx.literals)
        frozen = dict(bound_literals=ctx.literals, sha256=digest,
                      model_spec_sha256=spite.sc.wire_digest(self.spec.read_bytes(), mapping))
        ctx.frozen_hash = lambda: digest
        (ctx.dirty / "records").mkdir()
        spite.save_json(ctx.dirty / "records/05-freeze.json", {"step": "freeze", "checks": frozen})
        (ctx.clean / "INTERFACE.md").write_text("Use widget-export")
        self.server.calls = [call("Read", "spec/frozen-spec.md"), call("Read", "INTERFACE.md"),
                             call("Write", "src/a", content="wiretoken0001")]
        result = spite.run_session(ctx, "builder", "Build widget-export")
        self.assertTrue(result["ok"])
        self.assertNotIn("widget-export", json.dumps(self.server.requests))
        self.assertIn("wiretoken0001", json.dumps(self.server.requests))
        self.assertEqual((ctx.clean / "src/a").read_bytes(), b"widget-export")
        self.assertEqual(spite.sha256_file(self.spec), digest)
        self.server.calls = [call("Read", "spec/frozen-spec.md"),
                             call("Write", "src/b", content="wiretoken0002")]
        self.assertFalse(spite.run_session(ctx, "builder", "Build")["ok"])
        self.assertFalse((ctx.clean / "src/b").exists())
        self.server.calls = [call("Read", "spec/frozen-spec.md"),
                             call("Write", "src/b", content="WIRETOKEN0001"),
                             call("Write", "src/b", content='FORMAT = "wiretoken0001"')]
        self.assertTrue(spite.run_session(ctx, "builder", "Build")["ok"])
        self.assertIn("Invalid protocol token", json.dumps(self.server.requests))
        self.assertNotIn("widget-export", json.dumps(self.server.requests))
        self.assertEqual((ctx.clean / "src/b").read_text(), 'FORMAT = "widget-export"')
        self.spec.write_bytes(b"tamper")
        with self.assertRaises(SystemExit):
            spite.run_session(ctx, "tester", "Test")

    def test_fixture_review_before_execution(self):
        (self.ctx.clean / "INTERFACE.md").write_text("Call the command.")
        self.server.calls = [call("Read", "spec/frozen-spec.md"), call("Read", "INTERFACE.md"),
                             call("Write", "tests/test_conformance.py", content="# C1")]
        result = spite.run_session(self.ctx, "tester", "Write tests")
        self.assertTrue(result["ok"])
        self.assertIn("Before execution, check the saved fixtures", json.dumps(self.server.requests))

    def test_fixed_file_headers(self):
        target = "tests/test_conformance.py"
        code = "import unittest\nclass Suite(unittest.TestCase):\n    def test_C1(self): pass\n"
        for label in (target, "test_conformance.py"):
            for payload in (label + "\n" + code, "```python\n" + label + "\n" + code + "```",
                            label + "\n```python\n" + code + "```"):
                self.assertEqual(api.python_artifact(payload, target), code)

    def test_python_patch(self):
        src = "x = 1\ny = 2\nz = 3\n"
        def block(old, new):
            return f"<<< SEARCH\n{old}\n=== REPLACE\n{new}\n>>> END"
        first, last = block("x = 1", "x = 7"), block("z = 3", "z = 8")
        self.assertEqual(api.python_patch(src, last + "\n" + first), "x = 7\ny = 2\nz = 8\n")
        for bad in (block("x = 0", "y"), block(" = ", "new"), first[:-4], first + "\n" + first,
                    first + "\n" + block("x = 1\ny", "k"), "notes\n" + last):
            with self.assertRaises(ValueError):
                api.python_patch(src, bad)

    def test_repair_shape(self):
        before = "class Tests:\n    def test_C1(self):\n        self.assertEqual(value, 3)\n"
        shape = api.suite_shape(before)
        self.assertFalse(shape - api.suite_shape(before.replace("3", "2")))
        for change in (before.replace("test_C1", "test_C3"), before.replace("self.assertEqual", "print")):
            self.assertTrue(shape - api.suite_shape(change))
        with self.assertRaises(ValueError):
            api.suite_shape(before.replace("def test", "@unittest.skip('x')\n    def test"))

    def test_fixed_output_truncation(self):
        self.ctx.args.direct_python = True
        self.server.per_request = True
        self.server.steps = [([], "print('partial')"), ([], "print(2)"), ([], "Run python main.py")]
        self.server.finishes = ["length"]
        self.assertTrue(spite.run_session(self.ctx, "builder", "Build")["ok"])
        self.assertNotIn("partial", json.dumps(self.server.requests[1]))
        self.assertEqual((self.ctx.clean / "main.py").read_text(), "print(2)\n")
        for reasons in (["content_filter"], ["length", "length"]):
            before = len(self.server.requests)
            self.server.finishes = reasons.copy()
            self.server.steps = [([], "class Suite: pass")] * 3
            self.assertFalse(spite.run_session(self.ctx, "tester", "Test")["ok"])
            self.assertEqual(len(self.server.requests) - before, len(reasons))
            self.assertFalse((self.ctx.clean / "tests/test_conformance.py").exists())

    def test_builder_invalid_patch_fallback(self):
        self.ctx.args.direct_python = self.ctx.args.fix = True
        self.server.per_request = True
        root = self.ctx.clean
        (root / "main.py").write_text("print(1)")
        (root / "INTERFACE.md").write_text("python main.py")
        (root / "reports").mkdir(exist_ok=True)
        (root / "reports/test-report.txt").write_text("Incorrect output")
        self.server.steps = [([], "invalid patch"), ([], "print(2)")]
        self.assertTrue(spite.run_session(self.ctx, "builder", "Fix")["ok"])
        self.assertEqual((root / "main.py").read_text(), "print(2)\n")
        self.assertEqual((root / "INTERFACE.md").read_text(), "python main.py")

    def test_fixed_python_paths(self):
        self.ctx.args.direct_python = True
        self.server.per_request = True
        self.server.steps = [([], "print('private implementation')"), ([], "Run python main.py")]
        result = spite.run_session(self.ctx, "builder", "Build")
        self.assertTrue(result["ok"])
        self.assertEqual((self.ctx.clean / "main.py").read_text(), "print('private implementation')\n")
        self.assertFalse(any("tools" in r[2] for r in self.server.requests))
        self.server.steps = [([], "bad syntax!"), ([], "class Suite:\n    def test_C1(self): pass")]
        self.assertTrue(spite.run_session(self.ctx, "tester", "Test")["ok"])
        self.assertNotIn("private implementation", json.dumps(self.server.requests[-1]))
        self.assertTrue((self.ctx.clean / "tests/test_conformance.py").is_file())
        for data in ("print(", "# comment", "bad syntax!", "WIRETOKEN0001 = 1"):
            with self.assertRaises(ValueError):
                api.python_artifact(data, "main.py", ["wiretoken0001"])

    def test_worker(self):
        self.server.calls = [call("Read", "spec/frozen-spec.md"), call("Write", "src/a", content="one"),
                             call("Edit", "src/a", old="one", new="two"), call("Write", "tests/b", content="x"),
                             call("Read", "../outside/x"), call("Write", ".git/config", content="x"),
                             call("WebFetch", "x"), call("Write", "spec/frozen-spec.md", content="changed")]
        result = spite.run_session(self.ctx, "builder", "build")
        self.assertTrue(result["ok"])
        self.assertFalse(result["public"]["web_access"])
        self.assertEqual((self.ctx.clean / "src/a").read_bytes(), b"two")
        self.assertFalse((self.ctx.clean / "tests/b").exists())
        self.assertEqual(self.spec.read_bytes(), b"frozen")
        first, second = self.server.requests
        self.assertEqual(first[:2], ("/v1/chat/completions", "Bearer test-token"))
        self.assertEqual(first[2]["model"], "b")
        self.assertNotIn("widget", json.dumps(second[2]))
        replies = [m["content"] for m in second[2]["messages"] if m["role"] == "tool"]
        self.assertEqual(replies[:3], ["frozen", "OK", "OK"])
        self.assertTrue(all(x.startswith(("Denied", "Invalid")) for x in replies[3:]))
        self.assertIn('"deny"', (result["run_dir"] / "audit.jsonl").read_text())

    def test_scope_and_lock(self):
        (self.ctx.clean / "secret").write_bytes(b"hidden")
        self.server.calls = [call("Read", "secret"), call("Glob", "."), call("Read", "spec/frozen-spec.md")]
        spite.run_session(self.ctx, "tester", "test")
        self.assertNotIn("hidden", json.dumps(self.server.requests[-1]))
        self.spec.write_bytes(b"tampered")
        self.server.calls = [call("Write", "src/x", content="x")]
        spite.run_session(self.ctx, "builder", "build")
        self.assertFalse((self.ctx.clean / "src/x").exists())
        self.assertIn("hash mismatch", json.dumps(self.server.requests[-1]))

    def test_unread_input(self):
        self.server.calls = [call("Read", "missing")]
        result = spite.run_session(self.ctx, "builder", "build")
        self.assertFalse(result["ok"])
        self.assertEqual(result["final"], "")

    def test_openai_request(self):
        response = {"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]}
        payload = {"model": "sample", "messages": [{"role": "user", "content": "test"}],
                   "tools": [api.schema("Read")]}
        with patch("urllib.request.build_opener") as build:
            opener = build.return_value
            opener.open.return_value = io.BytesIO(json.dumps(response).encode())
            self.assertEqual(api.chat(*api.endpoint("openai", "sample"), payload), response["choices"][0])
            request = opener.open.call_args.args[0]
            self.assertEqual(request.full_url, "https://api.openai.com/v1/chat/completions")
            self.assertEqual(request.get_method(), "POST")
            self.assertEqual(request.get_header("Authorization"), "Bearer different-token")
            self.assertEqual(json.loads(request.data), payload)
        with patch.dict(os.environ, OPENAI_API_KEY="", SPITE_BASE_URL="http://example.test/v1"):
            for provider in ("openai", "compatible"):
                with self.assertRaises(ValueError):
                    api.endpoint(provider, "sample")

    def test_survey_length_retry(self):
        self.server.per_request = True
        self.server.steps = [([], "discarded-fragment-393"),
                             ([call("Read", "survey/raw/item"),
                               call("Write", "survey/observations.md", content="notes " * 50),
                               call("Write", "survey/sources.csv", content="id,url,title,accessed,kind,access\nS1,file:survey/raw/item,Manual,2026-01-01,page,public\n")], ""),
                             ([], "done")]
        self.server.finishes = ["length"]
        (self.ctx.dirty / "survey/raw").mkdir(parents=True)
        (self.ctx.dirty / "survey/raw/item").write_text("public")
        self.assertTrue(spite.run_session(self.ctx, "survey", "saved", no_web=True)["ok"])
        self.assertNotIn("discarded-fragment-393", json.dumps(self.server.requests[1]))

    def test_routing(self):
        with self.assertRaises(SystemExit):
            spite.run_session(self.ctx, "survey", "live")
        self.ctx.args.budget = 1
        with self.assertRaises(SystemExit):
            spite.run_session(self.ctx, "survey", "saved", no_web=True)
        self.assertFalse(self.server.requests)
        self.ctx.args.budget = None
        self.server.calls = [call("Read", "survey/raw/item"),
                             call("Write", "survey/observations.md", content="notes " * 50),
                             call("Write", "survey/sources.csv", content="id,url,title,accessed,kind,access\nS1,file:survey/raw/item,Manual,2026-01-01,page,public\n")]
        (self.ctx.dirty / "survey/raw").mkdir(parents=True)
        (self.ctx.dirty / "survey/raw/item").write_text("public")
        self.assertTrue(spite.run_session(self.ctx, "survey", "saved", no_web=True)["ok"])
        (self.ctx.clean / "spec.md").write_bytes(b"sample")
        self.server.calls = [{"type": "function", "function": {"name": "Read", "arguments": json.dumps(
            {"type": "function", "function": "Read", "parameters": {"path": "spec.md"}})}}]
        result = spite.run_session(self.ctx, "identify", "guess", repo=self.ctx.clean)
        self.assertTrue(result["ok"])
        self.assertNotIn("tools", self.server.requests[-1][2])
        self.assertEqual(self.server.requests[-1][2]["messages"][-1]["content"], "sample")
        self.assertEqual([r[2]["model"] for r in self.server.requests], ["a", "a", "b", "b"])
        self.assertEqual(len(self.server.requests[-2][2]["messages"]), 2)
        with patch.dict(os.environ, SPITE_OLLAMA_PORT="11434"):
            self.assertEqual(api.endpoint("ollama", "m"), ("http://127.0.0.1:11434/v1/chat/completions", None))
        self.assertEqual(api.endpoint("openai", "m"), ("https://api.openai.com/v1/chat/completions", "different-token"))


    def test_completion_and_unique_logs(self):
        (self.ctx.clean / "README.md").write_text("not the spec")
        with patch.object(spite, "stamp", return_value="same-second"):
            self.server.calls = [call("Read", "README.md"), call("Write", "a", content="data")]
            first = spite.run_session(self.ctx, "builder", "one")
            self.server.calls = [call("Read", "spec/frozen-spec.md"), call("Write", "tests/b", content="no")]
            second = spite.run_session(self.ctx, "builder", "two")
        self.assertFalse(first["ok"] or second["ok"])
        self.assertNotEqual(first["run_dir"], second["run_dir"])
        self.assertEqual((first["run_dir"] / "task.md").read_text(), "one")
        self.assertIn("Missing required Read", (first["run_dir"] / "stderr.txt").read_text())
        self.assertIn("No successful Write", (second["run_dir"] / "stderr.txt").read_text())

    def test_listing_is_not_a_read(self):
        self.server.calls = [call("Glob", "spec"), call("Write", "notes", content="x")]
        result = spite.run_session(self.ctx, "builder", "build")
        self.assertFalse(result["ok"])
        log = (result["run_dir"] / "audit.jsonl").read_text()
        self.assertEqual([json.loads(line)["tool"] for line in log.splitlines()], ["Glob", "Write"])

    def test_release_evidence(self):
        root = self.ctx.clean
        (root / "provenance").mkdir()
        (root / "provenance/sources.csv").write_text("private-source")
        (root / "PROVENANCE.md").write_text("private-summary")
        for role in ("builder", "emit", "tester"):
            self.server.calls = [call("Read", "provenance/sources.csv"), call("Read", "PROVENANCE.md"),
                                 call("Glob", ".")]
            result = spite.run_session(self.ctx, role, "check")
            self.assertFalse(result["ok"])
            replies = [m for m in self.server.requests[-1][2]["messages"] if m["role"] == "tool"]
            self.assertTrue(all(r["content"].startswith("Denied") for r in replies[:2]))
            self.assertNotIn("provenance", replies[-1]["content"].lower())
        snapshot = self.ctx.root / "snapshot"
        spite.container_snapshot(root, snapshot)
        self.assertTrue((snapshot / "spec/frozen-spec.md").exists())
        self.assertFalse((snapshot / "provenance").exists() or (snapshot / "PROVENANCE.md").exists())

    def test_local_only(self):
        self.ctx.cfg["local_only"] = True
        for provider in ("compatible", "openai", "claude"):
            self.ctx.args.provider = provider
            with self.assertRaises(SystemExit):
                spite.run_session(self.ctx, "builder", "blocked")
        self.assertFalse(self.server.requests)
        with self.assertRaises(api.SessionError):
            api.check_local("ollama", "example:cloud")
        with patch("urllib.request.build_opener") as build:
            build.return_value.open.return_value = io.BytesIO(b'{"remote_host":"remote","details":{"family":"x"}}')
            with self.assertRaises(api.SessionError):
                api.check_local("ollama", "alias")

    def test_effective_config(self):
        root = str(self.ctx.root / "routing")
        log = io.StringIO()
        with contextlib.redirect_stdout(log), patch.dict(os.environ, SPITE_PROVIDER="", SPITE_MODEL=""):
            spite.main(["--root", root, "--provider", "ollama", "--model", "local", "demo", "demo"])
            with patch.dict(os.environ, SPITE_PROVIDER="compatible", SPITE_MODEL="other"):
                spite.main(["--root", root, "config", "demo", "--local-only", "--effective"])
                spite.main(["--root", root, "--provider", "ollama", "--model", "local", "config", "demo"])
        self.assertIn("compatible (SPITE_PROVIDER)", log.getvalue())
        self.assertIn("BLOCKED by local-only", log.getvalue())
        self.assertIn("ollama (CLI)", log.getvalue())
        self.assertNotIn("test-token", log.getvalue())

    def test_role_config(self):
        root = str(self.ctx.root / "roles")
        def run(*args):
            log = io.StringIO()
            with contextlib.redirect_stdout(log):
                spite.main(["--root", root, *args])
            return log.getvalue()

        with patch.dict(os.environ, SPITE_PROVIDER="", SPITE_MODEL=""):
            run("--provider", "ollama", "--model", "local", "demo", "demo", "--local-only")
            config = ("config", "demo", "--role", "auditor")
            run(*config, "--model", "audit")
            run(*config, "--provider", "ollama")
            saved = run("config", "demo", "--effective")
            self.assertIn("effective auditor: ollama (auditor), model audit (auditor)", saved)
            self.assertIn("effective reviewer: ollama (dirty side), model local", saved)
            with patch.dict(os.environ, SPITE_MODEL="env"):
                self.assertIn("model env (SPITE_MODEL)", run(*config))
                self.assertIn("model chosen (CLI)", run("--model", "chosen", *config))
            changed = run(*config, "--provider", "openai")
            self.assertIn("effective auditor: openai (auditor), model default (provider default), BLOCKED", changed)
            self.assertIn("effective auditor: ollama (dirty side), model local", run(*config, "--reset-role"))
            with self.assertRaises(SystemExit):
                run(*config, "--reset-role", "--model", "bad")
            with self.assertRaises(SystemExit):
                run("config", "demo", "--model", "bad")
            self.assertFalse(self.server.requests)

    def test_role_isolation(self):
        self.ctx._cfg.update(local_only=True, roles={"builder": {"provider": "openai", "model": "build"}})
        self.assertEqual(spite.session_route(self.ctx, "identify")[:2], ("openai", "build"))
        self.assertEqual(spite.session_route(self.ctx, "tester")[:2], ("compatible", "b"))
        self.ctx.cfg["roles"]["identify"] = {"provider": "ollama", "model": "blind"}
        self.assertEqual(spite.session_route(self.ctx, "identify")[:2], ("ollama", "blind"))
        with self.assertRaises(SystemExit):
            spite.run_session(self.ctx, "builder", "blocked")
        self.assertFalse(self.server.requests)

    def test_malformed_turn_recovery(self):
        policy = {"role": "identify", "tools": ["Read"], "max_requests": 4}
        good = dict(call("Read", "spec.md"), id="read")
        bad = dict(call("Read", "spec.md"), id="broken")
        bad["function"]["arguments"] = "{"
        batch = {"finish_reason": "tool_calls", "message": {"tool_calls": [good, bad]}}
        valid = {"finish_reason": "tool_calls", "message": {"tool_calls": [good]}}
        done = {"finish_reason": "stop", "message": {"content": "unknown"}}

        def read(policy, name, args, reads, writes):
            reads.add(args["path"])
            return "text"

        with patch.object(api, "execute", side_effect=read) as execute, patch.object(api, "chat") as chat:
            chat.side_effect = [batch, valid, {"message": {}, "finish_reason": "stop"}, done]
            self.assertEqual(api.run("compatible", "m", policy, "role", "task"), "unknown")
            execute.assert_called_once()
            self.assertEqual(chat.call_count, 4)
            self.assertNotIn("broken", json.dumps(chat.call_args.args[2]))
        for limit in (1, 8):
            policy["max_requests"] = limit
            with patch.object(api, "chat", return_value={}) as chat:
                with self.assertRaisesRegex(api.SessionError, "Malformed"):
                    api.run("compatible", "m", policy, "role", "task")
                self.assertEqual(chat.call_count, min(limit, 3))
        with patch.object(api, "chat", return_value={"message": {"refusal": "no"}, "finish_reason": "stop"}) as chat:
            with self.assertRaisesRegex(api.SessionError, "refused"):
                api.run("compatible", "m", policy, "role", "task")
            chat.assert_called_once()

    def test_interface_scope(self):
        clean = self.ctx.clean
        guide = clean / "INTERFACE.md"
        guide.write_text("Old guide")
        path = self.ctx.state / "scans/latest.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        spite.save_json(path, {"blocking": [dict(file="INTERFACE.md", kind="copied-text", detail="old guide")]})
        def attempt(ctx, role, task, repo, interface_only=False):
            self.assertTrue(interface_only)
            (repo / "INTERFACE.md").write_text(task)
            if task == "extra":
                (repo / "extra.py").write_text("extra")
            return dict(ok=True, why=None)
        with patch.object(spite, "run_session", side_effect=attempt):
            for bad in ("extra", "Old guide", "Old, guide.", ""):
                self.assertTrue(spite.staged_build(self.ctx, bad, interface_only=True)[1])
                self.assertEqual(guide.read_text(), "Old guide")
                self.assertFalse((clean / "extra.py").exists())
            self.assertFalse(spite.staged_build(self.ctx, "New guide", interface_only=True)[1])
            self.assertEqual(guide.read_text(), "New guide")

    def test_survey_requires_both_outputs(self):
        policy = dict(role="survey", tools=["Read", "Write"], max_requests=4)
        def turn(name, path):
            tool = call(name, path, **({"content": "data"} if name == "Write" else {}))
            return {"finish_reason": "tool_calls", "message": {"tool_calls": [dict(tool, id=path)]}}
        def save(policy, name, args, reads, writes):
            (reads if name == "Read" else writes).add(args["path"])
            return "OK"
        done = {"finish_reason": "stop", "message": {"content": "done"}}
        start = turn("Read", "survey/raw/input")
        start["message"]["tool_calls"].extend(turn("Write", "survey/sources.csv")["message"]["tool_calls"])
        with patch.object(api, "execute", side_effect=save), patch.object(api, "chat") as chat:
            chat.side_effect = [start, done, turn("Write", "survey/observations.md"), done]
            self.assertEqual(api.run("compatible", "m", policy, "role", "task"), "done")
            self.assertEqual(chat.call_count, 4)

    def test_focused_update_scope(self):
        spec = self.ctx.dirty / "spec"
        spec.mkdir()
        (self.ctx.dirty / "survey").mkdir()
        (self.ctx.dirty / "survey/observations.md").write_text("revised behavior")
        (spec / "baseline-spec.md").write_text("C1. prior")
        (spec / "other.md").write_text("forbidden material")
        self.ctx.args.focused_update = True
        self.ctx.cfg["update_cycle"] = {"number": 2, "snapshot_sha256": "digest"}
        spite.save_json(self.ctx.dirty / "spite.json", self.ctx.cfg)
        self.server.per_request = True
        self.server.steps = [
            ([call("Read", p) for p in ("spec/baseline-spec.md", "survey/observations.md", "spec/other.md")], ""),
            ([call("Write", "spec/draft-spec.md", content="C1. revised"),
              call("Write", "spec/draft-delta.md", content="Added C1. revised")], ""),
            ([], "done"),
            ([call("Write", "spec/draft-delta.md", content="Changed C1. revised")], ""),
            ([], "done")]
        script = self.server.steps.copy()
        result = spite.run_session(self.ctx, "partition", "draft")
        self.assertTrue(result["ok"])
        self.assertFalse(self.server.steps)
        self.assertNotIn("forbidden material", json.dumps(self.server.requests))
        self.assertNotIn("spec/other.md", result["public"]["could_read"])
        self.assertIn("delta changed must list exactly C1", json.dumps(self.server.requests))

        # A correction on native Ollama must retain the measured (message count, tokens) prefix.
        self.server.steps = script
        policy = json.loads((result["run_dir"] / "policy.json").read_bytes())
        profile = self.ctx.root / "tuning.json"
        spite.save_json(profile, dict(format="spite-tuning-1", model="fixture", fingerprint="local",
                                      contexts=[8192, 16384], recommended=8192))
        policy["tuning"] = str(profile)
        chat = api.chat

        def measured(url, key, payload, **kwargs):
            choice = chat(*api.endpoint("compatible", "fixture"), payload)
            choice["_usage"] = {"prompt_tokens": 400}
            return choice

        with patch.object(api, "check_local"), patch.object(api, "chat", measured), \
                patch.object(spite.spite_optimize, "fingerprint", return_value="local"), \
                patch.object(spite.spite_optimize, "resident_context", return_value=0):
            api.run("ollama-native", "fixture", policy, "role", "task")
        self.assertFalse(self.server.steps)

    def test_single_suite_reads_before_write(self):
        tests = self.ctx.clean / "tests"
        tests.mkdir()
        path = tests / "test_conformance.py"
        path.write_text("original")
        policy = dict(role="tester", update=True, tools=["Read", "Write"], single_suite=True,
                      update_inputs=["tests/test_conformance.py"], root=str(self.ctx.clean),
                      log=str(self.ctx.root / "audit.jsonl"), read_files=["tests/test_conformance.py"],
                      write_files=["tests/test_conformance.py"], read_dirs=[], write_dirs=[])
        self.server.per_request = True
        self.server.steps = [
            ([call("Write", "tests/test_conformance.py", content="premature")], ""),
            ([call("Read", "tests/test_conformance.py")], ""),
            ([call("Write", "tests/test_conformance.py", content="replacement")], "")]
        api.run("compatible", "fixture", policy, "role", "task")
        self.assertIn("original", json.dumps(self.server.requests[-1]))
        self.assertEqual(path.read_text(), "replacement")
        self.assertEqual(len(self.server.requests), 3)

    def test_update_requires_fresh_delta(self):
        spec = self.ctx.dirty / "spec"
        spec.mkdir()
        for name in ("draft-spec.md", "draft-delta.md", "reviewed-delta.md"):
            (spec / name).write_text("stale")
        self.ctx.cfg["update_cycle"] = {"number": 2}
        reads = [call("Read", "spec/draft-spec.md"), call("Read", "spec/draft-delta.md")]
        write = call("Write", "spec/reviewed-spec.md", content="new version")
        self.server.per_request = True
        self.server.steps = [(reads, ""), ([write], ""), ([], "done"), ([], "done")]
        result = spite.run_session(self.ctx, "reviewer", "review")
        self.assertFalse(result["ok"])
        self.assertIn("Missing required update output", (result["run_dir"] / "stderr.txt").read_text())

    def test_missing_source_log_recovery(self):
        root = self.ctx.dirty
        raw = root / "survey/raw"
        raw.mkdir(parents=True)
        (raw / "input").write_text("source")
        source = raw.parent / "sources.csv"
        header = "id,url,title,accessed,kind,access\n"
        source.write_text(header)
        policy = dict(role="survey", tools=["Read", "Write"], max_requests=4,
                      root=str(root), local_only=True, log=str(root / "ops.jsonl"),
                      read_dirs=["survey"], read_files=[], write_dirs=["survey"], write_files=[])
        invalid = header + "S1,file:survey/raw/input,Title, subtitle,2026-01-01,page,public"
        args = {"path": "survey/sources.csv", "content": invalid}
        self.assertIn("six CSV fields", api.execute(policy, "Write", args, set(), set()))
        self.assertEqual(source.read_text(), header)
        tools = [dict(call("Read", "survey/raw/input"), id="read"),
                 dict(call("Write", "survey/observations.md", content="notes " * 50), id="log")]
        start = dict(finish_reason="tool_calls", message=dict(tool_calls=tools))
        done = dict(finish_reason="stop", message=dict(content="done"))
        csv_text = header + 'S1,file:survey/raw/input,"Title, subtitle",2026-01-01,page,public'
        finish = dict(finish_reason="stop", message=dict(content=csv_text))
        with patch.object(api, "check_local"), patch.object(api, "chat") as chat:
            chat.side_effect = [start, done, done, finish]
            api.run("ollama-native", "local", policy, "role", "task")
            self.assertNotIn("tools", chat.call_args.args[2])
            self.assertEqual(source.read_text(), csv_text + "\n")
            chat.side_effect = [start, done, done]
            with self.assertRaisesRegex(api.SessionError, "Missing required survey output"):
                api.run("ollama-native", "local", policy, "role", "task")
            self.assertEqual(source.read_text(), csv_text + "\n")

    def test_build_discard(self):
        original = self.ctx.clean / "main.py"
        original.write_bytes(b"old")
        def attempt(ctx, role, task, repo):
            (repo / "main.py").write_bytes(b"new")
            (repo / "scratch").mkdir()
            (repo / "scratch" / "temp.py").write_bytes(b"partial")
            if task == "interrupted":
                raise SystemExit(1)
            if task == "invalid":
                (repo / "spec/frozen-spec.md").write_bytes(b"changed")
                (repo / "INTERFACE.md").write_bytes(b"guide")
            return {"ok": task != "failed", "why": "failed" if task == "failed" else None}

        with patch.object(spite, "run_session", side_effect=attempt) as session:
            for task in ("failed", "missing guide", "invalid", "interrupted"):
                if task == "interrupted":
                    with self.assertRaises(SystemExit):
                        spite.staged_build(self.ctx, task)
                else:
                    _, problems, outputs = spite.staged_build(self.ctx, task)
                    self.assertTrue(problems)
                    self.assertEqual(outputs, [])
                self.assertFalse(session.call_args.kwargs["repo"].exists())
                self.assertFalse((self.ctx.clean / "scratch").exists())
                self.assertEqual(original.read_bytes(), b"old")
                self.assertEqual(self.spec.read_bytes(), b"frozen")

    def test_staged_empty_test_stub(self):
        clean = self.ctx.clean
        (clean / "test_existing.py").write_text("previous")
        def attempt(ctx, role, task, repo):
            for name in ("test_wordcount.py", "test_existing.py", "__init__.py"):
                (repo / name).write_bytes(b"")
            (repo / "INTERFACE.md").write_text("guide")
            (repo / "test_helper.py").write_text("implementation")
            return {"ok": True, "why": None}

        with patch.object(spite, "run_session", side_effect=attempt):
            _, problems, outputs = spite.staged_build(self.ctx, "build")
        self.assertFalse(problems)
        self.assertFalse((clean / "test_wordcount.py").exists())
        self.assertEqual((clean / "test_existing.py").read_bytes(), b"")
        self.assertIn("__init__.py", outputs)
        self.assertIn("test_helper.py", outputs)

    def test_ollama_port(self):
        with patch.dict(os.environ, SPITE_OLLAMA_PORT="11542"):
            self.assertEqual(api.endpoint("ollama", "m")[0], "http://127.0.0.1:11542/v1/chat/completions")
            with patch("urllib.request.build_opener") as build:
                build.return_value.open.return_value = io.BytesIO(b'{"details":{"family":"x"}}')
                api.check_local("ollama", "local")
                self.assertEqual(build.return_value.open.call_args.args[0].full_url, "http://127.0.0.1:11542/api/show")
        with patch.dict(os.environ, SPITE_OLLAMA_PORT="123@remote"):
            with self.assertRaises(ValueError):
                api.endpoint("ollama", "m")

    def test_benchmark_interface_repair(self):
        for case in ("success", "repeated", "mixed", "execution"):
            out = self.ctx.root / case
            argv = ["benchmark", "--out", str(out), "--model", "local", "--interface-retries", "1",
                    "--build-max-tokens", "6144"]
            calls = []
            def simulate(command, env):
                calls.append(command)
                if "build" in command or "test" in command:
                    self.assertEqual(command[command.index("--max-tokens")+1], "6144")
                else:
                    self.assertNotIn("--max-tokens", command)
                fail = False
                if "test" in command:
                    fail = case != "success" or sum("test" in c for c in calls) == 1
                    scan = Path(command[command.index("--root")+1]) / ".spite/quillmetric/scans/latest.json"
                    scan.parent.mkdir(parents=True, exist_ok=True)
                    files = ["INTERFACE.md"] + (["main.py"] if case == "mixed" else [])
                    spite.save_json(scan, {"blocking": [{"file": name} for name in files]})
                    records = scan.parents[3] / "spite-spruce/records"
                    records.mkdir(parents=True, exist_ok=True)
                    spite.save_json(records / f"08-test-{len(calls)}.json",
                                    {"checks": {"exit_code": int(case == "execution"), "diagnosis": "provenance"}})
                return argparse.Namespace(returncode=int(fail))
            with patch.object(sys, "argv", argv), patch.object(benchmark.subprocess, "run", simulate):
                self.assertEqual(benchmark.main(), int(case != "success"))
            report = spite.load_json(next(out.glob("words-*/benchmark.json")))
            stages = [s["stage"] for s in report["stages"]]
            self.assertEqual(stages.count("interface-repair"), int(case not in ("mixed", "execution")))
            self.assertEqual(stages.count("test"), 1 if case in ("mixed", "execution") else 2)
            self.assertEqual("verify" in stages, case == "success")
            self.assertEqual(sum("--fix-interface" in c for c in calls), int(case not in ("mixed", "execution")))

    def test_benchmark_sampling(self):
        out = self.ctx.root / "sampling"
        args = ["--model", "local", "--provider", "ollama-native"]
        argv = ["benchmark", "--out", str(out), *args, "--temperature", "0"]
        with patch.object(sys, "argv", argv), patch.object(benchmark.subprocess, "run") as worker:
            worker.return_value.returncode = 1
            self.assertEqual(benchmark.main(), 1)
            command = worker.call_args.args[0]
            self.assertEqual(command[command.index("--temperature")+1], "0.0")
        root = next(out.glob("words-*"))
        for setting in ([], ["--temperature", "0.2"], ["--temperature", "nan"],
                        ["--temperature", "0", "--max-tokens", "4096"],
                        ["--temperature", "0", "--build-max-tokens", "6144"]):
            with patch.object(sys, "argv", ["benchmark", "--resume", str(root), *args, *setting]), \
                    patch.object(benchmark.subprocess, "run") as worker, self.assertRaises(SystemExit):
                benchmark.main()
            worker.assert_not_called()

    def test_benchmark(self):
        out = self.ctx.root / "runs"
        for case in ("words", "habits"):
            runs = []
            def simulate(command, env):
                self.assertEqual(env["SPITE_MODEL"], "")
                self.assertEqual(env["SPITE_PROVIDER"], "")
                runs.append(command)
                return argparse.Namespace(returncode=int(case == "habits" and "review" in command))

            argv = ["benchmark", "--out", str(out), "--case", case, "--model", "local",
                    "--role", "auditor", "other"]
            with patch.object(sys, "argv", argv), patch.object(benchmark.subprocess, "run", simulate):
                self.assertEqual(benchmark.main(), int(case == "habits"))
            report = spite.load_json(next(out.glob(case + "-*/benchmark.json")))
            self.assertEqual(report["passed"], case == "words")
            self.assertEqual(report["roles"], {"auditor": "other"})
            self.assertIn("--local-only", runs[0])
            self.assertEqual(report["stages"][-1]["stage"], "verify" if case == "words" else "review")
            self.assertFalse(any("--skip-audit" in cmd for cmd in runs))
            if case == "habits":
                workspace = next(out.glob("habits-*"))
                dirty = workspace / "spite-demo-dirty"
                dirty.mkdir()
                spite.save_json(dirty / "spite.json", dict(local_only=True, dirty_provider="ollama",
                                clean_provider="ollama", dirty_model="local", clean_model="local",
                                roles={"auditor": {"model": "other"}}))
                resume = ["benchmark", "--resume", str(workspace), *argv[3:]]
                with patch.object(sys, "argv", resume), patch.object(benchmark.subprocess, "run", simulate):
                    previous = len(runs)
                    self.assertEqual(benchmark.main(), 1)
                    self.assertEqual(len(runs), previous + 1)
                    self.assertIn("review", runs[-1])
                with patch.object(sys, "argv", [*resume, "--model", "different"]), self.assertRaises(SystemExit):
                    benchmark.main()

    def test_audit_correction(self):
        for name in ("survey/input", "spec/reviewed-spec.md"):
            path = self.ctx.dirty / name
            path.parent.mkdir(exist_ok=True)
            path.write_text("text")
        self.server.calls = [call("Read", "survey/input"), call("Read", "spec/reviewed-spec.md"),
                             call("Write", "spec/audit-findings.md", content="NONE\\n1 finding")]
        result = spite.run_session(self.ctx, "auditor", "audit")
        self.assertFalse(result["ok"])
        self.assertIn("Invalid verdict", self.server.requests[-1][2]["messages"][-1]["content"])

    def review_fixture(self):
        ctx = self.ctx
        ctx.args.note = "preserve all functions"
        ctx.args.corrections = 1
        ctx.args.skip_audit = ctx.args.lint_only = False
        ctx.cfg.update(marks=["Widget"], interop_literals=["v2-tag"])
        spec = "## Interchange formats\nv2-tag\nC1 (core). Count.\nC2 (core). Print.\n"
        for folder in ("spec", "survey", "records"):
            (ctx.dirty / folder).mkdir()
        (ctx.dirty / "spec/draft-spec.md").write_text(spec)
        (ctx.dirty / "survey/page").write_text("short manual")
        return spec

    def review_step(self, text):
        return ([call("Read", "spec/draft-spec.md"),
                 call("Write", "spec/reviewed-spec.md", content=text)], "done")

    def audit_step(self, text):
        return ([call("Read", "spec/reviewed-spec.md"), call("Read", "survey/page"),
                 call("Write", "spec/audit-findings.md", content=text)], "done")

    def test_correct_finding(self):
        spec = self.review_fixture()
        self.server.steps = [self.review_step(spec), self.audit_step("- FINDING: line 3 | wording | Count"),
                             self.review_step(spec.replace("Count", "Compute")), self.audit_step("NONE")]
        spite.cmd_review(self.ctx)
        self.assertFalse(self.server.steps)
        records = sorted(spite.records_of(self.ctx.dirty, "review"), key=lambda r: r["seq"])
        self.assertEqual([r["result"] for r in records], ["fail", "pass"])
        self.assertTrue(records[-1]["checks"]["automatic_correction"])
        self.assertIn("line 3 | wording | Count", self.server.requests[4][2]["messages"][1]["content"])
        self.assertIn("preserve all functions", self.server.requests[4][2]["messages"][1]["content"])

    def test_unchanged_review_stays_blocked(self):
        spec = self.review_fixture()
        self.server.steps = [self.review_step(spec), self.audit_step("- FINDING: line 3 | wording | Count"),
                             self.review_step(spec + "\n")]
        with self.assertRaises(SystemExit):
            spite.cmd_review(self.ctx)
        record = spite.latest_record(self.ctx.dirty, "review")
        self.assertIn("unchanged", str(record["checks"]["problems"]))
        self.assertEqual(record["result"], "fail")
        self.assertFalse(self.server.steps)

    def test_correction_limits(self):
        spec = self.review_fixture()
        bad = spec + "Widget"
        for first, replacement in [(bad, bad), (bad, spec.split("C2")[0]),
                                   (bad, spec.replace("C2 (core)", "C2")), (bad, spec.replace("v2-tag", "")),
                                   (spec + "TODO", None), (spec + "## Interop literals\n`unapproved`", None)]:
            self.server.steps = [self.review_step(first)]
            if replacement:
                self.server.steps.append(([], json.dumps({"P1": replacement})))
            with self.assertRaises(SystemExit):
                spite.cmd_review(self.ctx)
            self.assertFalse(self.server.steps)
            last = spite.latest_record(self.ctx.dirty, "review")
            self.assertEqual(last["result"], "fail")
            self.assertEqual(last["checks"]["automatic_correction"], bool(replacement))
        self.ctx.args.corrections = 0
        self.server.steps = [self.review_step(bad)]
        with self.assertRaises(SystemExit):
            spite.cmd_review(self.ctx)
        self.assertFalse(spite.latest_record(self.ctx.dirty, "review")["checks"]["automatic_correction"])

    def test_interop_list(self):
        spec = self.review_fixture() + "## 9. Interop literals\n"
        for item in ("APP", "\x60\x60\x60\nAPP\n\x60\x60\x60", "~~~\nAPP\n~~~", "- \x60v2-tag\x60 and APP"):
            self.assertTrue(spite.lint_crossing(self.ctx, spec + item)[0])
        for item in ("none", "- \x60v2-tag\x60"):
            self.assertFalse(spite.lint_crossing(self.ctx, spec + item)[0])

    def test_passage_constraints(self):
        line = "C3 (core). Use v2-tag twice with 2.5 and 2.5."
        constraints = {"P1": api.line_constraints(line, ["v2-tag"])}
        for bad in (line, " " + line, line.replace("C3", "C4"), line.replace("(core)", ""),
                    line.replace("v2-tag", ""), line + " v2-tag",
                    line.replace("2.5", "3"), line.replace(" and 2.5", "")):
            with self.assertRaises(api.PassageMismatch):
                api.passage_reply(json.dumps({"P1": bad}), ["P1"], constraints)

    def test_passage_constraint_repair(self):
        spec = self.review_fixture()
        original = "C3 (core). Widget handles 2 files."
        good = "C3 (core). Accept 2 files."
        self.server.per_request = True
        self.server.steps = [self.review_step(spec + original), ([], "done"),
                             ([], json.dumps({"P1": good.replace("2", "two")})),
                             ([], json.dumps({"P1": good})), self.audit_step("NONE"), ([], "done")]
        spite.cmd_review(self.ctx)
        feedback = self.server.requests[3][2]["messages"][-1]["content"]
        self.assertIn("P1 changed numbers", feedback)
        self.assertIn('P1 required numeric tokens (with repeats, no others): ["2"]', feedback)
        self.assertEqual((self.ctx.dirty / "spec/reviewed-spec.md").read_text(), spec + good)

    def test_partial_passage_repair(self):
        spec = self.review_fixture()
        self.server.per_request = True
        first = spec + "Widget left.\nWidget has 2 files."
        self.server.steps = [self.review_step(first), ([], "done"),
                             ([], json.dumps({"P1": "Left.", "P2": "Three files."})),
                             ([], json.dumps({"P2": "There are 2 files."})),
                             self.audit_step("NONE"), ([], "done")]
        spite.cmd_review(self.ctx)
        self.assertIn('["P2"]', self.server.requests[3][2]["messages"][-1]["content"])
        self.assertEqual((self.ctx.dirty / "spec/reviewed-spec.md").read_text(),
                         spec + "Left.\nThere are 2 files.")

    def test_retained_passage_repair(self):
        spec = self.review_fixture()
        source = "alpha beta gamma delta epsilon zeta eta theta"
        (self.ctx.dirty / "survey/page").write_text(source)
        first = spec + source
        self.server.per_request = True
        repeated = "New: " + source.upper().replace(" ", ", ")
        self.server.steps = [self.review_step(first), ([], "done"),
                             ([], json.dumps({"P1": repeated})), ([], json.dumps({"P1": "New description."})),
                             self.audit_step("NONE"), ([], "done")]
        spite.cmd_review(self.ctx)
        self.assertIn("still copies", self.server.requests[3][2]["messages"][-1]["content"])
        self.assertEqual((self.ctx.dirty / "spec/reviewed-spec.md").read_text(), spec + "New description.")

    def test_joint_passage_retry(self):
        spec = self.review_fixture()
        source = "alpha beta gamma delta epsilon zeta eta theta"
        (self.ctx.dirty / "survey/page").write_text(source)
        first = spec + "Widget counts.\nAlpha beta gamma delta\nepsilon zeta eta theta\nWidget ends."
        self.server.per_request = True
        self.server.steps = [self.review_step(first), ([], "done"),
                             ([], json.dumps({"P1": "Count Widget.", "P2": "Start alpha beta gamma delta",
                                              "P3": "epsilon zeta eta theta.", "P4": "End."})),
                             ([], json.dumps({"P1": "Count.", "P2": "First set.", "P3": "Last set."})),
                             self.audit_step("NONE"), ([], "done")]
        spite.cmd_review(self.ctx)
        feedback = self.server.requests[3][2]["messages"][-1]["content"]
        self.assertIn("P1 retains a forbidden mark", feedback)
        self.assertIn("P2 still copies", feedback)
        self.assertIn(source, feedback)
        self.assertNotIn("P1 must rephrase", feedback)
        self.assertIn("P3 still copies", feedback)
        self.assertNotIn("P4", feedback)
        self.assertEqual((self.ctx.dirty / "spec/reviewed-spec.md").read_text(),
                         spec + "Count.\nFirst set.\nLast set.\nEnd.")

    def test_line_correction(self):
        spec = self.review_fixture()
        source = "alpha beta gamma delta epsilon zeta eta theta"
        (self.ctx.dirty / "survey/page").write_text(source)
        first = spec + "Alpha beta gamma delta\nepsilon zeta eta theta\nUntouched content."
        self.server.steps = [self.review_step(first), ([], '{"P1":"One set.","P2":"Another set."}'),
                             self.audit_step("NONE")]
        spite.cmd_review(self.ctx)
        saved = self.ctx.dirty / "spec/reviewed-spec.md"
        self.assertEqual(saved.read_text(), spec + "One set.\nAnother set.\nUntouched content.")
        request = self.server.requests[2][2]
        self.assertNotIn("tools", request)
        self.assertNotIn("Untouched content.", json.dumps(request))
        self.assertEqual(spite.latest_record(self.ctx.dirty, "review")["checks"]["passage_count"], 2)

    def test_second_correction_requires_progress(self):
        spec = self.review_fixture()
        self.ctx.args.corrections = 2
        first = spec + "Widget left.\nWidget right."
        # A newly introduced overlap is found only by the full post-repair scan.
        (self.ctx.dirty / "survey/page").write_text("alpha beta gamma delta epsilon zeta eta theta")
        self.server.steps = [self.review_step(first),
                             ([], '{"P1":"Left.","P2":"alpha beta gamma delta epsilon zeta eta theta"}'),
                             ([], '{"P1":"Right."}'), self.audit_step("NONE")]
        spite.cmd_review(self.ctx)
        saved = self.ctx.dirty / "spec/reviewed-spec.md"
        self.assertEqual(saved.read_text(), spec + "Left.\nRight.")
        (self.ctx.dirty / "survey/page").write_text("alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi omicron pi")
        self.server.steps = [self.review_step(first),
                             ([], '{"P1":"alpha beta gamma delta epsilon zeta eta theta","P2":"Also iota kappa lambda mu nu xi omicron pi"}')]
        with self.assertRaises(SystemExit):
            spite.cmd_review(self.ctx)
        self.assertEqual(spite.latest_record(self.ctx.dirty, "review")["checks"]["lint_failures"], 2)

    def test_reject_bad_patch(self):
        spec = self.review_fixture()
        first = spec.replace("Count.", "Count Widget.") + "Widget v2-tag"
        for patch_text in ('{"P1":"C1 (core). Count.","P2":"lost"}',
                           '{"P1":"no ID","P2":"v2-tag"}', '{"P1":"missing"}',
                           '{"P1":"a","P1":"b","P2":"c"}', '{"P1":"a\\nb","P2":"c"}'):
            self.server.steps = [self.review_step(first), ([], patch_text)]
            with self.assertRaises(SystemExit):
                spite.cmd_review(self.ctx)
            self.assertEqual((self.ctx.dirty / "spec/reviewed-spec.md").read_text(), first)

    def test_preserve_constraints(self):
        spec = self.review_fixture()
        first = spec.replace("C1 (core). Count.", "C1 (core). Count 12 Widget items.")
        for new in ("C1 (core). Count 10 items.", "C1. Count 12 items.", "Count 12 items."):
            self.server.steps = [self.review_step(first), ([], json.dumps({"P1": new}))]
            with self.assertRaises(SystemExit):
                spite.cmd_review(self.ctx)
            self.assertEqual((self.ctx.dirty / "spec/reviewed-spec.md").read_text(), first)

    def test_repeated_edits_keep_stop_limit(self):
        policy = {"role": "builder", "tools": ["Edit"], "max_requests": 6}
        edit = dict(call("Edit", "main.py", old="a", new="b"), id="x")
        turn = {"finish_reason": "tool_calls", "message": {"tool_calls": [edit]}}
        with patch.object(api, "execute", return_value="Expected a unique match"), \
                patch.object(api, "chat", return_value=turn) as chat:
            with self.assertRaisesRegex(api.SessionError, "Three identical"):
                api.run("compatible", "m", policy, "role", "task")
            self.assertEqual(chat.call_count, 3)
            self.assertTrue(any("third repetition" in str(m.get("content")) for m in
                                chat.call_args.args[2]["messages"] if m["role"] == "user"))

    def test_alternating_reads(self):
        policy = {"role": "builder", "tools": ["Read"], "max_requests": 12}
        def read(name):
            return {"finish_reason": "tool_calls", "message": {"tool_calls": [dict(call("Read", name), id="x")]}}
        with patch.object(api, "execute", return_value="result"), patch.object(api, "chat") as chat:
            chat.side_effect = [read("a"), read("b")] * 6
            with self.assertRaisesRegex(api.SessionError, "Repeated reads"):
                api.run("compatible", "m", policy, "role", "task")
            self.assertEqual(chat.call_count, 5)

    def direct_fixture(self):
        spec = self.review_fixture()
        root = self.ctx.dirty
        self.ctx.args.direct_review = True
        (root / "survey/observations.md").write_text("observed")
        (root / "survey/raw").mkdir()
        (root / "survey/raw/manual.md").write_text("full manual")
        (root / "spite.json").write_text('{"interop_literals":["v2-tag"]}')
        return spec

    def test_read_ranges(self):
        seen = {}
        def fresh(start, value):
            return api.new_read_results([("Read", {"path": "spec/file", "offset": start}, value)], seen)
        self.assertTrue(fresh(0, "abcdefgh"))
        self.assertFalse(fresh(1, "bcde"))
        self.assertFalse(fresh(3, "defgh"))
        self.assertTrue(fresh(8, "abcdefgh"))
        self.assertTrue(fresh(0, "changed"))

    def test_stalled_local_review(self):
        spec = self.direct_fixture()
        root = self.ctx.dirty
        policy = dict(role="reviewer", root=str(root), tools=["Read", "Write"],
                      read_dirs=["survey", "spec"], read_files=["spite.json"], write_dirs=["spec"],
                      write_files=[], log=str(root / "audit.jsonl"), max_requests=4, local_only=True)
        repeat = {"finish_reason": "tool_calls", "message": {"tool_calls": [
            dict(call("Read", "spec/draft-spec.md"), id="read")]}}
        with patch.object(api, "check_local"), patch.object(api, "chat") as chat:
            chat.side_effect = [repeat] * 3 + [{"finish_reason": "stop", "message": {
                "content": spec + "---NOTES---\nRemoved branding."}}]
            api.run("ollama-native", "sample", policy, "role", "task")
            self.assertEqual(chat.call_count, 4)
            self.assertNotIn("tools", chat.call_args.args[2])
            self.assertEqual((root / "spec/reviewed-spec.md").read_text(), spec)

    def test_required_terms(self):
        spec = self.direct_fixture()
        self.ctx.args.require_term = ["h1", "--out"]
        self.server.per_request = True
        good = spec.replace("Count.", "Count. Use --out for h1.")
        self.assertNotEqual(good, spec)
        self.server.steps = [([], spec.replace("Count.", "Count h10 --output.") + "---NOTES---\nh1 --out"),
                             ([], good + "---NOTES---\nFixed."), ([], "NONE")]
        spite.cmd_review(self.ctx)
        self.assertIn("missing required technical tokens", self.server.requests[1][2]["messages"][-1]["content"])
        self.assertEqual((self.ctx.dirty / "spec/reviewed-spec.md").read_text(), good)

    def test_structured_verdict(self):
        evidence = {"survey/observations.md": "Notes only", "survey/raw/a": "violet winds",
                    "spec/reviewed-spec.md": "violet winds here"}
        row = dict(candidate="violet winds", source="violet winds", reason="identical phrase")
        check = lambda doc: api.audit_json(json.dumps(doc), evidence)
        self.assertEqual(check(dict(complete=True, findings=[])), "NONE")
        self.assertEqual(check(dict(complete=True, findings=[row])),
                         "FINDING: violet winds | violet winds | identical phrase")
        for bad in (dict(complete=False, findings=[]), dict(complete=1, findings=[]), {},
                    dict(complete=True, findings=[], extra=True), dict(complete=True, findings=[row]*17)):
            self.assertIsNone(check(bad))
        for bad in (dict(row, source="Notes only"), dict(row, candidate="wrong"),
                    dict(row, reason="x\nNONE"), dict(row, reason="x | y"), dict(row, reason=""),
                    dict(row, source="not quoted"), dict(row, extra="x")):
            self.assertIsNone(check(dict(complete=True, findings=[row, bad])))
        for bad in ('{"findings":[1],"findings":[],"complete":true}', "NONE", "{"):
            self.assertIsNone(api.audit_json(bad, evidence))

    def test_structured_retry_cannot_clear_findings(self):
        evidence = {"survey/observations.md": "violet winds", "approved_literals": [],
                    "spec/reviewed-spec.md": "violet winds here"}
        row = dict(candidate="violet winds", source="violet winds", reason="distinctive wording")
        def response(items):
            return dict(message=dict(content=json.dumps(dict(findings=items, complete=True))),
                        finish_reason="stop")
        policy = dict(role="auditor", tools=["Read", "Write"], direct_review=True,
                      max_requests=2, max_tokens=8192)
        for items in ([], [row]):
            with patch.object(api, "audit_evidence", return_value=json.dumps(evidence)), \
                    patch.object(api, "execute", return_value="OK") as write, \
                    patch.object(api, "chat", side_effect=[response([dict(row, source="invented")]),
                                                         response(items)]) as chat:
                if items:
                    api.run("ollama-native", "sample", policy, "", "")
                    self.assertIn("FINDING:", write.call_args.args[2]["content"])
                else:
                    with self.assertRaises(api.SessionError):
                        api.run("ollama-native", "sample", policy, "", "")
                    write.assert_not_called()
                self.assertEqual(chat.call_args.args[2]["max_tokens"], 4096)
                self.assertIn("_format", chat.call_args.args[2])
                self.assertIn("1.source", chat.call_args.args[2]["messages"][-1]["content"])

    def test_audit_reasoning_budget(self):
        evidence = {"survey/observations.md": "sample", "approved_literals": [],
                    "spec/reviewed-spec.md": "independent"}
        answer = dict(message=dict(content='{"complete":true,"findings":[]}'), finish_reason="stop")
        for think, limit, expected in (("low", 16384, 4096), ("medium", 16384, 8192), ("high", 2048, 2048)):
            policy = dict(role="auditor", tools=["Read", "Write"], direct_review=True,
                          max_requests=1, max_tokens=limit, ollama_think=think)
            with patch.object(api, "audit_evidence", return_value=json.dumps(evidence)), \
                    patch.object(api, "execute", return_value="OK"), \
                    patch.object(api, "chat", return_value=answer) as chat:
                api.run("ollama-native", "sample", policy, "", "")
                self.assertEqual(chat.call_args.args[2]["max_tokens"], expected)

    def test_direct_feedback(self):
        spec = self.direct_fixture()
        self.server.per_request = True
        bad = spec.replace("C2 (core)", "C2") + "---NOTES---\nPrivate rejected reply."
        self.server.steps = [([], bad), ([], spec + "---NOTES---\nUpdated."), ([], "NONE")]
        spite.cmd_review(self.ctx)
        repair = self.server.requests[1][2]["messages"][-1]["content"]
        self.assertIn("checklist IDs or core flags differ", repair)
        self.assertIn("C2 (core).", repair)
        self.assertNotIn("Private rejected reply", repair)
        self.assertEqual(spite.latest_record(self.ctx.dirty, "review")["result"], "pass")

    def test_direct_reviewer_length_retry(self):
        spec = self.direct_fixture()
        self.server.per_request = True
        self.server.finishes = ["length"]
        self.server.steps = [([], "discarded-review-308"), ([], spec + "---NOTES---\nPrivate changes."), ([], "NONE")]
        spite.cmd_review(self.ctx)
        self.assertEqual(len(self.server.requests), 3)
        self.assertNotIn("discarded-review-308", str(self.server.requests[1:]))
        self.assertEqual(spite.latest_record(self.ctx.dirty, "review")["result"], "pass")

    def test_structured_review(self):
        evidence = {"spec/draft-spec.md": "C1 (core). Read\nC2. Export", "approved_literals": ["v2-tag"]}
        data = dict(behavior="Read", interchange="format v2-tag", examples="streak(1,1,[1])=1",
                    checks={"C2": "Export", "C1": "Read"}, notes="Changed.")
        self.assertEqual(api.review_schema(evidence)["properties"]["checks"]["required"], ["C1", "C2"])
        raw = json.dumps(data)
        spec, notes = api.review_reply(api.render_review(raw, evidence), evidence, ["v2-tag"])
        self.assertIn("C1 (core). Read\nC2. Export", spec)
        self.assertNotIn("Changed.", spec)
        self.assertEqual(notes.strip(), "Changed.")
        for invalid in [dict(checks={"C1": "Read"}), dict(extra="x"), dict(interchange="no tag"),
                        dict(behavior=None), dict(notes=" "), dict(checks={"C1": "X\nY", "C2": "Y"})]:
            with self.assertRaises(api.ReviewMismatch):
                api.render_review(json.dumps({**data, **invalid}), evidence)
        with self.assertRaises(api.ReviewMismatch):
            api.render_review('{"notes":"x",' + raw[1:], evidence)

    def test_direct_review(self):
        spec = self.direct_fixture()
        (self.ctx.dirty / "spec/reviewed-spec.md").write_text("stale answer")
        self.server.steps = [([], spec + "---NOTES---\nPrivate changes."), ([], "NONE")]
        spite.cmd_review(self.ctx)
        self.assertEqual(len(self.server.requests), 2)
        for _, _, payload in self.server.requests:
            self.assertNotIn("tools", payload)
            self.assertIn("full manual", payload["messages"][1]["content"])
        evidence = self.server.requests[1][2]["messages"][1]["content"]
        self.assertLess(evidence.index("RESEARCH NOTES ONLY"), evidence.index("PRIMARY SOURCE"))
        self.assertLess(evidence.index("PRIMARY SOURCE"), evidence.index("CANDIDATE"))
        self.assertNotIn("stale answer", str(self.server.requests))
        self.assertNotIn("Private changes.", str(self.server.requests[1]))
        self.assertNotIn("draft-spec.md", self.server.requests[1][2]["messages"][1]["content"])
        self.assertEqual((self.ctx.dirty / "spec/reviewed-spec.md").read_text(), spec)
        self.assertEqual(spite.latest_record(self.ctx.dirty, "review")["result"], "pass")

    def test_direct_audit_passage_recheck(self):
        spec = self.direct_fixture()
        self.ctx.args.corrections = 2
        first = spec + "Widget left.\nWidget right.\n"
        self.server.steps = [([], first + "---NOTES---\nPrivate."),
                             ([], json.dumps({"P1": "Count files.", "P2": "Print result."})),
                             ([], "FINDING: Count files. | full manual | similar wording"),
                             ([], json.dumps({"P1": "Calculate file totals."})),
                             ([], "NONE")]
        spite.cmd_review(self.ctx)
        self.assertFalse(self.server.steps)
        saved = (self.ctx.dirty / "spec/reviewed-spec.md").read_text()
        self.assertEqual(saved, spec + "Calculate file totals.\nPrint result.\n")
        self.assertNotIn("Print result.", str(self.server.requests[3]))
        self.assertIn("Calculate file totals.", str(self.server.requests[4]))
        self.assertEqual(spite.latest_record(self.ctx.dirty, "review")["result"], "pass")

    def test_excerpt_boundaries(self):
        for text in ("nonempty", "prefixnone", "none_suffix", "none\u00e9"):
            self.assertFalse(api.quoted_passage("none", text))
        self.assertTrue(api.quoted_passage("none", "# Input: `none`."))
        self.assertTrue(api.quoted_passage("--opt", "tool --opt=value"))
        evidence = {"spec/reviewed-spec.md": "none", "survey/observations.md": "nonempty"}
        self.assertFalse(api.audit_quotes("FINDING: none | none | same word", evidence))

    def test_update_audit_quotes_both_documents(self):
        evidence = {"survey/observations.md": "current",
                    "survey/raw/manual": "an unusual copper spiral",
                    "spec/reviewed-spec.md": "Keep this rule",
                    "spec/reviewed-delta.md": "C8. Add an unusual copper spiral",
                    "approved_literals": []}
        prompt = api.audit_prompt(evidence)
        self.assertIn("Keep this rule", prompt)
        self.assertIn("C8. Add an unusual copper spiral", prompt)
        finding = "FINDING: unusual copper spiral | unusual copper spiral | copied wording"
        self.assertTrue(api.audit_quotes(finding, evidence))
        self.assertFalse(api.audit_quotes(finding.replace("copper", "bronze"), evidence))
        del evidence["spec/reviewed-delta.md"]
        self.assertFalse(api.audit_quotes(finding, evidence))

    def test_direct_audit_quotes(self):
        evidence = {"spec/reviewed-spec.md": "A unique phrase.", "survey/raw/page": "unique phrase",
                    "survey/observations.md": "invented"}
        good = "FINDING: A unique phrase | unique phrase | wording"
        self.assertTrue(api.audit_quotes(good, evidence))
        self.assertTrue(api.audit_quotes("NONE", evidence))
        for bad in ("", "None", "NONE\n1", good + "\nNONE", good.replace("A unique", "Imagined"),
                    good.replace("| unique phrase", "| invented"), "FINDING: A | | reason"):
            self.assertFalse(api.audit_quotes(bad, evidence))

    def test_direct_verdict_format(self):
        spec = self.direct_fixture()
        self.ctx.args.corrections = 0
        self.server.per_request = True
        self.server.steps = [([], spec + "---NOTES---\nPrivate changes."), ([], "1 finding"),
                             ([], "- FINDING: Count | full manual | wording")]
        with self.assertRaises(SystemExit):
            spite.cmd_review(self.ctx)
        self.assertEqual(len(self.server.requests), 3)
        self.assertNotIn("report the count", str(self.server.requests[1]))
        self.assertIn("Preserve all findings", str(self.server.requests[2]))
        self.assertIn("second reader:", (self.ctx.dirty / "spec/lint-report.txt").read_text())

    def test_plain_none_marker(self):
        spec = "## Interchange formats\nC1 (core). Read.\n## Interop literals\n"
        evidence = {"spec/draft-spec.md": spec, "approved_literals": []}
        suffix = "\n---NOTES---\nChecked."
        with self.assertRaisesRegex(api.ReviewMismatch, "plain none"):
            api.review_reply(spec + "`none`" + suffix, evidence)
        self.assertIn("none", api.review_reply(spec + "none" + suffix, evidence)[0])
        evidence["approved_literals"] = ["none"]
        self.assertIn("`none`", api.review_reply(spec + "`none`" + suffix, evidence)[0])

    def test_direct_invalid(self):
        spec = self.direct_fixture()
        evidence = {"spec/draft-spec.md": spec, "approved_literals": ["v2-tag"]}
        for bad in (spec.replace("C2", "C1"), spec.replace("(core)", ""), spec.replace("v2-tag", ""),
                    spec.replace("Interchange", "Formats"), spec + "C3. Added",
                    spec + "## Interop literals\n~~~\nv2-tag\n~~~"):
            with self.assertRaises(ValueError):
                api.review_reply(bad + "\n---NOTES---\nChanges.", evidence)
        self.server.steps = [([], spec)] * 3
        with self.assertRaises(SystemExit):
            spite.cmd_review(self.ctx)
        self.assertFalse((self.ctx.dirty / "spec/reviewed-spec.md").exists())

    def test_direct_oversize(self):
        self.direct_fixture()
        (self.ctx.dirty / "survey/raw/manual.md").write_text("x" * 33000)
        with self.assertRaises(SystemExit):
            spite.cmd_review(self.ctx)
        self.assertFalse(self.server.requests)

    def test_stalled_audit(self):
        spec = self.review_fixture()
        root = self.ctx.dirty
        (root / "spec/reviewed-spec.md").write_text(spec)
        (root / "survey/observations.md").write_text("observed")
        (root / "survey/raw").mkdir()
        (root / "survey/raw/manual.md").write_text("full manual")
        (root / "spite.json").write_text('{"interop_literals":["v2-tag"]}')
        policy = {"role": "auditor", "root": str(root), "tools": ["Read", "Write"],
                  "read_dirs": ["survey", "spec"], "read_files": ["spite.json"],
                  "write_files": ["spec/audit-findings.md"], "write_dirs": [],
                  "log": str(root / "audit.jsonl"), "max_requests": 4}
        repeat = {"finish_reason": "tool_calls", "message": {"tool_calls": [
            dict(call("Read", "spec/reviewed-spec.md"), id="read")]}}
        path = root / "spec/audit-findings.md"
        for verdict in ("NONE\n1 finding", "- FINDING: line 3 | wording | Count", "NONE"):
            with patch.object(api, "chat") as chat:
                chat.side_effect = [repeat] * 3 + [{"finish_reason": "stop", "message": {"content": verdict}}]
                if verdict.startswith("NONE\n"):
                    with self.assertRaisesRegex(api.SessionError, "Invalid final"):
                        api.run("compatible", "m", policy, "role", "task")
                    self.assertFalse(path.exists())
                else:
                    api.run("compatible", "m", policy, "role", "task")
                    self.assertEqual(path.read_text(), verdict)
                final = chat.call_args.args[2]
                self.assertNotIn("tools", final)
                self.assertIn("full manual", final["messages"][1]["content"])
                self.assertEqual(chat.call_count, 4)
        (root / "survey/raw/manual.md").write_text("x" * 33000)
        with self.assertRaisesRegex(api.SessionError, "complete evidence"):
            api.audit_evidence(policy)

    def test_staged_tester(self):
        clean = self.ctx.clean
        (clean / "tests").mkdir()
        (clean / "INTERFACE.md").write_text("run")
        (clean / "private.py").write_text("implementation")
        test = clean / "tests/test_first.py"
        test.write_text("original")
        def attempt(ctx, role, task, repo):
            self.assertEqual(role, "tester")
            self.assertFalse((repo / "private.py").exists())
            (repo / "tests/test_first.py").write_text("edited")
            if task == "stray":
                (repo / "INTERFACE.md").write_text("invalid")
            return {"ok": task != "fail", "why": "failure" if task == "fail" else None}
        with patch.object(spite, "run_session", side_effect=attempt):
            for task in ("fail", "stray"):
                self.assertTrue(spite.staged_build(self.ctx, task, "tester")[1])
                self.assertEqual(test.read_text(), "original")
            self.assertFalse(spite.staged_build(self.ctx, "ok", "tester")[1])
            self.assertEqual(test.read_text(), "edited")

    def test_diagnose(self):
        self.assertEqual(spite.test_diagnosis(1, [], 0, True, False, "AssertionError"), "assertion")
        self.assertEqual(spite.test_diagnosis(0, ["setup"], 0, True, True, ""), "setup")
        self.assertEqual(spite.test_diagnosis(0, [], 0, False, False, ""), "coverage")
        self.assertEqual(spite.test_diagnosis(0, [], 1, True, False, ""), "provenance")
        data = dict(category="fixture", requirement="C1", evidence="C1 (core). Count.",
                    observation="FAIL: empty", reason="The input was not empty.")
        spec, report = "C1 (core). Count.", "FAIL: empty"
        self.assertEqual(spite.diagnosis_result(json.dumps(data), spec, report), data)
        with self.assertRaises(SystemExit):
            spite.diagnosis_result(json.dumps(data), spec, "No failures")
        self.assertTrue(any("duplicate checklist" in issue for issue in spite.spec_shape_failures(spec + "\n" + spec)))
        for name in ("tests/test_sample.py", "reports/test-report.txt", "INTERFACE.md", "main.py"):
            path = self.ctx.clean / name
            path.parent.mkdir(exist_ok=True)
            path.write_text("secret file" if name == "main.py" else name)
        self.server.calls = [call("Read", p) for p in ("spec/frozen-spec.md", "INTERFACE.md",
                             "reports/test-report.txt", "tests/test_sample.py", "main.py")]
        self.assertTrue(spite.run_session(self.ctx, "diagnose", "triage")["ok"])
        self.assertNotIn("secret file", json.dumps(self.server.requests))

    def test_session_metrics(self):
        self.server.calls = [call("Read", "spec/frozen-spec.md"), call("Write", "file", content="one")]
        result = spite.run_session(self.ctx, "builder", "build")
        stats = spite.load_json(result["run_dir"] / "metrics.json")
        self.assertEqual(stats["requests"], 2)
        self.assertIsNone(stats["input_tokens"])
        self.assertNotIn("test-token", json.dumps(stats))
        self.assertNotIn("requests", result["public"])

    def test_api_limits_and_probe(self):
        self.server.calls = [call("Read", "sample.txt")]
        self.assertTrue(api.probe(*api.endpoint("compatible", "sample"), "sample", 2))
        self.ctx.args.max_requests, self.ctx.args.max_tokens = 1, 200
        self.server.calls = [call("Read", "spec/frozen-spec.md", offset=1, limit=3)]
        result = spite.run_session(self.ctx, "builder", "read")
        self.assertFalse(result["ok"])
        self.assertEqual(self.server.requests[-1][2]["max_tokens"], 200)
        self.assertIn("request limit", (result["run_dir"] / "stderr.txt").read_text())
        policy = spite.load_json(result["run_dir"] / "policy.json")
        self.assertEqual(api.execute(policy, "Read", dict(path="spec/frozen-spec.md", offset=1, limit=3),
                                     set(), set()), "roz")
        policy["max_requests"] = 5
        with patch.object(api.time, "sleep"), patch.object(api, "chat") as chat:
            chat.side_effect = urllib.error.HTTPError("url", 503, "busy", {}, None)
            with self.assertRaises(urllib.error.HTTPError):
                api.run("compatible", "m", policy, "role", "task")
            self.assertEqual(chat.call_count, 3)
        repeated = call("Read", "spec/frozen-spec.md")
        repeated["id"] = "call"
        with patch.object(api, "chat", return_value={"finish_reason": "tool_calls",
                                                    "message": {"tool_calls": [repeated]}}) as chat:
            with self.assertRaisesRegex(api.SessionError, "without progress"):
                api.run("compatible", "m", policy, "role", "task")
            self.assertEqual(chat.call_count, 3)

    @unittest.skipUnless(os.getenv("SPITE_TEST_DOCKER") == "1", "set SPITE_TEST_DOCKER=1 for container test")
    def test_pipeline(self):
        self.pipeline(False)

    @unittest.skipUnless(os.getenv("SPITE_TEST_DOCKER") == "1", "requires Docker")
    def test_planned_update(self):
        self.pipeline(True)

    def pipeline(self, planned, rehearsal=None, previous_cli=None):
        """Use real CLI steps and a deterministic Chat Completions server."""
        def step(source, outputs=None, reply="done"):
            calls = [call("Read", p) for p in (source if isinstance(source, list) else [source])]
            for path, content in (outputs or {}).items():
                calls.append(call("Write", path, content=content))
            return calls, reply

        spec = """# Spec

## 1. Purpose
Return the number of entries.

## 4. Interfaces
Run python count.py with a list of words.

## 5. Interchange formats
None.

## 8. Conformance checklist
C1 (core). Given two words, print 2.

## 9. Interop literals
- `pebblecount-export`
"""
        tests = """from pathlib import Path
import subprocess
import unittest

class Count(unittest.TestCase):
    def test_c1(self):
        for name in (".git", "records", "provenance", "PROVENANCE.md"):
            self.assertFalse(Path(name).exists())
        from count import FORMAT
        self.assertEqual(FORMAT, "wiretoken0001")
        output = subprocess.check_output(["python", "count.py", "red", "green"])
        self.assertEqual(output.strip(), b"2")
"""
        notes = ("An operator can submit any sequence of tokens. The result indicates how many were supplied. "
                 "The order does not affect the outcome. Repeated inputs are each treated as distinct entries. "
                 "An empty invocation should yield zero. The result is displayed on standard output and includes "
                 "a final line break. No persistent state is needed.")
        frozen = "spec/frozen-spec.md"
        self.server.steps = [
            step("survey/raw/input.md", {"survey/observations.md": notes,
                 "survey/sources.csv": "id,url,title,accessed,kind,access\nS1,https://example.test,Help,2026-01-01,docs,public\n"}),
            step("survey/observations.md", {"spec/draft-spec.md": spec}),
            step("spec/draft-spec.md", {"spec/reviewed-spec.md": spec, "spec/reviewer-notes.md": "OK"}),
            step(["spec/reviewed-spec.md", "survey/observations.md"], {"spec/audit-findings.md": "NONE"}),
            step("spec.md", reply="GUESS: unknown | 0 | common behaviour"),
            step(frozen, {"count.py": "import sys\nFORMAT = 'wiretoken0001'\nprint(len(sys.argv) - 1)\n", "INTERFACE.md": "python count.py WORD ..."}),
            step([frozen, "INTERFACE.md"], {"tests/test_count.py": tests}),
            step([frozen, "INTERFACE.md"], {"README.md": "# Totaler\nRun python count.py with the desired arguments."}),
        ]
        initial = self.server.steps.copy()
        root = self.ctx.root / "pipeline"
        pages = root / "pages"
        pages.mkdir(parents=True)
        (pages / "input.md").write_text("The tool counts supplied arguments.")
        if planned:
            (pages / "retired.md").write_text("Old page")

        def run(*args):
            cli_args = ["--root", str(root), *args]
            if previous_cli is None:
                spite.main(cli_args)
            else:
                result = subprocess.run([sys.executable, "-IB", str(previous_cli), *cli_args],
                                        stdin=subprocess.DEVNULL, timeout=120)
                if result.returncode:
                    raise SystemExit(result.returncode)

        with patch.dict(os.environ, SPITE_PROVIDER="", SPITE_MODEL=""):
            run("--provider", "compatible", "--model", "mock-a", "demo", "demo")
            run("config", "demo", "--clean-provider", "compatible", "--clean-model", "mock-b")
            run("config", "demo", "--role", "auditor", "--provider", "compatible", "--model", "mock-audit")
            run("survey", "demo", "--from-dir", str(pages))
            run("partition", "demo")
            self.server.steps[:0] = [
                initial[2],
                step(["spec/reviewed-spec.md", "survey/observations.md"], {"spec/audit-findings.md": "unsure"}),
            ]
            with self.assertRaises(SystemExit):
                run("review", "demo")
            self.server.steps[:1] = [
                step("spec/draft-spec.md", {"spec/reviewed-spec.md": spec.replace("entries.", "Pebblecount entries.")}),
                ([], json.dumps({"P1": "Return the number of entries."})),
            ]
            run("review", "demo")
            self.assertTrue(spite.latest_record(root / "spite-demo-dirty", "review")["checks"]["automatic_correction"])
            reviewed = root / "spite-demo-dirty/spec/reviewed-spec.md"
            old = reviewed.read_bytes()
            reviewed.write_bytes(old.replace(b"entries", b"items"))
            run("review", "demo", "--lint-only")
            with self.assertRaises(SystemExit):
                run("freeze", "demo")
            reviewed.write_bytes(old)
            boundary = len(self.server.requests)
            run("freeze", "demo")
            self.server.steps.insert(0, step(frozen, {"scratch.py": "partial"}))
            with self.assertRaises(SystemExit):
                run("build", "demo")
            self.assertFalse((root / "spite-tally/scratch.py").exists())
            run("build", "demo")
            run("test", "demo")
            run("emit", "demo", "--name", "Totaler", "--license", "Apache-2.0", "--no-name-check")
            self.assertFalse(self.server.steps)
            clean = root / "spite-tally"
            self.assertTrue(spite.sc.verify_bundle(clean)[0])
            model_requests = json.dumps(self.server.requests[boundary:])
            self.assertIn("wiretoken0001", model_requests)
            self.assertNotIn("pebblecount-export", model_requests)
            self.assertIn("pebblecount-export", (clean / "count.py").read_text())
            self.assertIn("pebblecount-export", (clean / "tests/test_count.py").read_text())
            self.assertNotIn("wiretoken", (clean / "provenance/frozen-spec.md").read_text())
            if rehearsal is not None:
                shutil.copytree(clean / "provenance", rehearsal / "first")
                previous_cli = None
                source_workspace = root
                moved = root.parent / "migrated workspace"
                run("migrate", "demo", "--to", str(moved), "--plan")
                self.assertFalse(moved.exists())
                run("migrate", "demo", "--to", str(moved))
                root = moved
                clean = root / "spite-tally"
                reviewed = root / "spite-demo-dirty/spec/reviewed-spec.md"
            if planned:
                dirty = root / "spite-demo-dirty"
                config = dirty / "spite.json"
                before = config.read_bytes()
                args = ["update", "demo", "--from-dir", str(pages)]
                with patch.object(spite, "anchor") as anchor, contextlib.redirect_stdout(io.StringIO()):
                    run(*args)
                    anchor.assert_not_called()
                self.assertEqual(config.read_bytes(), before)
                (pages / "retired.md").unlink()
                (pages / "input.md").write_text("Count every argument.")
                (pages / "new.md").write_text("Three arguments give three.")
                with patch.object(spite, "anchor") as anchor, contextlib.redirect_stdout(io.StringIO()) as out:
                    run(*args, "--plan")
                    anchor.assert_not_called()
                plan = json.loads(out.getvalue())
                self.assertEqual(plan["changes"], {"added": 1, "changed": 1, "removed": 1})
                self.assertNotIn("input.md", out.getvalue())
                self.assertEqual(config.read_bytes(), before)
                (pages / "new.md").write_text("Changed since preview")
                with self.assertRaises(SystemExit):
                    run(*args, "--expect", plan["approval"])
                self.assertEqual(config.read_bytes(), before)
                (pages / "new.md").write_text("Three arguments give three.")
                observations = dirty / "survey/observations.md"
                previous = observations.read_bytes()
                observations.write_bytes(previous + b" later edits")
                with self.assertRaises(SystemExit):
                    run(*args, "--expect", plan["approval"])
                self.assertEqual(config.read_bytes(), before)
                observations.write_bytes(previous)
                with patch.object(spite.updates, "atomic", side_effect=InterruptedError), self.assertRaises(InterruptedError):
                    run(*args, "--expect", plan["approval"])
                self.assertEqual(config.read_bytes(), before)
                run("dashboard", "demo", "--out", str(root / "opening.json"))
                opening = json.loads((root / "opening.json").read_bytes())
                self.assertTrue(opening["opening_interrupted"])
                self.assertIn("Repeat the original update", opening["next_action"])
                with self.assertRaisesRegex(SystemExit, "Repeat the original update"):
                    run("survey", "demo", "--from-dir", str(pages))
                with self.assertRaisesRegex(SystemExit, "Repeat the original update"):
                    run("run", "demo", "--plan")
                self.assertTrue((dirty / "survey/raw/retired.md").is_file())
                run(*args, "--expect", plan["approval"])
                self.assertEqual(len(spite.records_of(dirty, "update-start")), 1)
                (pages / "new.md").write_text("Changed after approval")
                with self.assertRaises(SystemExit):
                    run("survey", "demo", "--from-dir", str(pages))
                self.assertTrue((dirty / "survey/raw/retired.md").is_file())
                (pages / "new.md").write_text("Three arguments give three.")
                with self.assertRaises(SystemExit):
                    run("partition", "demo")
            else:
                run("update", "demo")
            updated = spec.replace("two words, print 2", "three words, print 3")
            delta = "Changed C1: use three arguments."
            self.server.steps = [
                initial[0],
                step("survey/observations.md", {"spec/draft-spec.md": updated, "spec/draft-delta.md": delta}),
                step(["spec/draft-spec.md", "spec/draft-delta.md"],
                     {"spec/reviewed-spec.md": updated, "spec/reviewed-delta.md": delta + " Pebblecount"}),
                ([], json.dumps({"P1": delta})),
                step(["spec/reviewed-spec.md", "spec/reviewed-delta.md", "survey/observations.md"],
                     {"spec/audit-findings.md": "NONE"}),
                initial[4],
                step([frozen, "spec/frozen-delta.md"], {"INTERFACE.md": "python count.py WORD ... (v2)"}),
                step([frozen, "spec/frozen-delta.md", "INTERFACE.md"],
                     {"tests/test_count.py": tests.replace('"green"', '"green", "blue"').replace('b"2"', 'b"3"')}),
                initial[7],
            ]
            run("survey", "demo", "--from-dir", str(pages))
            if planned:
                raw = dirty / "survey/raw"
                self.assertFalse((raw / "retired.md").exists())
                self.assertTrue(list((dirty / "set-aside").glob("*/survey/raw/retired.md")))
                self.assertEqual((raw / "input.md").read_bytes(), (pages / "input.md").read_bytes())
                (raw / "new.md").write_text("Unexpected edit")
                with self.assertRaises(SystemExit):
                    run("partition", "demo")
                shutil.copyfile(pages / "new.md", raw / "new.md")
                current = observations.read_bytes()
                observations.write_bytes(current + b" stale")
                with self.assertRaises(SystemExit):
                    run("partition", "demo")
                observations.write_bytes(current)
                with self.assertRaises(SystemExit):
                    run("review", "demo")
            run("partition", "demo")
            run("review", "demo")
            delta_file = reviewed.with_name("reviewed-delta.md")
            delta_file.write_text("Changed C1: use four arguments.")
            with self.assertRaises(SystemExit):
                run("freeze", "demo")
            delta_file.write_text(delta)
            for stage in ("freeze", "build", "test"):
                run(stage, "demo")
            emit_args = ("emit", "demo", "--name", "Totaler", "--license", "Apache-2.0", "--no-name-check")
            if planned:
                original = spite.spite_optimize.atomic

                def interrupted(path, data):
                    if path == config and "update_cycle" not in data:
                        raise InterruptedError("interrupted after clean release commit")
                    original(path, data)

                with patch.object(spite.spite_optimize, "atomic", interrupted), self.assertRaises(InterruptedError):
                    run(*emit_args)
                self.assertIn("update_cycle", json.loads(config.read_bytes()))
                run("dashboard", "demo", "--out", str(root / "before.json"))
                before = json.loads((root / "before.json").read_bytes())
                self.assertIn("--recover", before["next_action"])
                committed = spite.latest_record(clean, "emit")
                run("update", "demo", "--recover")
                self.assertEqual(spite.latest_record(clean, "emit"), committed)
                self.assertNotIn("update_cycle", json.loads(config.read_bytes()))
                self.assertEqual(len([r for r in spite.records_of(clean, "emit") if r["result"] == "pass"]), 2)
            else:
                run(*emit_args)
            self.assertEqual(spite.latest_record(clean, "emit")["checks"]["update_number"], 2)
            run("dashboard", "demo", "--out", str(root / "summary.json"))
            view = json.loads((root / "summary.json").read_bytes())
            self.assertEqual(view["releases"], [{"number": 1, "updated": False}, {"number": 2, "updated": True}])
            self.assertFalse(view["updating"])
            self.assertTrue(view["isolation"]["export verification"])
            self.assertNotIn("--recover", view["next_action"])
            self.assertEqual(view["working_tree"], "clean")
            self.assertFalse(view["opening_interrupted"])
            extra = clean / "untracked-private-note.txt"
            extra.write_text("synthetic")
            run("dashboard", "demo", "--out", str(root / "drift.json"))
            drift = json.loads((root / "drift.json").read_bytes())
            self.assertEqual(drift["isolation"], view["isolation"])
            self.assertEqual(drift["working_tree"], "modified")
            self.assertIn("uncommitted", drift["next_action"])
            self.assertNotIn(extra.name, json.dumps(drift))
            extra.unlink()
            ctx = spite.Ctx(argparse.Namespace(root=root, target="demo"))
            self.assertFalse(spite.updates.interrupted_start(ctx, spite))
        self.assertFalse(self.server.steps)
        self.assertTrue(spite.latest_record(clean, "test")["checks"]["sandboxed"])
        ok, info = spite.sc.verify_bundle(clean / "provenance")
        self.assertTrue(ok, info)
        impact = spite.latest_record(clean, "test")["checks"]["requirement_coverage"]["update"]
        self.assertIn("C1", impact["changed"])
        self.assertFalse(impact["affected_without_test"])
        if rehearsal is not None:
            import spite_agent
            project = spite_agent.Project(argparse.Namespace(root=root, target="demo", project="team",
                                                             pages=pages))
            view = project.view("verify")
            self.assertEqual((view["verdict"], view["predecessor"]), ("consistent", "linked"))
            self.assertEqual(project.view("coverage")["recorded_test"], "pass")
            self.assertEqual(project.view("status")["release_count"], 2)
            self.assertFalse(any(project.view("update_preview")["changes"].values()))
            verifier = clean / "provenance/verify.py"
            prior_verifier = verifier.read_bytes()
            try:
                verifier.write_text("raise RuntimeError('untrusted')", encoding="utf-8")
                self.assertEqual(project.view("verify")["verdict"], "failed")
            finally:
                verifier.write_bytes(prior_verifier)
            shutil.copytree(clean / "provenance", rehearsal / "second")
            spite.main(["--root", str(source_workspace), "migrate", "demo", "--to", str(root), "--check-rollback"])
            source = source_workspace / "spite-tally"
            self.assertTrue(spite.sc.verify_bundle(source)[0])

            def manifest(directory):
                return {p.relative_to(directory): spite.sc.sha256_file(p)
                        for p in directory.rglob("*") if p.is_file()}

            self.assertEqual(manifest(source / "provenance"), manifest(rehearsal / "first"))
            (rehearsal / "recovery.json").write_text(json.dumps({
                "update_start": len(spite.records_of(dirty, "update-start")) == 1,
                "release_closure": spite.latest_record(clean, "emit") == committed,
                "original_export_unchanged": True,
            }), encoding="utf-8")
            return
        with tempfile.TemporaryDirectory() as isolated:
            export = Path(isolated) / "bundle"
            shutil.copytree(clean / "provenance", export)
            cmd = [sys.executable, "-I", str(export / "verify.py")]
            result = subprocess.run(cmd, cwd=isolated, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout)
            (export / "frozen-spec.md").write_text("modified")
            result = subprocess.run(cmd, cwd=isolated, capture_output=True, timeout=30)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"PROBLEMS FOUND", result.stdout)
        published_delta = clean / "provenance/frozen-delta.md"
        self.assertTrue(published_delta.is_file())
        published_delta.write_text("changed after release")
        self.assertFalse(spite.sc.verify_bundle(clean)[0])
        starts = [p["model"] for _, _, p in self.server.requests if len(p["messages"]) == 2]
        self.assertEqual(starts.count("mock-audit"), 3)
        self.assertEqual(set(starts), {"mock-a", "mock-b", "mock-audit"})
        for _, _, payload in self.server.requests:
            if payload["model"] == "mock-b":
                self.assertNotIn("pebblecount", json.dumps(payload).lower())
                self.assertNotIn("test-token", json.dumps(payload))

        # Run the benchmark CLI through the local scripted server too.
        self.server.steps = initial.copy()
        plain = spec.replace("- `pebblecount-export`", "none")
        self.server.steps[1] = step("survey/observations.md", {"spec/draft-spec.md": plain})
        self.server.steps[2] = step("spec/draft-spec.md",
                                    {"spec/reviewed-spec.md": plain, "spec/reviewer-notes.md": "OK"})
        self.server.steps[5] = step(frozen, {"count.py": "import sys\nprint(len(sys.argv) - 1)\n",
                                             "INTERFACE.md": "python count.py WORD ..."})
        plain_tests = tests.replace('        from count import FORMAT\n        self.assertEqual(FORMAT, "wiretoken0001")\n', '')
        self.server.steps[6] = step([frozen, "INTERFACE.md"], {"tests/test_count.py": plain_tests})
        self.server.steps[0] = step("survey/raw/help.md", {"survey/observations.md": notes,
            "survey/sources.csv": "id,url,title,accessed,kind,access\nS1,https://example.test,Help,2026-01-01,docs,public\n"})
        out = self.ctx.root / "benchmark"
        with patch.object(sys, "argv", ["benchmark", "--out", str(out), "--provider", "compatible",
                                       "--model", "mock-a", "--role", "auditor", "mock-audit"]):
            self.assertEqual(benchmark.main(), 0)
        report = spite.load_json(next(out.glob("words-*/benchmark.json")))
        self.assertTrue(report["passed"])
        self.assertEqual(report["review_rounds"][0]["result"], "pass")
        self.assertEqual(report["review_rounds"][0]["passages"], 0)
        self.assertFalse(self.server.steps)


if __name__ == "__main__":
    unittest.main()
