"""Protocol tests with local fixtures. Never send provider traffic or start a real CLI."""
import argparse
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
import spite_api as api
import spite_providers as providers


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, OPENAI_API_KEY="openai-sample", ANTHROPIC_API_KEY="anthropic-sample",
                         GEMINI_API_KEY="gemini-sample", OPENROUTER_API_KEY="router-sample",
                         CODEX_API_KEY="codex-sample", SPITE_CODEX_IMAGE="local/codex@sha256:" + "a" * 64,
                         SPITE_OLLAMA_PORT="11434", SPITE_BASE_URL="http://127.0.0.1:8000/v1",
                         SPITE_API_KEY="compatible-sample")
        env.start()
        self.addCleanup(env.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "spec").mkdir()
        (self.root / "spec/frozen-spec.md").write_text("frozen", encoding="utf-8")
        self.policy = dict(role="builder", root=str(self.root), tools=["Read", "Write"], read_dirs=["spec"],
                           read_files=[], write_dirs=["src"], write_files=[], log=str(self.root / "audit.jsonl"),
                           metrics=str(self.root / "requests.jsonl"), max_requests=2, max_tokens=1024)
        self.calls = [("Read", {"path": "spec/frozen-spec.md"}), ("Write", {"path": "src/out", "content": "ok"})]

    def exercise(self, name, first, final):
        with patch("urllib.request.build_opener") as build:
            sender = build.return_value.open
            sender.side_effect = [io.BytesIO(json.dumps(v).encode()) for v in (first, final)]
            self.assertEqual(api.run(name, "sample", self.policy, "role", "task"), "complete")
            self.assertEqual((self.root / "src/out").read_text(), "ok")
            requests = [item.args[0] for item in sender.call_args_list]
            self.assertEqual(len(requests), 2)
            self.assertNotIn("sample-key", requests[0].full_url)
            self.assertIn(b"frozen", requests[1].data)
            return requests[0], json.loads(requests[0].data), json.loads(requests[1].data)

    def test_responses_round_trip(self):
        items = [{"type": "reasoning", "encrypted_content": "opaque", "summary": []}]
        items.extend(dict(type="function_call", name=name, arguments=json.dumps(args), call_id=str(i))
                     for i, (name, args) in enumerate(self.calls))
        req, start, follow = self.exercise("responses", dict(status="completed", output=items),
            dict(status="completed", output=[dict(type="message", content=[dict(type="output_text", text="complete")])]))
        self.assertEqual(req.full_url, "https://api.openai.com/v1/responses")
        self.assertFalse(start["store"])
        self.assertEqual(start["max_output_tokens"], 1024)
        self.assertEqual(start["tools"][0]["name"], "Read")
        self.assertEqual(follow["input"][1:4], items)
        self.assertEqual([x["call_id"] for x in follow["input"][-2:]], ["0", "1"])
        self.assertEqual(follow["input"][-1]["type"], "function_call_output")

    def test_anthropic_round_trip(self):
        calls = [dict(type="tool_use", id=str(i), name=name, input=args) for i, (name, args) in enumerate(self.calls)]
        req, start, follow = self.exercise("anthropic", dict(stop_reason="tool_use", content=calls),
            dict(stop_reason="end_turn", content=[dict(type="text", text="complete")]))
        self.assertEqual(req.get_header("X-api-key"), "anthropic-sample")
        self.assertIsNone(req.get_header("Authorization"))
        self.assertIn("input_schema", start["tools"][0])
        self.assertEqual(start["max_tokens"], 1024)
        self.assertEqual([x["tool_use_id"] for x in follow["messages"][-1]["content"]], ["0", "1"])

    def test_gemini_round_trip(self):
        calls = [dict(functionCall=dict(id=str(i), name=name, args=args), thoughtSignature="opaque")
                 for i, (name, args) in enumerate(self.calls)]
        def reply(parts):
            return dict(candidates=[dict(finishReason="STOP", content=dict(role="model", parts=parts))])
        req, start, follow = self.exercise("gemini", reply(calls), reply([{"text": "complete"}]))
        self.assertEqual(req.get_header("X-goog-api-key"), "gemini-sample")
        self.assertNotIn("gemini-sample", req.full_url)
        self.assertEqual(start["generationConfig"]["maxOutputTokens"], 1024)
        self.assertEqual(follow["contents"][-2]["parts"], calls)
        self.assertEqual([x["functionResponse"]["name"] for x in follow["contents"][-1]["parts"]], ["Read", "Write"])

    def test_native_sampling(self):
        self.policy["temperature"] = 0.0
        calls = [dict(function=dict(name=name, arguments=args)) for name, args in self.calls]
        _, first, final = self.exercise("ollama-native",
            dict(done=True, message=dict(role="assistant", content="", tool_calls=calls)),
            dict(done=True, message=dict(role="assistant", content="complete")))
        for turn in (first, final):
            self.assertEqual(turn["options"]["temperature"], 0.0)
            self.assertEqual(turn["options"]["num_predict"], 1024)

    def test_ollama_thinking_choice(self):
        calls = [dict(function=dict(name=name, arguments=args)) for name, args in self.calls]
        for mode, value in (("off", False), ("on", True), ("low", "low")):
            self.policy["ollama_think"] = mode
            _, first, final = self.exercise("ollama-native",
                dict(done=True, message=dict(role="assistant", content="", tool_calls=calls)),
                dict(done=True, message=dict(role="assistant", content="complete")))
            for turn in (first, final):
                self.assertEqual(turn["think"], value)

    def test_ollama_round_trip(self):
        calls = [dict(function=dict(name=name, arguments=args)) for name, args in self.calls]
        req, start, follow = self.exercise("ollama-native",
            dict(done=True, message=dict(role="assistant", content="", tool_calls=calls), prompt_eval_count=10, eval_count=4),
            dict(done=True, message=dict(role="assistant", content="complete"), prompt_eval_count=20, eval_count=5))
        self.assertEqual(req.full_url, "http://127.0.0.1:11434/api/chat")
        self.assertNotIn("think", start)
        self.assertFalse(start["stream"])
        self.assertNotIn("temperature", start["options"])
        self.assertEqual(start["options"]["num_predict"], 1024)
        self.assertEqual(follow["messages"][-1]["tool_name"], "Write")
        self.assertEqual([json.loads(line)["prompt_tokens"] for line in
                          (self.root / "requests.jsonl").read_text().splitlines()], [10, 20])

    def test_ollama_length(self):
        response = dict(done=True, done_reason="length", message={"content": "partial"})
        self.assertEqual(providers.decode("ollama", response)["finish_reason"], "length")
        response["done"] = False
        self.assertEqual(providers.decode("ollama", response)["finish_reason"], "content_filter")

    def test_incomplete(self):
        for wire, response in [("responses", {"status": "incomplete"}),
                               ("anthropic", {"stop_reason": "max_tokens"}),
                               ("gemini", {"candidates": [{"finishReason": "SAFETY"}]}),
                               ("ollama", {"done": False, "message": {}})]:
            with self.subTest(wire=wire), self.assertRaises(api.SessionError):
                api.parse_turn(providers.decode(wire, response), ["Read"])

    def test_codex_container(self):
        self.policy.pop("max_tokens")
        with patch("shutil.which", return_value="docker"), patch("subprocess.run") as run:
            run.side_effect = [subprocess.CompletedProcess([], 0, json.dumps({"calls": [
                {"name": name, "args": args} for name, args in self.calls]})),
                subprocess.CompletedProcess([], 0, '{"content":"complete"}')]
            self.assertEqual(api.run("codex", "sample", self.policy, "role", "task"), "complete")
            for item in run.call_args_list:
                argv = item.args[0]
                self.assertIn("--read-only", argv)
                self.assertIn("--pull=never", argv)
                self.assertIn("--ignore-user-config", argv)
                self.assertNotIn("-v", argv)
                self.assertNotIn("--mount", argv)
                self.assertNotIn(str(self.root), str(argv))
                self.assertNotIn("codex-sample", str(argv))
                self.assertNotIn("codex-sample", item.kwargs["input"])
        with patch.dict(os.environ, SPITE_CODEX_IMAGE="floating:latest"), self.assertRaises(ValueError):
            providers.endpoint("codex", "sample")

    def test_exercise(self):
        opts = argparse.Namespace(provider="ollama-native", model="sample", max_requests=None,
                                  max_tokens=None, timeout=60)
        def synthetic(cmd, **kwargs):
            payload = json.loads(kwargs["input"])
            self.assertTrue(payload["policy"]["local_only"])
            self.assertNotIn("OPENAI_API_KEY", kwargs["env"])
            root = Path(kwargs["cwd"])
            value = (root / "spec/frozen-spec.md").read_text()
            self.assertNotIn(value, kwargs["input"])
            (root / "src/result.txt").write_text(value if correct else "wrong")
            return subprocess.CompletedProcess(cmd, 0)
        with patch("subprocess.run", side_effect=synthetic):
            for correct in (True, False):
                self.assertEqual(spite.exercise_provider(opts)[0], correct)

    def test_codex_timeout(self):
        with patch("subprocess.run") as run:
            run.side_effect = [subprocess.TimeoutExpired("docker", 1), subprocess.CompletedProcess([], 0)]
            with self.assertRaises(TimeoutError):
                providers.codex_turn({"model": "sample"}, timeout=1)
            argv = run.call_args_list[0].args[0]
            name = argv[argv.index("--name") + 1]
            self.assertRegex(name, r"^spite-codex-[0-9a-f]{32}$")
            self.assertEqual(run.call_args_list[1].args[0], ["docker", "rm", "-f", name])

    def test_profile(self):
        profile = self.root / "profile.json"
        data = {"providers": {"local": {"type": "ollama", "model": "small"},
                              "audit": {"type": "ollama-native", "model": "other"}},
                "dirty": "local", "clean": "local", "local_only": True, "roles": {"auditor": "audit"}}
        profile.write_text(json.dumps(data))
        argv = ["--root", str(self.root)]
        with patch.dict(os.environ, SPITE_MODEL="", SPITE_PROVIDER=""):
            spite.main(argv + ["demo", "demo"])
            saved = self.root / "spite-demo-dirty/spite.json"
            original = saved.read_bytes()
            cmd = argv + ["config", "demo", "--profile", str(profile)]
            spite.main(cmd + ["--preview"])
            self.assertEqual(original, saved.read_bytes())
            spite.main(cmd)
            cfg = spite.load_json(saved)
            self.assertTrue(cfg["local_only"])
            self.assertEqual(cfg["roles"]["auditor"], {"provider": "ollama-native", "model": "other"})
            self.assertNotIn("sample", saved.read_text())
            for invalid in [dict(data, local_only=False), dict(data, roles={"unknown": "local"}),
                            dict(data, clean="missing"), dict(data, token="secret"),
                            dict(data, providers={"local": {"type": "openai", "model": "m"}} , roles={})]:
                profile.write_text(json.dumps(invalid))
                with self.assertRaises(SystemExit):
                    spite.main(cmd)
                self.assertEqual(spite.load_json(saved), cfg)

    def test_chat_presets(self):
        for name, port in (("lmstudio", "1234"), ("llamacpp", "8080"), ("vllm", "8000")):
            with patch.dict(os.environ, {providers.CATALOG[name].port: port}):
                self.assertEqual(api.endpoint(name, "m")[0], f"http://127.0.0.1:{port}/v1/chat/completions")
        self.assertEqual(api.endpoint("openrouter", "provider/m"),
                         ("https://openrouter.ai/api/v1/chat/completions", "router-sample"))

    def test_local_policy(self):
        for name in providers.CATALOG:
            if name not in providers.LOCAL:
                with self.assertRaises(api.SessionError):
                    api.check_local(name, "sample")
        with patch.dict(os.environ, SPITE_VLLM_PORT="8000@elsewhere"), self.assertRaises(ValueError):
            api.endpoint("vllm", "sample")
        for model in ("../escape", "?key=token", "/model"):
            with self.assertRaises(ValueError):
                api.endpoint("gemini", model)
        for key in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "CODEX_API_KEY"):
            self.assertNotIn(key, spite.session_env(argparse.Namespace(dirty=self.root), "clean"))


if __name__ == "__main__":
    unittest.main()
