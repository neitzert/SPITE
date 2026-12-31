# Running SPITE with different providers

The host (Codex, Claude Code or your terminal) coordinates the steps. Each role runs in a fresh session through the Python runner. Codex users can copy this skill folder to ~/.agents/skills/spite, open a new session and type `$spite help`. A Codex login alone does not configure API access.

## Pick a provider

| --provider | Setup | Model selection |
| --- | --- | --- |
| claude | Claude Code on PATH, signed in | Optional. This is the default for existing workspaces. |
| openai | Set OPENAI_API_KEY in the runner environment | Choose an available Chat Completions model with function calling. |
| ollama | Start Ollama on 127.0.0.1:11434 and install a model with tools | Use the exact name from ollama list. |
| responses | OPENAI_API_KEY | [OpenAI Responses](https://developers.openai.com/api/docs/guides/function-calling/) with stateless history and store disabled. |
| anthropic | ANTHROPIC_API_KEY | [Messages API](https://platform.claude.com/docs/en/agents-and-tools/tool-use/implement-tool-use) with tool use. |
| gemini | GEMINI_API_KEY | [generateContent](https://ai.google.dev/api/generate-content) with function calling. |
| openrouter | OPENROUTER_API_KEY | [OpenRouter](https://openrouter.ai/docs/api/reference/overview) model ID with tools. Check downstream routing. |
| ollama-native | Same server and models as ollama | Native /api/chat with tool support. |
| lmstudio | Loopback port 1234, optional LMSTUDIO_API_KEY | Loaded model ID. Override SPITE_LMSTUDIO_PORT. |
| llamacpp | Loopback port 8080, optional LLAMACPP_API_KEY | Served model ID. Override SPITE_LLAMACPP_PORT. |
| vllm | Loopback port 8000, optional VLLM_API_KEY | Served model ID. Override SPITE_VLLM_PORT. |
| opencode | SPITE_OPENCODE_IMAGE | Experimental Docker worker. Supply the provider/model ID configured inside your image. |
| codex | CODEX_API_KEY and SPITE_CODEX_IMAGE | Experimental Docker worker. See below. |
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

## Choose a model for one role

Save exceptions in the research workspace. For example, to use two installed Ollama models for review and leave the other roles alone, run the following commands with your own model names.

```sh
spite config demo --role reviewer --provider ollama --model MODEL_A
spite config demo --role auditor --provider ollama --model MODEL_B
spite config demo --effective
spite config demo --role auditor --reset-role
```

The last command removes the auditor exception. A model alone inherits the provider. Switching a role to another provider clears the previous model, so supply a model when the new provider requires one. The blind reader (`identify`) follows the builder unless you configure it separately.

For a mixed setup you can also run `spite config demo --role builder --provider openai --model MODEL_C` or `spite config demo --role tester --provider claude`. Check where data will go before running a step. Each selected provider needs its own setup. There is no automatic fallback.

Flags **after** `config TARGET --role ROLE` save the selection. Global flags **before** the command override the corresponding environment variables, then role settings, then side defaults. For example, a global `--model` applies to both sessions in review. Clear both global overrides to use separate saved models.

## Reusable routing profiles

Save a UTF-8 JSON file such as routes.json outside the two repositories. Replace the model placeholders with installed model IDs.

```json
{
  "providers": {
    "draft": {"type": "ollama-native", "model": "MODEL_A"},
    "check": {"type": "ollama", "model": "MODEL_B"}
  },
  "dirty": "draft",
  "clean": "draft",
  "roles": {"auditor": "check"},
  "local_only": true
}
```

```sh
spite config demo --profile routes.json --preview
spite config demo --profile routes.json
spite config demo --effective
```

Preview checks the mapping without saving or making an inference request. Applying a profile replaces both defaults and all role overrides. Use environment variables for keys and endpoints. Profiles cannot disable an existing local-only restriction. Only the two Ollama routes support that restriction. Other loopback servers can forward requests elsewhere.

## Experimental Codex worker

Using Codex as the host needs no container for inference. Selecting `--provider codex` runs each turn in a fresh Docker container with network access and no workspace mounts. Supply a trusted local Linux image containing the [Codex CLI](https://developers.openai.com/codex/noninteractive/) as `codex` on PATH. Set SPITE_CODEX_IMAGE to its repository name followed by @sha256 and a colon and the 64 hexadecimal digest characters. The runner never pulls this image. The image receives CODEX_API_KEY and the role conversation. Use a CLI supporting ephemeral execution and the isolation flags in spite_providers.py. Test with doctor --probe before use.

The worker requests JSON actions over standard input and output. The Python guard handles workspace tools. Each turn can use multiple billed API calls. The request cap counts CLI turns and --max-tokens is unavailable. CLI behavior is covered by simulated tests. Validate your own image before using real material.

## Check routing before a run

- `spite providers` lists the supported providers. `spite config TARGET --effective` shows saved settings and effective choices, including the source of each override and the endpoint host.
- `spite --provider ollama --model MODEL doctor --probe` asks for a synthetic tool call. It does not execute the call or send workspace files. A remote API may charge for the request. The ordinary doctor makes no inference request.
- Use `spite --provider ollama-native --model MODEL doctor --exercise` for a multi-turn check. The model must read a random value in a temporary directory and write it back through the guard. The directory is discarded and no model-generated code runs. This uses up to six requests by default and may incur costs on hosted providers. Set --max-requests and --timeout before doctor to change the limits. Both Ollama routes require a local model for this check.
- To restrict role sessions to local Ollama, pass `--local-only` on init or demo, or run `spite config TARGET --local-only`. This setting blocks other providers even when selected by the environment or command line. The runner checks local model metadata before sending role inputs. Use `spite config TARGET --no-local-only` to turn it off.
- This setting applies to role inference. It relies on the local Ollama server to report its model accurately. It does not control the host assistant, standalone probes, registry checks, dependency setup or Git remotes.

## Limits

- For localized lint failures, the runner requests replacements by ID without giving the reviewer file tools. It validates all lines against the saved review before applying edits. Changed checklist IDs, core flags, numeric values or lost approved literals block the correction. Structural issues, auditor findings and large edits use the regular review session. Read the result for semantic accuracy before freezing.
- API sessions warn on repeated reads and stop when the model keeps requesting the same results. A stalled auditor with no saved verdict may use one remaining request for a text verdict. The runner reads observations, saved pages, reviewed documents and approved literals through the guard. If the evidence cannot fit in 32,000 JSON characters or a required read fails, the audit stops. The guard checks the verdict write too.

- Ollama uses IPv4 loopback on port 11434. Set `SPITE_OLLAMA_PORT` to select another local port for both inference and model checks.
- The API worker checks the structure of a complete tool batch before dispatch. Malformed responses get up to two correction attempts per session. A refusal or length cutoff stops the session. A malformed audit verdict gets one reminder if the session still has its completion reminder available. An unresolved verdict fails review.
- Builders and testers work on temporary copies. Successful builds copy changed files back after validation. Failed sessions discard partial writes, including scratch scripts. Earlier workspaces are left as they were.

- API sessions support Read, Write, Edit and single-directory Glob under the role guard. They cannot browse, run commands or delegate. For real targets, have a person review terms, record the decision with `spite terms TARGET --decision saved --note "WHO AND WHY"` and use `spite survey TARGET --from-dir FOLDER`. Live terms lookup, live surveys and scout need Claude Code.
- Choose a model with reliable function calling and enough context for the files and conversation. The default cap is 80 inference requests per session. Set `--max-requests N` before the command to change it. All corrections and retries count toward this cap, including up to two consecutive retries for HTTP 429, 500, 502, 503 or 504. `--max-tokens N` limits generated tokens per response. Three identical tool rounds stop a session. Only Claude Code supports --budget. API sessions reject that flag before making a request.
- Each role must read its required inputs. A builder must read the frozen specification and a tester must also read INTERFACE.md. Read-only roles can finish without writing a file. Read accepts an optional character offset and limit. Check the private audit log and step results if a model fails. The usual gates and container requirements still apply.

## Recovering from repeated review reads

For small initial releases try `spite review TARGET --direct-review`. The reviewer receives the draft, observations, saved pages, and approved literals. A new review starts from the draft. Only corrections in the same invocation also receive the preceding review and lint report. The auditor receives a separate bundle with labeled notes, approved literals, primary sources and candidate lines. Each direct finding must quote the candidate and a saved page exactly. Observations serve as the source only when no saved pages exist. An invalid verdict gets one retry within the request limit. Unresolved attribution errors block the gate. These inputs go to the configured providers. Each bundle must fit within 32,000 JSON characters. Missing required evidence or an invalid reply blocks the gate. Check the reviewed specification for accuracy before freezing.

In ordinary local-only first-release review, a reviewer stuck reading the same material can use the remaining requests for a complete text response. The runner validates the checklist IDs, core flags, Interchange heading, approved literals and separate notes before writing through the guard. Update reviews and Q&A keep their normal workflow. An explicit direct review requires both workers to use the API runner. It cannot be combined with --lint-only or --skip-audit.

## Diagnosing a test failure

The read-only `diagnose` role inherits the tester's route. Use `spite config TARGET --role diagnose --model MODEL` to choose another model. The extra session runs only with `spite diagnose TARGET --model-review`. Keep private session metrics under the workspace's `.spite` directory. They include model names and timings. When the API omits token usage, totals are unknown.

## Experimental OpenCode worker

Use a trusted local Linux image pinned by digest in SPITE_OPENCODE_IMAGE. It must provide `opencode run --standalone --model PROVIDER/MODEL` with prompt input on stdin and one JSON reply on stdout. Supply the provider configuration in the image without embedding secrets. The container starts as an unprivileged user with a temporary home, no workspace mounts and network access. No host model keys are forwarded. Choose an image that disables its internal tools and only uses the intended endpoint. This adapter cannot enforce local-only mode. Test the image with doctor --exercise before sending real data. Only the container invocation has simulated coverage.
