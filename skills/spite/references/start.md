# Start with SPITE

SPITE turns public documentation into an independently built and tested project. Try the fictional habit tracker first. The initial preview creates two local repositories and shows which model would do each job. It makes no inference requests.

## Install from a trusted checkout

Use Python 3.10 or later, Git with a configured identity, and Docker for product tests. In the directory containing pyproject.toml run one of these commands.

```sh
pipx install .
# Or use an isolated uv tool environment
uv tool install .
```

If you want the optional MCP integration, install with `pipx install ".[mcp]"` instead. Use `spite --help` to check your PATH. For an offline install with an existing wheel, use `pipx install ./PATH_TO_WHEEL.whl`. Base SPITE requires no third-party runtime packages. Building from source needs setuptools. Avoid installing an unverified package by name.

**Using the ZIP instead** Extract the downloaded skill with `python -m zipfile -e spite.skill .`. Replace every leading `spite` in the examples with `python -IB /absolute/path/to/spite/scripts/spite.py`. Use python3 if needed. No PATH change is required.

## Your first project

Open a terminal in a **new private folder outside any repository**. Keep the same folder for each command. Alternatively put `--root PATH` before each subcommand. Keep .spite-setup private. It contains local inventory, model IDs and possibly absolute paths.

```sh
spite setup --inspect
spite setup
spite optimize --auto
spite demo
```

1. Inspect shows system memory, CPU count, available NVIDIA memory where detectable, command availability, Git identity status, Docker connectivity, local model names and which provider keys are present. It omits key values. Installed commands and credentials do not prove a provider works.
2. Setup asks where to run research and product roles. Select an installed tool-capable Ollama model by its exact name. For hosted use, set credentials in the environment and enter only the model ID. Hybrid sends the frozen specification and product-side inputs to your hosted provider. Review the [provider guide](providers.md) before choosing routes.
3. **Skip optimization for hosted-only projects.** Local calibration uses synthetic prompts and can load or evict cached models. It measures throughput, then checks a real guarded file read and write. It never pulls weights or changes Ollama settings.
4. Demo prepares the sample, prints effective routes and shows the next command. Check the destinations. Run the printed command from the workspace root to perform a single survey. Success pauses before partition. Inspect `spite status demo` and `spite metrics demo`. Continue with `spite resume demo` after reviewing the plan. Follow [assisted runs](assisted.md) for operator decisions and recovery. No automatic publication.

If using the ZIP, substitute the Python command in printed examples too. Use a new folder for another setup. Existing profiles and demo repositories are protected against reinitialization.

## Noninteractive examples

Choose one example per fresh workspace. Replace MODEL with an exact installed name and HOSTED_MODEL with a provider model ID.

```sh
spite setup --mode local --local-model MODEL --preset balanced --mcp
spite --provider openai --model HOSTED_MODEL setup --mode hosted --preset balanced
spite --provider responses --model HOSTED_MODEL setup --mode hybrid --local-model MODEL --preset eco
```

Choose local to restrict role inference to Ollama. External registry checks and hosted coordinating agents can still send data elsewhere. The optional `--mcp` flag writes a read-only demo launch example to `.spite-setup/mcp.json`. After creating the demo, review the file and adapt it to your trusted client. See [agent access](agent.md). No client configuration is edited. For Codex or Claude Code users, the extracted spite directory contains SKILL.md. Copy it into your host's skills directory and restart the session.

## Tune your machine

| Preset | Default measured contexts | Choice | Suggested residency |
| --- | --- | --- | --- |
| eco | 8192, 16384 | Smallest | 5 seconds |
| balanced | 8192, 12288, 24576 | Smallest within 10% of peak median decode speed | 60 seconds |
| brrr | 8192, 12288, 24576, 32768 | Highest median decode speed | 300 seconds |

These are starting points. SPITE can increase the context within the measured set when an input needs more space. Residency controls how long weights stay loaded between calls. It does not cap memory. To limit the calibration, pass explicit sizes and use the optional preflight guard.

```sh
spite --vram-guard stop optimize --auto --preset brrr --contexts 8192 12288 16384 --compare SECOND_MODEL --refresh
```

The guard estimates weight headroom where telemetry exists. It cannot guarantee that context buffers will fit. Compare up to three additional local models by repeating --compare. Check .spite-setup/readiness.json for results. Only candidates that pass the tool exercise can win. The recommendation measures speed, not correctness. Routes stay as selected. Check task quality with the demo before changing role assignments.

Inspect `.spite-setup/routes.json` before reusing it for a new project. Run `spite config TARGET --profile .spite-setup/routes.json --preview` and review every role before repeating without --preview. Use `--tuning .spite-setup/tuning.json` before run for the selected local model. To choose another model per role, see [profiles](providers.md). A tuning file is specific to the machine, runtime and model. Keep a copy before refreshing if an active run needs it.

The optional suggested profile uses the fastest passing model for local defaults and a second passing candidate for the auditor when available. Model aliases may share weights. This benchmark cannot establish independence or reasoning quality. Use the same profile preview command with the suggested filename before applying. If you switch models, use the matching candidate's tuning filename from readiness.json.

## Troubleshooting

- **No model listed** Check `ollama list` and that the server is running on the same local port as SPITE. Set SPITE_OLLAMA_PORT if needed. Setup never downloads a model.
- **Missing Git identity** Check `git config --get user.name` and `git config --get user.email`. New repositories need their own usable identity. Follow your organization's policy.
- **Docker unavailable** Check `docker info` and start the engine before testing products. Do not bypass the sandbox.
- **Context rejected** Check `ollama ps`. Wait for an old context to expire before retrying. Use --refresh after changing measured sizes. For larger inputs, include a larger supported size.
- **Slow runs** Compare model generation with end-to-end time in `spite metrics demo`. Repeated weight loading and competing GPU workloads can dominate total time. See [local measurements](assisted.md#measure-local-inference).
- **Missing key** Run `spite providers` to find the required environment variable. Never put a credential in a model name or routing file.
