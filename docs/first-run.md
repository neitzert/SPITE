# How to use SPITE

Build a small habit tracker from the public help pages of **Pebblecount**, a fictional service bundled with SPITE. You can preview the whole plan without running a model. Then you can try one stage, inspect the results and decide whether to continue.

Here's what one completed build produced. The user added a reading habit, checked it off and got a streak of one day.

![The generated tracker creates habit h1, records a check-in and reports a streak of 1.](images/product.png)

The screenshots come from SPITE 1.2.0 demo runs. The terminal views show selected command output. The dashboard views show the actual offline HTML reports. Your model, timings and generated program may differ.

[Install](#1-install-the-command) · [Choose a provider](#2-choose-where-the-work-runs) · [Preview](#3-preview-the-demo) · [Run one stage](#4-run-one-stage) · [Finish](#5-build-and-test) · [Verify](#6-verify-the-export) · [Troubleshoot](#if-you-get-stuck)

## 1. Install the command

You need Python 3.10 or later, Git with a configured name and email, and a model that supports tool calls. Start Docker before testing the generated product. The example uses local Ollama. A hosted provider works too.

Download the [1.2.0 wheel](https://github.com/neitzert/SPITE/releases/download/v1.2.0/spite_cli-1.2.0-py3-none-any.whl). Open a terminal in the download folder and run the following with [pipx](https://pipx.pypa.io/).

```sh
pipx install ./spite_cli-1.2.0-py3-none-any.whl
spite --help
```

If you want to connect an MCP client, use `pipx install "./spite_cli-1.2.0-py3-none-any.whl[mcp]"` **instead** of the first command. Already using the ZIP or a source checkout? See [other installation options](../skills/spite/references/start.md#install-from-a-trusted-checkout).

Move to a private location outside a Git repository. Create a fresh folder and stay in it for the rest of the walkthrough.

```sh
mkdir spite-lab
cd spite-lab
spite setup --inspect
```

Look for `git_identity`, `docker` and your available models. The inventory reads local information without writing a profile or starting inference. Keep its output private.

## 2. Choose where the work runs

Run `spite setup` **once**. Pick a mode when prompted.

| Mode | Research and specification | Building and testing | What to have ready |
| --- | --- | --- | --- |
| Local | Ollama | Ollama | An exact model name from `ollama list` |
| Hosted | Selected provider | Selected provider | A [configured provider](../skills/spite/references/providers.md) and model ID |
| Hybrid | Ollama | Hosted provider | Both, plus permission to send the spec and product inputs to that provider |

Choose **Balanced** for a first local run. Keep credentials in the provider's environment variables. Never paste an API key into a model prompt or profile. If you request an MCP example, setup writes `.spite-setup/mcp.json` for you to review after creating the demo.

**Local or hybrid** users can now measure the selected Ollama model. This sends synthetic prompts to the local server and can load or evict cached models. Hosted-only users can go straight to step 3.

```sh
spite optimize --auto
```

Look for a successful guarded read and write. That checks whether the model can use SPITE's file tools. To compare speeds later, see [Eco, Balanced and Brrr](../skills/spite/references/start.md#tune-your-machine). Recommendations never change your active routes automatically.

## 3. Preview the demo

```sh
spite demo
```

SPITE creates two local Git repositories. The **dirty side** (`spite-demo-dirty`) holds the research and draft specification. The **clean side** (`spite-tally`) holds the product and tests. The builder receives the approved specification. Keep the original sources on the research side.

![The demo plan lists the provider and model for each role, identifies operator decisions and ends with Next survey.](images/plan.png)

Read the destination on each line. If you selected local mode, check for Ollama on a loopback address. Stop if anything would go somewhere unexpected. The preview creates files but makes no inference requests.

## 4. Run one stage

**Copy the last command printed by `spite demo` in your own terminal.** It contains the absolute path to the bundled pages on your machine, plus tuning options if calibration passed. Keep `--max-steps 1`. This is the first demo step that sends pages to a model and may incur provider charges.

When you see `completed survey` followed by `paused step limit`, the first stage worked. Inspect the result.

```sh
spite status demo
spite metrics demo
spite dashboard demo --out survey.html
```

Open `survey.html` in a browser. It works offline. **Run partition** means SPITE is ready to turn the observations into requirements. A score of **2/10** here means eight checks still lack passing evidence at this early stage.

![After the survey, the dashboard shows No Release Yet, Run partition, a clean product tree and 2 of 10 checks.](images/survey.png)

Scroll down to **Stage history**. This survey passed in 13.94 seconds with zero failed stages. Decode rate measures model generation speed. The total time also includes loading and other work. An unknown cost means the provider supplied no complete cost figure.

![The paused run has one passed survey, eight requests, 1,436 output tokens and no failed stages.](images/metrics.png)

**You can stop here.** Keep both repositories and the hidden state folders together. To pick up later, reopen this workspace and preview the next step.

<details>
<summary>Ask a coordinating agent what happened</summary>

If you installed the MCP extra, review the generated client example against the [agent guide](../skills/spite/references/agent.md). Connect it to a trusted coordinator, then try this request.

> Use spite_status and spite_plan. Which step finished, what happens next, and what still needs my approval? Do not run any stages.

Without MCP, you can get the same status in your terminal.

```sh
spite agent --root . --target demo --project home view status --markdown
```

Keep the connection away from restricted workers. A hosted assistant may send the information it reads outside your computer.

</details>

## 5. Build and test

```sh
spite resume demo --plan
```

If the plan looks right, run `spite resume demo`. This can start multiple model sessions. Use `spite resume demo --max-steps 1` instead to keep stepping through individually.

| When SPITE stops | What to do |
| --- | --- |
| Review or questions | Inspect `spite status demo`. Read the findings and use `spite qa demo` for open questions. |
| Ready to freeze | Read `spite-demo-dirty/spec/reviewed-spec.md`. Check the expected behavior and remove any ambiguity through review. Only when satisfied, run `spite freeze demo`. |
| Specification frozen | Start Docker and run `spite resume demo` to build and test. |
| A test fails | Run `spite diagnose demo`. Compare the failing test with the frozen requirement before deciding what needs repair. |
| Ready to emit | Review the product, dependencies, release name and license. Use `spite emit demo --help` to see the choices. |

For a local demo, the following example chooses the name Tallymark and the Apache-2.0 license. Use it only after the current build has passed its tests. The normal name check sends the proposed name to public package registries, even with local inference.

```sh
spite emit demo --name Tallymark --license Apache-2.0
```

Emission prepares a local export. Publication is a separate decision. Read the generated product's README before trying it, and run unfamiliar code in an isolated sandbox. The tracker pictured above ran in a disposable container with networking disabled.

## 6. Verify the export

```sh
spite verify spite-tally/provenance
spite dashboard demo --out release.html
```

Look for **RESULT: consistent**. The verifier checks links between records, the frozen specification and test evidence. A consistent record cannot establish that the original observations were correct.

![The verifier checks both record chains and the frozen specification and returns RESULT: consistent.](images/verify.png)

Open `release.html`. This completed run passed all ten evidence checks. If any row says **Check**, investigate it before sharing the export. Dashboard files are snapshots. Generate a new one after changes.

![Release 1 has a clean working tree, all ten evidence checks passing and a reminder to review before publishing.](images/release.png)

## If you get stuck

| Symptom | Next check |
| --- | --- |
| The shell cannot find `spite` | Run `pipx ensurepath`, reopen the terminal and try `spite --help`. |
| No local model appears | Run `ollama list`. Check that Ollama is running and SPITE uses the same port. |
| The demo already exists | Run `spite status demo`. If you already started an assisted run, use `spite resume demo --plan`. Use a new folder for a fresh demo. |
| A run was interrupted | Check both repositories and confirm the worker stopped. Follow [recovery instructions](../skills/spite/references/assisted.md#interruption-and-limits) before resuming. |
| Docker is unavailable | Run `docker info` and start the engine before testing. |

## Use your own project

Start in a different private workspace. Choose a narrow behavior you can test with fictional data, such as exporting a list and importing it again. Collect only documentation you have permission to use in a dedicated folder outside both repositories.

1. Run `spite setup` to select providers. Use `spite init --help` to choose a target slug and a neutral product codename. For example, `spite init catalog --codename cedar` creates the two repositories.
2. Preview the setup routes with `spite config catalog --profile .spite-setup/routes.json --preview`. If correct, repeat without `--preview` to apply them.
3. Use `spite gate --help` to prepare your assessment for `spite gate catalog`. Explain what value comes from the code, how many weeks the build would take, what open-source alternatives exist and who pays for the product. The gate requires all four answers and an estimate under four weeks.
4. Read the applicable terms. Use `spite terms --help` to record your decision and reasoning for `catalog`. Stop if you lack permission. The demo's approvals apply only to its fictional pages.
5. If saved pages are approved, use `spite run catalog --from-dir PATH_TO_PAGES --plan`, replacing the path with your dedicated folder. Review the routes and scope before running a stage.

See the [full process](../skills/spite/references/process.md), [isolation guide](../skills/spite/references/isolation.md) and [agent setup](../skills/spite/references/agent.md) for more detail.
