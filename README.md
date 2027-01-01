# SPITE 1.2.0

SPITE turns public documentation into an independently built project with tests and a record of how it was made.

## Start here

**[Follow the illustrated walkthrough](docs/first-run.md)** to build a habit tracker from the bundled example, run one stage at a time and verify the finished export.

[![SPITE dashboard after the first survey. The stage passed and the run paused as requested.](docs/images/metrics.png)](docs/first-run.md#4-run-one-stage)

**Stable release** [Download 1.2.0](https://github.com/neitzert/SPITE/releases/download/v1.2.0/spite.skill) and follow [manual installation](#install).

**Guided setup** From the [1.2.0 source checkout](https://github.com/neitzert/SPITE/tree/v1.2.0), run `pipx install .` or `uv tool install .` with Python 3.10 or later. Open a terminal in a new private folder, then run

```sh
spite setup
spite optimize --auto
spite demo
```

Skip optimization for hosted-only projects. The demo prints the route for every role and stops before inference. Follow the [getting started guide](skills/spite/references/start.md) to choose Eco, Balanced or Brrr, compare local models, connect a coordinating agent and run the first survey.

**[Agent access](skills/spite/references/agent.md)** Give a coordinating assistant a redacted project view, preview saved-page updates or check the latest release offline. Use the existing CLI for JSON and Markdown, or install the optional MCP server. The server defaults to read-only access. Operators can authorize one stage at a time.

[Install](#install) | [Try the demo](#try-it) | [Upgrade a workspace](#upgrade-and-recover) | [Choose a provider](skills/spite/references/providers.md)

**[Release rehearsal](skills/spite/references/assisted.md#release-rehearsal)** Test a package in a temporary skill directory, migrate a sample workspace and verify its original and updated exports offline. Rehearse upgrades from 0.8.0, 0.9.0, 1.0.0 or 1.1.0 with recovery checks at update startup and release closure.

**[Workspace migration](skills/spite/references/assisted.md#copy-a-workspace)** Preview a migration with `spite --root ORIGINAL migrate TARGET --to COPY --plan`. The original stays in place.

**[Local dashboard](skills/spite/references/assisted.md#offline-dashboard)** Run `spite dashboard TARGET --out summary.html` to see the current release, product working tree, next action, isolation checks and assisted performance. Use `--out summary.json` for the same data in scripts.

If update startup stops before saving its configuration, repeat the original update command. Version 0.6.1 blocks further processing until that approval is restored.

Version 0.6 adds [planned updates from saved pages](skills/spite/references/assisted.md#plan-a-saved-page-update). Preview a complete replacement with `spite update TARGET --from-dir PAGES --plan` before opening an update cycle. Use `spite update TARGET --recover` after an interrupted survey replacement or release closure. Added and changed checklist items require new test evidence, and the full suite must pass.

[Assisted runs and local optimization](skills/spite/references/assisted.md) covers planning, checkpoints, local performance calibration and qualification. Use `spite run TARGET --plan` to inspect routing before starting. Use `spite changes TARGET --from-dir PAGES` to compare saved inputs and `spite dashboard TARGET --out summary.html` to inspect completed stages offline. You choose the provider for each role. The local models used for qualification are optional.

**Survey · Partition · Isolate · Test · Emit**

A clean-room build pipeline for Codex, Claude Code and the terminal. It takes one software product from its public documentation to an independent open-source release, and keeps the paperwork that shows how.

The name comes from the five stages. Any other reading is your own.

## The idea

A clean-room build has two sides and a wall. One side studies a product and writes down what it does. The other side never sees the product or the notes, and builds from that written description alone. What comes out is new work that does the same job.

The hard part is the wall. SPITE runs every step through a runner that enforces it: each role works in its own session with only the tools and files that role is allowed, exactly one document crosses from one side to the other, and every step writes a record.

```mermaid
flowchart LR
  subgraph dirty["Dirty side: has seen the product"]
    direction LR
    S["Survey<br/>public pages only"] --> P["Partition<br/>a spec in new words"] --> R["Review<br/>names and wording out"]
  end
  R --> G{{"The gate<br/>one frozen, hashed spec"}}
  G --> B
  subgraph clean["Clean side: has seen only the spec"]
    direction LR
    B["Isolate<br/>build from the spec"] --> T["Test<br/>in a sealed container"] --> E["Emit<br/>release and records"]
  end
```

## What you end up with

A repository on your machine, ready for you to publish, containing:

- the product, written from the specification
- conformance tests written from the same specification by a session that could not read the code
- a licence you chose (AGPL-3.0 or Apache-2.0) and a new name with no reference to the original
- `PROVENANCE.md` and a `provenance/` folder: the list of sources with dates, the frozen specification and its hash, a hash-chained record of every step on both sides, and `verify.py`, which anyone can run to confirm the records are complete and unaltered

## 1.0 compatibility

The offline suites passed on Windows with Python 3.10 through 3.14 and on Ubuntu under WSL with Python 3.12. Fresh installs and upgrades from 0.8.0 and 0.9.0 used Python 3.12 on both hosts with Docker Desktop. The rehearsals verified each release independently with networking disabled and rejected altered evidence. Twenty additional synthetic workspaces passed migration and rollback checks on Windows.

These checks cover specific environments. Test the provider, model and sandbox you intend to use. The [isolation guide](skills/spite/references/isolation.md) explains the checks available before you start.

<details>
<summary>Earlier qualification results and isolation commands</summary>

## 0.6.0 qualification

Two independent runs of the saved-page update scenario took 181 and 194 seconds. In each, a word counter gained a new option while retaining its original behavior. All four exports passed verification and isolation checks. Three additional habits builds and five word-count builds passed. These synthetic tests used local Ollama and Docker on Windows. The 14 adapter policies were checked offline. Choose your own models and test their behavior before relying on them.

## Isolation in 0.5

Run `spite isolation check --docker` to test a clean snapshot with synthetic credentials and research markers. Run `spite isolation certify --matrix` for offline adapter checks. For an explicit live challenge, select a provider and model with `--live`.

Use `spite isolation recommend` to see suggested resource limits. Configure role network rules, measured Ollama context ceilings and residency before starting a target. Docker setup is offline by default. See [isolation settings and limitations](skills/spite/references/isolation.md#checking-isolation) before enabling network access.

After export, run `spite isolation report TARGET --out evidence.html` outside the repositories. This checks the recorded policy and compares the exported record set to the workspace. A custom sandbox, direct execution or missing historical evidence cannot pass as a Docker run.

### 0.5.0 qualification

Three fresh habits runs and five fresh word-count runs passed with local Ollama and Docker on Windows. The habits runs took 271 to 305 seconds and each used two automatic implementation repairs. Word count took 98 to 117 seconds. Each export passed independent verification and all ten workspace checks. These timings are slower than the original 0.4 series. In a separate same-day comparison, 0.5 took 248 and 97 seconds versus 240 and 108 seconds for 0.4.0. A single pair cannot establish performance parity.

The habits runs generated a median of 20,380 tokens in each series. Median decoding time rose from 86 to 149 seconds. Time outside model sessions fell from 51 to 50 seconds. Local inference speed varied across runs. All 14 adapters passed offline policy checks. Only native Ollama was live-certified.

## 0.4.0 qualification

On one local Ollama configuration, three consecutive habits runs finished in 218 to 224 seconds each. Five consecutive word-count runs took 95 to 96 seconds each, rounded to the nearest second. Each habits run used two automatic implementation repairs. All eight exports passed separate provenance verification. These results cover the bundled synthetic cases. Review real projects before publishing them.

</details>

## Install

Download [spite.skill for 1.2.0](https://github.com/neitzert/SPITE/releases/download/v1.2.0/spite.skill) or use the [tagged source](https://github.com/neitzert/SPITE/tree/v1.2.0). The skill package is a ZIP archive. Extract it to get the `spite` folder for manual installation.

**In Codex.** Copy `skills/spite` to `~/.agents/skills/spite`, start a new session and type `$spite help`. Codex coordinates the steps. Select a role provider separately.

**From the terminal or a skill host.** Run `spite providers` for the available routes. Choose Claude Code (the default), OpenAI Chat or Responses, Anthropic, Gemini, OpenRouter, Ollama, LM Studio, llama.cpp, vLLM, a compatible server or an experimental Codex CLI container. Only the chosen provider needs configuration. See [provider setup and demo commands](skills/spite/references/providers.md) for credentials, per-side settings and limitations. API roles use saved pages. Live research and scout require Claude Code.

**As a plugin.** In Claude Code:

```
/plugin marketplace add https://github.com/neitzert/SPITE.git
/plugin install spite@spite
```

Give the whole address as shown. The short form `neitzert/SPITE` is not accepted everywhere.

The command is then `/spite:spite`.

**As a plain skill.** Copy the folder `skills/spite` to `~/.claude/skills/spite` to have it in every project, or to `.claude/skills/spite` inside one project. The command is then `/spite`.

**In the Claude apps.** Run `python skills/spite/scripts/spite.py package` and upload the `spite.skill` file it writes. There SPITE can explain itself, but it cannot run: the pipeline needs a configured provider and uses git and a container runtime on your own machine.

## Upgrade and recover

Keep the previous installation and original workspace until you have verified the copy. Use the same Git line-ending settings as the original. Stop active jobs and inspect both repositories for uncommitted changes. A migration requires trusted, standalone Git repositories and a new destination. Keep both roots private.

| Situation | What to do |
| --- | --- |
| Test the upgrade first | Follow the [release rehearsal](skills/spite/references/assisted.md#release-rehearsal) with the published 0.8.0, 0.9.0, 1.0.0 or 1.1.0 archive. The rehearsal checks the archive digest before running its CLI. |
| Migrate a workspace | Run `spite --root ORIGINAL migrate TARGET --to COPY --plan`. Review the plan, repeat without `--plan`, then check `spite --root COPY status TARGET` and `spite --root COPY config TARGET --effective`. |
| Resume an interrupted assisted stage | Inspect the repositories, then run `spite --root COPY resume TARGET --recover`. Supply saved pages and tuning paths again as needed. Freeze and emit still require operator decisions. |
| Update startup stopped before configuration was saved | Repeat the original approved update command in the affected workspace. Resolve this before migrating. |
| Survey replacement or release closure stopped | Use `spite update TARGET --recover` in the affected workspace. Inspect the result before continuing. |
| Return to the original | Stop using the copy and run `spite --root ORIGINAL migrate TARGET --to COPY --check-rollback`. If it passes, select ORIGINAL. Changes made in COPY stay there. |

Migration keeps the current histories and release evidence. It leaves out remotes, other branches, tags, ignored files and session logs. Automatic pushes stay disabled. See [migration limits](skills/spite/references/assisted.md#copy-a-workspace) and [update recovery](skills/spite/references/assisted.md#recovery-and-changed-test-evidence).

### Troubleshooting failed runs

Run `spite diagnose TARGET` for the latest test failure category. Add `--model-review` for an independent read-only assessment. The diagnosis role inherits the tester's model unless explicitly configured. It can inspect tests, their report, the interface guide and frozen specification. Its answer must cite an actual requirement and report line. An assessment is advisory and cannot grant a pass. Review the evidence before requesting a fix.

Builders and testers work in separate temporary copies. Failed model sessions discard their edits. A completed tester session can still produce failing tests. Test discovery that reports zero unittest cases and failing dependency setup now block release.

### Upgrading from 0.2.0

Preview reusable JSON settings with `spite config TARGET --profile routes.json --preview`. Test a model on temporary files with `spite --provider ollama-native --model MODEL doctor --exercise`.

Run `spite config TARGET --effective` to see where each role sends its inputs. To change only the auditor, run `spite config TARGET --role auditor --provider ollama --model MODEL`. Restore the side default with `spite config TARGET --role auditor --reset-role`. For local Ollama sessions, use `spite config TARGET --local-only` after selecting installed models for all roles.

A changed spec or update delta now needs a fresh review. Rerun review for pending updates reviewed under 0.2.0, which did not record the delta. Existing release evidence stays in place. The runner excludes it from later clean-side roles and sandboxed tests.

## What you need

| | |
|---|---|
| Role provider | Claude Code 2.1.259 or later, or a supported API with function calling |
| Python | 3.10 or later |
| git | with your name and email set |
| Docker | or another sandbox, for running the tests of what gets built |

`python skills/spite/scripts/spite.py doctor` checks all of this and says how to fix what is missing. Where a command on this page says `python`, use `python3` on Linux and macOS.

## Try it

```
/spite:spite help
/spite:spite run the demo
```

The demo takes a made-up product through the whole process. It needs about 20 minutes and, depending on the model, from a few dollars to around twenty of model usage, and touches nothing real. A second made-up release is included for trying an update. From a terminal the command is `python skills/spite/scripts/spite.py demo demo`: the last word is the name the made-up target goes by in your workspace.

[`skills/spite/HELP.md`](skills/spite/HELP.md) is the guide for people: what you can ask for, what you will be asked, and what it costs.

## The steps

| Step | What happens | Your part |
|---|---|---|
| **Gate** | The product is checked against four tests: its value is in its code, it can be built in under four weeks, nothing open-source already does the job, and someone pays for it today. | You answer them. |
| **Terms** | The product's terms of use are read before any other page. | You decide how its pages may be read: directly, only from copies you saved, or not at all. |
| **Survey** | Public pages only, each logged with its address and date. | |
| **Partition** | The notes become a specification in new words. A reviewer strips names, wording and anything else that belongs to the original. A second reader hunts for what the reviewer missed. | You approve any identifier that has to keep the original's name for compatibility. |
| **Freeze** | A reader who has seen nothing but the specification is asked which product it describes. If it can tell, the specification goes back. Then it is frozen and hashed. | You read it first. |
| **Isolate** | The product is built in sessions with no web access, no ability to run commands, and no view of the research. Questions go back in writing and are answered in writing. | |
| **Test** | Tests are written from the specification and run in a container with no network. Every core requirement must have a passing test. The result is scanned for anything that came from the research. | You rule on anything the scan flags. |
| **Emit** | Licence, README and the provenance bundle are prepared locally. | You choose the name and licence, and you publish. |

Two more commands sit outside that line. `scout` sifts a list of candidate products against the gate using search results alone, opening none of their pages. `update` brings a released clone up to date by the difference: the specification keeps its requirement numbers, a delta crosses the gate, and only what changed is rebuilt.

## What keeps the wall up

- **Separate sessions with nothing shared.** Each role starts fresh, without your settings, memory, plugins or connectors.
- **A guard that refuses by default.** A tool the role was not given is refused, and file access outside the role's own folders is refused. If the guard itself fails, it refuses.
- **One document crosses.** The frozen specification, checked against its hash on every clean-side action. Reviewed answers to the builders' questions cross under the same checks.
- **No code runs outside a sandbox.** Build sessions cannot execute anything. Their tests run in a container that holds only the product, read-only, with no network.
- **Checks before the gate.** Names, source addresses, copied runs of words, unapproved identifiers and open questions all stop a specification from crossing.
- **A scan after it.** The product is searched for the original's names, addresses, wording and identifiers that never crossed.
- **Records that cannot be quietly edited.** Each record carries the hash of the one before it, and the two sides pin each other where they meet.

[`skills/spite/references/isolation.md`](skills/spite/references/isolation.md) has the detail: what was verified, how, and where each of these ends.

## What it will not do

SPITE reads public material only. It does not use leaked or decompiled code, anything behind a login it has not been cleared for, or anything received in confidence. It puts a product's terms of use in front of you before reading a single page of it. It never names the original in what it ships. It never publishes for you.

Those limits are the point. A clone made by cutting them is not a clean-room build, and the records would say so.

## What it does not give you

- **Proof of what the builders already knew.** SPITE controls what a build session can read while it works. A model may have seen a product's public pages before, and no process can certify otherwise. The blind-reader check narrows this and does not close it.
- **A legal opinion.** You get a record of process. Before releasing a clone of a real company's product, have a lawyer read it.
- **A business.** It reproduces what the code does. The data, the customers and the services around a product are not in its documentation.

## Where it has been run

| System | What was run |
|---|---|
| Windows 11, Git for Windows, Python 3.12, Docker Desktop | Whole runs of the demo, an update of it, and both self-tests. SPITE was built here. |
| Ubuntu 24.04, Python 3.12, Docker 29 | A whole run of the demo from a fresh copy of this repository, start to verified release, and both self-tests. |

macOS has not been tried. If you run it there and something breaks, `doctor` and the self-tests below are the place to start.

## Working on SPITE

The self-tests below need no model sessions. Set `SPITE_TEST_DOCKER=1` for the isolation, roadmap and API suites to exercise Docker and run an initial release and an update with scripted responses, Docker and provenance verification. Each gate has a planted failure it must catch.

```
python -I skills/spite/scripts/selftest_guard.py skills/spite/scripts/spite_guard.py
python -I skills/spite/scripts/selftest_runner.py
python -I skills/spite/scripts/selftest_api.py
python -I skills/spite/scripts/selftest_providers.py
python -I skills/spite/scripts/selftest_run.py
python -I skills/spite/scripts/selftest_roadmap.py
python -I skills/spite/scripts/selftest_isolation.py
```

`claude plugin validate .` checks the plugin and marketplace files.

### Live benchmarks

Use `--stop-after partition` to pause after drafting. To continue, replace `--out FOLDER` with `--resume RUN_DIRECTORY` and repeat the original model, provider, case and ordered role assignments. Use only a trusted benchmark directory. Resuming retries the first incomplete stage. It never restores a model's conversation. The local report preserves earlier attempts, timings and per-session usage. Missing token counts appear as null. Keep reports private.


For small first releases, use `spite review TARGET --direct-review` or add `--direct-review` to benchmark.py. The runner reads the evidence through the guard, asks for a complete specification and private notes, then runs the crossing checks and a separate audit. Both roles need API workers. Each evidence bundle is limited to 32,000 JSON characters. Use ordinary review for larger inputs or updates.

Review allows one automatic correction by default. Pass `--corrections 2` to review or benchmark.py to allow a second tool-free edit only when the first localized edit reduced the finding count and all remaining issues can be localized. For copied text, marks and source URLs, SPITE sends the affected lines to the reviewer with file tools disabled. The runner validates the replacements and checks the full spec and any update delta before a fresh audit. Broader issues use a full review. Open decisions and failed sessions stop the run. Each extra model session has its own limits and may incur charges. Use `spite review TARGET --corrections 0` for a single round.

The `review_rounds` section of each benchmark report records the number of targeted passages, remaining failures, session problems and audit result for each attempt. A zero passage count indicates a full review.

Run the same synthetic task with different models. Replace the model names with installed, tool-capable models. Use Git and Docker with the Python test image available.

```sh
python -I skills/spite/scripts/benchmark.py --out work/bench --case words --model MODEL
python -I skills/spite/scripts/benchmark.py --out work/bench --case habits --model MODEL --role auditor OTHER_MODEL
```

Each invocation creates a new private workspace and runs until a gate fails or the local release passes provenance verification. The `words` case uses a short word-count manual. The `habits` case uses the bundled habit tracker. The runner skips registry name checks and never publishes. Compare the last passing stage and elapsed seconds in each `benchmark.json`. A pass covers the pipeline and model-generated tests. It does not independently establish product correctness.

The default is local-only Ollama. To use a configured alternative, explicitly pass `--provider NAME` from the provider list. These choices may send inputs externally and incur charges. The benchmark ignores global model and provider environment overrides. Repeat `--role ROLE MODEL` for different roles. The default limits are 600 seconds per session and 24 requests per API session. Adjust with `--timeout` and `--max-requests`. See [provider setup](skills/spite/references/providers.md).

## Licence

Apache-2.0. See [`LICENSE`](LICENSE).

The licence texts under `skills/spite/assets/licenses/` are there because releases made with SPITE carry one of them. They are not additional licences on SPITE itself.
