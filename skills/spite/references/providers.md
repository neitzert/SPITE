# Running SPITE with different providers

The host (Codex, Claude Code or your terminal) coordinates the steps. Each role runs in a fresh session through the Python runner. Codex users can copy this skill folder to ~/.agents/skills/spite, open a new session and type `$spite help`. A Codex login alone does not configure API access.

## Pick a provider

| --provider | Setup | Model selection |
| --- | --- | --- |
| claude | Claude Code on PATH, signed in | Optional. This is the default for existing workspaces. |
| openai | Set OPENAI_API_KEY in the runner environment | Choose an available Chat Completions model with function calling. |
| ollama | Start Ollama on 127.0.0.1:11434 and install a model with tools | Use the exact name from ollama list. |
| compatible | Set SPITE_BASE_URL to a trusted API base including /v1 and optionally SPITE_API_KEY | Use the model ID served there. HTTPS is required except on loopback. |

API providers receive the role prompt, task and permitted tool results, including the contents of files the role reads. Use an endpoint appropriate for that material. Each role starts a new message history. The runner cannot control retention by a provider. Keep keys out of prompts, arguments and workspace files. The Ollama preset uses no API key. Choose an installed local model for local processing.

## Try the bundled example

From the checkout, replace MODEL with a tool-capable model name. Use a fresh workspace for each demo. The doctor checks configuration without sending an inference request.

```sh
python -I skills/spite/scripts/spite.py --provider ollama --model MODEL doctor
python -I skills/spite/scripts/spite.py --provider ollama --model MODEL demo demo
python -I skills/spite/scripts/spite.py survey demo --from-dir skills/spite/assets/demo-target
```

Substitute openai or compatible for ollama to use those endpoints. To mix providers for the remaining steps, for example:

```sh
python -I skills/spite/scripts/spite.py config demo --dirty-provider openai --dirty-model MODEL_A --clean-provider ollama --clean-model MODEL_B
python -I skills/spite/scripts/spite.py config demo
```

The same side flags work on init. The blind reader uses the clean side. Global --provider and --model go before the command and override SPITE_PROVIDER and SPITE_MODEL, which override saved settings independently. On init and demo these global selections also seed the workspace defaults. Clear the global variables before using different saved settings per side.

## Limits

- API sessions support Read, Write, Edit and single-directory Glob under the role guard. They cannot browse, run commands or delegate. For real targets, have a person review terms, record the decision with `spite terms TARGET --decision saved --note "WHO AND WHY"` and use `spite survey TARGET --from-dir FOLDER`. Live terms lookup, live surveys and scout need Claude Code.
- Choose a model with reliable function calling and enough context for the files and conversation. A session stops after 80 API requests or the runner timeout. Only Claude Code supports --budget. API sessions reject that flag before making a request.
- A session must successfully read a file before reporting completion. Check the private audit log and step results if a model fails. The usual gates and container requirements still apply.
