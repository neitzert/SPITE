"""Exercise the API worker and the runner without credentials or external network access."""
import argparse
import io
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spite
import spite_api as api


def call(name, path, **kwargs):
    return {"type": "function", "function": {"name": name, "arguments": json.dumps(dict(path=path, **kwargs))}}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append((self.path, self.headers.get("Authorization"), data))
        if hasattr(self.server, "steps") and len(data["messages"]) == 2:
            self.server.calls, self.server.reply = self.server.steps.pop(0)
        calls = self.server.calls
        self.server.calls = []
        for i, tool in enumerate(calls):
            tool["id"] = str(i)
        choice = {"message": {"content": None, "tool_calls": calls}, "finish_reason": "tool_calls"} if calls else {
            "message": {"content": getattr(self.server, "reply", "done")}, "finish_reason": "stop"}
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

    def test_routing(self):
        with self.assertRaises(SystemExit):
            spite.run_session(self.ctx, "survey", "live")
        self.ctx.args.budget = 1
        with self.assertRaises(SystemExit):
            spite.run_session(self.ctx, "survey", "saved", no_web=True)
        self.assertFalse(self.server.requests)
        self.ctx.args.budget = None
        self.server.calls = [call("Read", "spite.json")]
        (self.ctx.dirty / "spite.json").write_text("{}")
        spite.run_session(self.ctx, "survey", "saved", no_web=True)
        (self.ctx.clean / "spec.md").write_bytes(b"sample")
        self.server.calls = [{"type": "function", "function": {"name": "Read", "arguments": json.dumps(
            {"type": "function", "function": "Read", "parameters": {"path": "spec.md"}})}}]
        result = spite.run_session(self.ctx, "identify", "guess", repo=self.ctx.clean)
        self.assertTrue(result["ok"])
        self.assertNotIn("tools", self.server.requests[-1][2])
        self.assertEqual(self.server.requests[-1][2]["messages"][-1]["content"], "sample")
        self.assertEqual([r[2]["model"] for r in self.server.requests], ["a", "a", "b", "b"])
        self.assertEqual(len(self.server.requests[-2][2]["messages"]), 2)
        self.assertEqual(api.endpoint("ollama", "m"), ("http://127.0.0.1:11434/v1/chat/completions", None))
        self.assertEqual(api.endpoint("openai", "m"), ("https://api.openai.com/v1/chat/completions", "different-token"))


    @unittest.skipUnless(os.getenv("SPITE_TEST_DOCKER") == "1", "set SPITE_TEST_DOCKER=1 for container test")
    def test_pipeline(self):
        """Use real CLI steps and a deterministic Chat Completions server."""
        def step(source, outputs=None, reply="done"):
            calls = [call("Read", source)]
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
none
"""
        tests = """import subprocess
import unittest

class Count(unittest.TestCase):
    def test_c1(self):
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
            step("spec/reviewed-spec.md", {"spec/audit-findings.md": "NONE"}),
            step("spec.md", reply="GUESS: unknown | 0 | common behaviour"),
            step(frozen, {"count.py": "import sys\nprint(len(sys.argv) - 1)\n", "INTERFACE.md": "python count.py WORD ..."}),
            step(frozen, {"tests/test_count.py": tests}),
            step(frozen, {"README.md": "# Totaler\nRun python count.py with the desired arguments."}),
        ]
        root = self.ctx.root / "pipeline"
        pages = root / "pages"
        pages.mkdir(parents=True)
        (pages / "input.md").write_text("The tool counts supplied arguments.")
        def run(*args):
            spite.main(["--root", str(root), *args])

        with patch.dict(os.environ, SPITE_PROVIDER="", SPITE_MODEL=""):
            run("--provider", "compatible", "--model", "mock-a", "demo", "demo")
            run("config", "demo", "--clean-provider", "compatible", "--clean-model", "mock-b")
            run("survey", "demo", "--from-dir", str(pages))
            for stage in ("partition", "review", "freeze", "build", "test"):
                run(stage, "demo")
            run("emit", "demo", "--name", "Totaler", "--license", "Apache-2.0", "--no-name-check")
        self.assertFalse(self.server.steps)
        clean = root / "spite-tally"
        self.assertTrue(spite.latest_record(clean, "test")["checks"]["sandboxed"])
        ok, info = spite.sc.verify_bundle(clean / "provenance")
        self.assertTrue(ok, info)
        for _, _, payload in self.server.requests:
            if payload["model"] == "mock-b":
                self.assertNotIn("Pebblecount", json.dumps(payload))
                self.assertNotIn("test-token", json.dumps(payload))


if __name__ == "__main__":
    unittest.main()
