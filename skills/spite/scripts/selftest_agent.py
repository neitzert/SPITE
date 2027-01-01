"""Offline agent regression suite. SPITE_TEST_MCP=1 also exercises the optional SDK."""
import argparse
import asyncio
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import spite_agent as agent
from selftest_api import Handler, HTTPServer, call


class AgentTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="agent example ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.pages = self.root / "pages"
        self.pages.mkdir()
        (self.pages / "input.md").write_text("Count supplied arguments. PRIVATE_MARKER")
        server = self.http = HTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        server.calls, server.requests = [], []
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(server.shutdown)
        env = patch.dict(os.environ, SPITE_PROVIDER="", SPITE_MODEL="", SPITE_API_KEY="PRIVATE_MARKER",
                         SPITE_BASE_URL=f"http://127.0.0.1:{server.server_port}/v1", NO_PROXY="127.0.0.1",
                         GIT_AUTHOR_NAME="Fixture", GIT_COMMITTER_NAME="Fixture",
                         GIT_AUTHOR_EMAIL="test@example.invalid", GIT_COMMITTER_EMAIL="test@example.invalid")
        env.start()
        self.addCleanup(env.stop)
        with contextlib.redirect_stdout(io.StringIO()):
            agent.spite.main(["--root", str(self.root), "--provider", "compatible", "--model",
                              "PRIVATE_MARKER", "demo", "sample"])
        self.args = argparse.Namespace(target="sample", root=self.root, pages=self.pages,
                                       project="home", operator=True)
        self.project = agent.Project(self.args)
        self.cli = [str(HERE / "spite.py"), "agent", "--root", str(self.root), "--target",
                    "sample", "--project", "home", "--pages", str(self.pages)]

    def ticket(self):
        return self.project.approve("run", "survey", 60)["ticket"]

    def test_views_are_private_and_read_only(self):
        def files():
            return {p.relative_to(self.root): (p.stat().st_mtime_ns, p.read_bytes())
                    for p in self.root.rglob("*") if p.is_file()}
        before = files()
        for name in agent.VIEWS:
            if name == "update_preview":
                with self.assertRaises(ValueError):
                    self.project.view(name)
                continue
            data = self.project.view(name)
            for marker in ("PRIVATE_MARKER", "input.md", "Pebblecount", self.root.name):
                self.assertNotIn(marker, agent.render(data))
        self.assertEqual(self.project.view("verify")["verdict"], "unknown")
        self.assertEqual(self.project.view("plan")["next_stage"], "survey")
        self.assertEqual(files(), before)
        self.assertFalse(self.http.requests)
        run = subprocess.run([sys.executable, "-IB", *self.cli, "view", "verify"], capture_output=True)
        self.assertEqual(run.returncode, 2)
        self.assertEqual(json.loads(run.stdout)["verdict"], "unknown")

    def test_reject_cross_project_and_changed_inputs(self):
        ticket = self.ticket()
        self.args.project = "another"
        with self.assertRaises(ValueError):
            agent.Project(self.args).job("run", ticket)
        (self.pages / "input.md").write_text("changed")
        with self.assertRaises(ValueError):
            self.project.job("run", ticket)
        with self.assertRaises(ValueError):
            self.project.job("run", "../elsewhere")
        self.assertFalse(self.http.requests)

    def test_expiry_route_budget_and_read_only(self):
        for stage, seconds in (("freeze", 60), ("build", 60), ("survey", 0), ("survey", 3601)):
            with self.assertRaises(ValueError):
                self.project.approve("run", stage, seconds)
        ticket = self.ticket()
        with patch("time.time", return_value=time.time() + 601), self.assertRaises(ValueError):
            self.project.job("run", ticket)
        with patch.dict(os.environ, SPITE_BASE_URL="http://127.0.0.1:12345/v1"), self.assertRaises(ValueError):
            self.project.job("run", ticket)
        self.args.operator = False
        with self.assertRaises(ValueError):
            agent.Project(self.args).job("run", ticket)

    def test_queue_and_replay(self):
        ticket = self.ticket()
        with patch.object(self.project, "launch") as launch:
            for _ in range(2):
                self.assertEqual(self.project.job("run", ticket)["status"], "queued")
            launch.assert_called_once()
            self.args.project = "another"
            with self.assertRaises(ValueError):
                agent.Project(self.args).job("job_status", ticket)
            self.args.project = "home"
            self.assertEqual(self.project.job("pause", ticket)["status"], "pause_requested")
            self.assertEqual(self.project.job("cancel", ticket)["status"], "cancel_requested")
            self.project.worker(ticket)
            self.assertEqual(self.project.job("run", ticket)["status"], "cancelled")
            second = self.ticket()
            self.project.job("run", second)
            self.assertEqual(self.project.reconcile()["status"], "interrupted")
            with self.assertRaises(ValueError):
                self.project.worker(second)
        self.assertFalse(self.http.requests)

    def survey(self):
        notes = ("An operator can submit any sequence of tokens. The result indicates how many were supplied. "
                 "The order does not affect the outcome. Repeated inputs are each treated as distinct entries. "
                 "An empty invocation should yield zero. The result is displayed on standard output and includes "
                 "a final line break. No persistent state is needed.")
        self.http.calls = [
            call("Read", "survey/raw/input.md"),
            call("Write", "survey/observations.md", content=notes),
            call("Write", "survey/sources.csv",
                 content="id,url,title,accessed,kind,access\nS1,https://example.test,Help,2026-01-01,docs,public\n")]

    def test_single_stage_worker(self):
        self.survey()
        ticket = self.ticket()
        with patch.object(self.project, "launch"):
            self.project.job("run", ticket)
        self.project.worker(ticket)
        self.assertEqual(self.project.job("job_status", ticket)["status"], "completed")
        self.assertEqual(self.project.view("plan")["next_stage"], "partition")
        self.assertEqual(self.project.job("run", ticket)["status"], "completed")
        resume = self.project.approve("resume", "partition", 60)["ticket"]
        self.assertEqual(len(agent.read(self.project.ctx.state / "run.json")["events"]), 1)
        self.http.calls = [call("Read", "survey/observations.md"),
                           call("Write", "spec/draft-spec.md", content="# Spec\nReturn a count.\n")]
        with patch.object(self.project, "launch"):
            self.project.job("resume", resume)
        self.project.worker(resume)
        self.assertEqual(self.project.job("job_status", resume)["status"], "completed")
        self.assertEqual(self.project.view("plan")["next_stage"], "review")

    def test_read_only_server_after_controller_change(self):
        ticket = self.ticket()
        self.assertFalse(self.http.requests)
        config = self.project.ctx.dirty / "spite.json"
        value = agent.read(config)
        value["auto_push"] = True
        agent.atomic(config, value)
        with self.assertRaises(ValueError):
            self.project.job("run", ticket)
        with self.assertRaises(ValueError):
            self.ticket()

    def test_request_at_stage_boundary(self):
        ticket = self.ticket()
        self.survey()
        with patch.object(self.project, "launch"):
            self.project.job("run", ticket)
        original = Handler.do_POST
        calls = []

        def interrupt(handler):
            if not calls:
                calls.append(self.project.job("cancel", ticket)["status"])
            original(handler)

        with patch.object(Handler, "do_POST", interrupt):
            self.project.worker(ticket)
        self.assertEqual(calls, ["cancel_requested"])
        self.assertEqual(self.project.job("job_status", ticket)["status"], "cancelled")
        self.assertEqual(self.project.view("status")["state"], "cancelled")
        with self.assertRaises(ValueError):
            self.project.approve("resume", "partition", 60)

    def test_interrupted_and_untrusted_state(self):
        state = self.project.ctx.state
        state.mkdir(exist_ok=True, parents=True)
        for status in ("running", "PRIVATE_MARKER"):
            agent.atomic(state / "run.json", dict(schema=1, status=status))
            if status == "running":
                self.assertIsNone(self.project.view("plan")["next_stage"])
            else:
                with self.assertRaises(ValueError):
                    self.project.view("status")
            with self.assertRaises(ValueError):
                self.ticket()

    def test_approval_is_rechecked_before_start(self):
        ticket = self.ticket()
        with patch.object(self.project, "launch"):
            self.project.job("run", ticket)
            with self.assertRaises(ValueError):
                self.project.job("resume", ticket)
            (self.pages / "input.md").write_text("different")
            with self.assertRaises(ValueError):
                self.project.worker(ticket)
        self.assertFalse(self.http.requests)
        self.assertEqual(self.project.job("job_status", ticket)["status"], "failed")

    def test_lock_and_paused_queue(self):
        ticket = self.ticket()
        with patch.object(self.project, "launch"):
            self.project.job("run", ticket)
            another = self.ticket()
            with self.assertRaises(ValueError):
                self.project.job("run", another)
            self.project.job("pause", ticket)
            self.project.worker(ticket)
            self.assertEqual(self.project.job("job_status", ticket)["status"], "paused")
            self.assertFalse(self.http.requests)
            self.project.job("run", another)
            with agent.controller.lock(self.root / ".spite/assisted.lock"), self.assertRaises(SystemExit):
                self.project.worker(another)
            self.assertEqual(self.project.job("job_status", another)["status"], "failed")

    def test_local_probe_is_opt_in(self):
        with patch.object(agent, "probe", return_value={"runtime": "unavailable"}) as probe:
            self.project.view("readiness")
            probe.assert_not_called()
            self.args.probe_local = True
            self.assertEqual(self.project.view("readiness")["runtime"], "unavailable")

    def test_unsafe_registry(self):
        for alias in ("../sample", "a/b", "one?secret"):
            self.args.project = alias
            with self.assertRaises(ValueError):
                agent.Project(self.args)
        self.args.project = "home"
        self.args.pages = self.project.ctx.dirty
        with self.assertRaises(ValueError):
            agent.Project(self.args)

    @unittest.skipUnless(os.getenv("SPITE_TEST_MCP") == "1", "optional MCP SDK")
    def test_protocol(self):
        asyncio.run(asyncio.wait_for(self.client(), timeout=60))

    async def client(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        for operator in (False, True, True):
            params = StdioServerParameters(command=sys.executable, env=dict(os.environ),
                         args=["-IB", *self.cli, "serve"] + (["--operator"] if operator else []))
            async with stdio_client(params) as streams, ClientSession(*streams) as client:
                await client.initialize()
                names = {t.name for t in (await client.list_tools()).tools}
                self.assertEqual(names, {"spite_" + n for n in agent.VIEWS + (agent.ACTIONS if operator else ())})
                self.assertEqual(len((await client.list_prompts()).prompts), 4)
                self.assertTrue((await client.get_prompt("resume_safely")).messages)
                self.assertEqual(len((await client.list_resources()).resources), len(agent.VIEWS) + 2)
                from mcp.shared.exceptions import McpError
                with self.assertRaises(McpError):
                    await client.read_resource("spite://projects/other/status")
                resource = await client.read_resource("spite://projects/home/status")
                next_stage = "partition" if self.http.requests else "survey"
                self.assertEqual(json.loads(resource.contents[0].text)["next_stage"], next_stage)
                async def invoke(name, **args):
                    reply = await client.call_tool("spite_" + name, args)
                    self.assertFalse(reply.isError)
                    self.assertNotIn("PRIVATE_MARKER", reply.content[0].text)
                    body = json.loads(reply.content[0].text)
                    self.assertEqual(reply.structuredContent, body)
                    return body
                self.assertEqual((await invoke("status"))["next_stage"], next_stage)
                if not operator:
                    denied = await client.call_tool("spite_run", {"job_id": "0"*32})
                    self.assertTrue(denied.isError)
                if operator:
                    self.assertFalse((await invoke("run", job_id="bad"))["ok"])
                    if not self.http.requests:
                        self.survey()
                        ticket = self.ticket()
                        await invoke("run", job_id=ticket)
                        await invoke("run", job_id=ticket)
                    else:
                        self.assertEqual((await invoke("job_status", job_id=ticket))["status"], "completed")
                        continue
                    for _ in range(100):
                        job = await invoke("job_status", job_id=ticket)
                        if job["status"] not in ("queued", "running"):
                            break
                        await asyncio.sleep(.2)
                    self.assertEqual(job["status"], "completed")
                    self.assertEqual((await invoke("plan"))["next_stage"], "partition")


if __name__ == "__main__":
    unittest.main()
