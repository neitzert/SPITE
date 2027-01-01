# Agent access

A coordinating agent can read one trusted local product workspace through the CLI or an optional MCP stdio server. Existing workers still run in their restricted sessions. Never connect this server to a research, builder, tester or other restricted worker.

## Start with the CLI

Use Python 3.10 or later for the CLI. Replace `/work`, `sample`, `home` and the pages path with your local root, real target, neutral display alias and dedicated saved pages directory. Run from the skill folder. On Windows use the appropriate Python executable. The equivalent launcher starts with `spite agent`.

```sh
python -IB scripts/spite.py agent --root /work --target sample --project home view status
python -IB scripts/spite.py agent --root /work --target sample --project home view handoff --markdown
python -IB scripts/spite.py agent --root /work --target sample --project home --pages /inputs/pages view update_preview
python -IB scripts/spite.py agent --root /work --target sample --project home prompts
```

The operator chooses the project when launching the process. Use a separate process and separate OS permissions for each trust boundary. Both repositories must be standalone directories directly under the workspace root with ordinary files. Linked files, split product roots and scout projects are unsupported here. Use the existing CLI for those workflows. Supply `--pages` only for an approved directory outside both repositories and controller state.

## What an agent can see

The default output is JSON with schema `spite-agent-1`, project alias, view name and Unix observation time. Add `--markdown` after the view name for a human-readable snapshot. Recheck before acting. A saved report cannot authorize work.

| View | Contents |
| --- | --- |
| status | Controller state, next stage or decision, update flag and release count |
| plan | Status plus saved-input availability and the manual checkpoints |
| readiness | Saved route and Docker configuration, CLI availability, overrides and unconfigured model count |
| coverage | Last recorded test result, synthetic probe result and available counts of missing evidence |
| releases | Release count, latest emit result and latest record digest |
| update_preview | Counts of saved pages added, changed and removed with baseline and input digests. Requires a closed release and an approved pages directory. |
| verify | Check the current export offline against the workspace and installed verifier. The CLI returns zero for a consistent closed release, two for unknown, failed or open updates, and nonzero for unavailable evidence. |
| handoff | CLI summary of status, coverage and verification |

Use `--probe-local` before `view readiness` or `serve` to allow a loopback Ollama check and an estimate of GPU memory pressure. No model is loaded. Unknown capacity does not establish that a model will fit. The default makes no inference or provider requests. Coverage is historical. A recorded pass alone cannot establish that the current tree is ready for publication.

Reports omit raw paths, model names, research, prompts and credentials. Aliases, counts and digests can still be sensitive. A hosted client can transmit tool results to its provider. Keep the host, role routes and data destinations local when privacy requires it. Never send private reports to a shared destination without reviewing them.

## Optional MCP server

Install the SDK in a separate environment. The base CLI has no MCP dependency. Python 3.12 with MCP 1.30 is the reference configuration.

```sh
python -m venv .venv
.venv/bin/python -m pip install "mcp>=1.30,<2"
```

On Windows use `.venv\Scripts\python.exe`. Configure a stdio client to launch that interpreter with absolute paths. For clients that use an `mcpServers` object, adapt this example.

```json
{
  "mcpServers": {
    "spite-home": {
      "command": "/tools/.venv/bin/python",
      "args": ["-IB", "/tools/spite/scripts/spite.py", "agent", "--root", "/work", "--target", "sample", "--project", "home", "--pages", "/inputs/pages", "serve"]
    }
  }
}
```

The server has no listening port. Read `spite://projects`, `spite://capabilities` and `spite://projects/home/status`. Replace the last segment with any individual view above except handoff. Tools-only clients can call `spite_status`, `spite_plan`, `spite_readiness`, `spite_coverage`, `spite_releases`, `spite_update_preview` and `spite_verify` without arguments. Decode the returned JSON. Treat error, unknown, missing and stale evidence as unresolved.

User-invoked prompts are `plan_replacement`, `check_portability`, `resume_safely` and `prepare_handoff`. For example, identify the public behaviors a home media catalog needs or propose an office import rehearsal with fictional rows. Do not feed real customer records, passwords or original research into a coordinator.

## Single-stage jobs

Use a dedicated trusted operator client. Append `--operator` after `serve` only if you intend to expose job operations. This is a local capability boundary. An agent with independent shell or file access as the approver can bypass it. Keep the approval terminal and workspace out of an untrusted client's reach. Avoid logging tickets or pasting them into shared chats.

1. In your own terminal, inspect `spite --root /work config sample --effective`, the pages, workspace and `view plan`. Check where any inference requests will go. Review costs and allowed destinations. Agent jobs require saved survey mode, clean repositories and no automatic pushes, fallbacks or provider/model overrides. Use the normal CLI for custom tuning profiles or recovery.
2. Approve only the exact next stage in the trusted terminal. Use identical launch settings, pages and environment in the server and approval terminal.

```sh
python -IB scripts/spite.py agent --root /work --target sample --project home --pages /inputs/pages approve run survey --seconds 600
```

3. Give the trusted client the returned ticket as `job_id` for `spite_run`. Poll `spite_job_status` with that ID. A duplicate request returns the current job. A new approval supersedes an unclaimed ticket. Approval expires in ten minutes. Changes to inputs, routes, tracked revisions or workspace contents invalidate it. Each job advances at most one stage, with a session timeout in seconds. A timeout is not a billing cap.
4. To continue a paused run, inspect the new plan, approve `resume partition` or the displayed stage, and use `spite_resume` with the new ID. Allowed stages are survey, partition, review, build and test. Gate, terms, QA, freeze, recovery, release and publication remain with the operator.
5. Use `spite_pause` or `spite_cancel` with the current ID. In-flight work may finish before a request takes effect. Cancellation does not undo committed changes. After disconnect, reconnect to the same project and check the job before trying again.
6. If a worker has exited without closing its job, inspect both repositories and the controller. After confirming the worker stopped, use the same local arguments followed by `reconcile` to mark an abandoned job interrupted. An active controller lock blocks reconciliation. Follow the [recovery guide](assisted.md#restoring-a-workspace) before approving more work.

## Home and office recipes

- Home server. Schedule the read-only `view update_preview` command with an existing scheduler and a local folder of approved saved pages. Compare the returned counts and digest before authorizing an update.
- CI. Run `view verify` on an isolated local workspace and honor its exit code. For a detached export, run the trusted `spite verify PROVENANCE_FOLDER` instead. Keep reports outside the workspaces. The verifier checks consistency, not authorship.
- Team handoff. Save `view handoff --markdown` outside the repositories. Review the snapshot before sharing it. A team deployment needs its own user isolation and delivery policy.
- Optional repository instruction. “Use spite_status and spite_plan first. Report missing evidence. Ask the operator before running a stage. Never grant approval, read private source material or publish.” Add only to a coordinating agent's instructions.

Run `python -IB scripts/selftest_agent.py` with Git available. Set `SPITE_TEST_MCP=1` in the environment with the optional SDK to test the protocol and local scripted worker too.
