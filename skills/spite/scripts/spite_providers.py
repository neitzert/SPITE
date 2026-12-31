"""Provider protocols. All model file operations still run in spite_api under the guard."""
import json
import os
import re
import secrets
import shutil
import subprocess
import urllib.parse
from dataclasses import dataclass


@dataclass(frozen=True)
class Provider:
    wire: str
    url: str
    key: str = ""
    port: str = ""
    default_port: int = 0

    @property
    def env(self):
        extra = {"compatible": ("SPITE_BASE_URL",), "codex": ("SPITE_CODEX_IMAGE",),
                 "opencode": ("SPITE_OPENCODE_IMAGE",)}
        return tuple(v for v in (self.key, self.port, *extra.get(self.wire, ())) if v)

    def address(self, model):
        if self.port:
            value = os.getenv(self.port, str(self.default_port))
            if not re.fullmatch(r"[0-9]{1,5}", value) or not 1 <= int(value) <= 65535:
                raise ValueError(f"{self.port} must be a port number from 1 to 65535")
            return f"http://127.0.0.1:{int(value)}" + self.url
        if self.wire == "compatible":
            url = os.getenv("SPITE_BASE_URL", "")
            parts = urllib.parse.urlsplit(url)
            local = parts.hostname in ("localhost", "127.0.0.1", "::1")
            if (not parts.hostname or parts.username is not None or parts.query or parts.fragment
                    or "\\" in url or any(c.isspace() for c in url)
                    or not (parts.scheme == "https" or (local and parts.scheme == "http"))):
                raise ValueError("set SPITE_BASE_URL to an HTTPS or loopback HTTP API base including /v1")
            _ = parts.port
            return url.rstrip("/") + "/chat/completions"
        if self.wire == "gemini":
            name = model.removeprefix("models/")
            if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", name):
                raise ValueError("use a Gemini model ID")
            return self.url.format(model=name)
        if self.wire in ("codex", "opencode"):
            variable = "SPITE_" + self.wire.upper() + "_IMAGE"
            if not shutil.which("docker") or not re.fullmatch(
                    r"[a-z0-9][a-z0-9.:/_-]*@sha256:[a-f0-9]{64}", os.getenv(variable, "")):
                raise ValueError(f"{self.wire} workers need Docker and a trusted local {variable} pinned by digest")
        return self.url


CATALOG = {
    "openai": Provider("chat", "https://api.openai.com/v1/chat/completions", "OPENAI_API_KEY"),
    "responses": Provider("responses", "https://api.openai.com/v1/responses", "OPENAI_API_KEY"),
    "anthropic": Provider("anthropic", "https://api.anthropic.com/v1/messages", "ANTHROPIC_API_KEY"),
    "gemini": Provider("gemini", "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                       "GEMINI_API_KEY"),
    "openrouter": Provider("chat", "https://openrouter.ai/api/v1/chat/completions", "OPENROUTER_API_KEY"),
    "ollama": Provider("chat", "/v1/chat/completions", port="SPITE_OLLAMA_PORT", default_port=11434),
    "ollama-native": Provider("ollama", "/api/chat", port="SPITE_OLLAMA_PORT", default_port=11434),
    "lmstudio": Provider("chat", "/v1/chat/completions", "LMSTUDIO_API_KEY", "SPITE_LMSTUDIO_PORT", 1234),
    "llamacpp": Provider("chat", "/v1/chat/completions", "LLAMACPP_API_KEY", "SPITE_LLAMACPP_PORT", 8080),
    "vllm": Provider("chat", "/v1/chat/completions", "VLLM_API_KEY", "SPITE_VLLM_PORT", 8000),
    "compatible": Provider("compatible", "", "SPITE_API_KEY"),
    "opencode": Provider("opencode", "docker://opencode"),
    "codex": Provider("codex", "docker://codex", "CODEX_API_KEY"),
}
LOCAL = ("ollama", "ollama-native")


def endpoint(provider, model):
    if not model or not model.strip() or model.startswith("-") or not model.isprintable():
        raise ValueError("specify a valid --model or set the model for this side")
    if provider not in CATALOG:
        raise ValueError("unknown API provider")
    adapter = CATALOG[provider]
    url = adapter.address(model)
    key = os.getenv(adapter.key) if adapter.key else None
    if adapter.key and not adapter.port and provider != "compatible" and not key:
        raise ValueError(f"set {adapter.key}")
    return url, key


def encode(wire, payload, key):
    """Translate the isolated role's canonical chat history, retaining native tool call metadata."""
    headers = {"Content-Type": "application/json"}
    if wire == "anthropic":
        headers.update({"x-api-key": key, "anthropic-version": "2023-06-01"})
    elif wire == "gemini":
        headers["x-goog-api-key"] = key
    elif key:
        headers["Authorization"] = "Bearer " + key
    if wire in ("chat", "compatible"):
        return headers, payload
    messages = payload["messages"]
    system = "\n".join(m["content"] for m in messages if m["role"] == "system")
    functions = [t["function"] for t in payload.get("tools", [])]
    limit = payload.get("max_tokens")
    history = []
    calls = {}
    for msg in messages:
        role = msg["role"]
        if role == "system":
            continue
        if role == "assistant":
            for call in msg.get("tool_calls", []):
                calls[call["id"]] = call["function"]["name"]
            if "_native" in msg:
                if wire == "responses":
                    history.extend(msg["_native"])
                else:
                    history.append(msg["_native"])
                continue
        content = msg["content"]
        if role != "tool":
            if wire == "gemini":
                history.append({"role": "model" if role == "assistant" else "user", "parts": [{"text": content}]})
            else:
                history.append({"role": role, "content": content})
            continue
        ident = msg["tool_call_id"]
        if wire == "responses":
            history.append({"type": "function_call_output", "call_id": ident, "output": content})
        elif wire == "ollama":
            history.append({"role": "tool", "tool_name": calls[ident], "content": content})
        else:
            if wire == "gemini":
                field = "parts"
                result = {"functionResponse": {"name": calls[ident], "response": {"output": content}}}
                if not ident.startswith("generated-"):
                    result["functionResponse"]["id"] = ident
            else:
                field = "content"
                result = {"type": "tool_result", "tool_use_id": ident, "content": content}
            if not history or history[-1]["role"] != "user" or not isinstance(history[-1][field], list):
                history.append({"role": "user", field: []})
            history[-1][field].append(result)

    model = payload["model"]
    if wire == "responses":
        body = {"model": model, "input": history, "store": False, "include": ["reasoning.encrypted_content"]}
        if system:
            body["instructions"] = system
        if functions:
            body["tools"] = [dict(fn, type="function", strict=False) for fn in functions]
        if limit:
            body["max_output_tokens"] = limit
    elif wire == "anthropic":
        body = {"model": model, "max_tokens": limit or 8192, "messages": history}
        if system:
            body["system"] = system
        if functions:
            body["tools"] = [{"name": fn["name"], "description": fn["description"],
                              "input_schema": fn["parameters"]} for fn in functions]
    elif wire == "gemini":
        body = {"contents": history}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if functions:
            body["tools"] = [{"functionDeclarations": [
                {"name": fn["name"], "description": fn["description"], "parametersJsonSchema": fn["parameters"]}
                for fn in functions]}]
        if limit:
            body["generationConfig"] = {"maxOutputTokens": limit}
    elif wire == "ollama":
        body = {"model": model, "messages": ([{"role": "system", "content": system}] if system else []) + history,
                "stream": False}
        if functions:
            body["tools"] = payload["tools"]
        if limit:
            body["options"] = {"num_predict": limit}
        if "_format" in payload:
            body["format"] = payload["_format"]
        if "_think" in payload:
            body["think"] = {"off": False, "on": True, "low": "low", "medium": "medium",
                             "high": "high"}[payload["_think"]]
        if "_temperature" in payload:
            body.setdefault("options", {})["temperature"] = payload["_temperature"]
        if "_keep_alive" in payload:
            body["keep_alive"] = payload["_keep_alive"]
        if payload.get("_context"):
            body.setdefault("options", {})["num_ctx"] = payload["_context"]
    else:
        raise ValueError("unknown wire format")
    return headers, body


def decode(wire, data):
    if wire in ("chat", "compatible"):
        choice = data["choices"][0]
        if isinstance(data.get("usage"), dict):
            choice["_usage"] = data["usage"]
        return choice
    text, calls = [], []
    stats = data.get("usage", {})
    incoming, outgoing = stats.get("input_tokens"), stats.get("output_tokens")
    blocked = False

    def tool(ident, name, args):
        if not isinstance(args, (str, dict)):
            raise ValueError("invalid tool input")
        calls.append({"id": ident, "type": "function",
                      "function": {"name": name, "arguments": args if isinstance(args, str) else json.dumps(args)}})

    if wire == "responses":
        blocked = data.get("status") != "completed"
        native = data.get("output", [])
        for item in native:
            if item["type"] == "function_call":
                tool(item["call_id"], item["name"], item["arguments"])
            elif item["type"] == "message":
                for part in item["content"]:
                    if part["type"] == "output_text":
                        text.append(part["text"])
                    elif part["type"] == "refusal":
                        blocked = True
            elif item["type"] != "reasoning":
                blocked = True
    elif wire == "anthropic":
        blocked = data.get("stop_reason") not in ("end_turn", "tool_use", "stop_sequence")
        native = {"role": "assistant", "content": data.get("content", [])}
        for item in native["content"]:
            if item["type"] == "tool_use":
                tool(item["id"], item["name"], item["input"])
            elif item["type"] == "text":
                text.append(item["text"])
    elif wire == "gemini":
        candidate = (data.get("candidates") or [{}])[0]
        blocked = candidate.get("finishReason") != "STOP"
        native = candidate.get("content", {})
        for i, part in enumerate(native.get("parts", [])):
            if "functionCall" in part:
                fn = part["functionCall"]
                tool(fn.get("id") or f"generated-{i}", fn["name"], fn.get("args", {}))
            elif "text" in part and not part.get("thought"):
                text.append(part["text"])
        counts = data.get("usageMetadata", {})
        incoming, outgoing = counts.get("promptTokenCount"), counts.get("candidatesTokenCount")
        if isinstance(outgoing, int):
            outgoing += counts.get("thoughtsTokenCount", 0)
    elif wire == "ollama":
        blocked = not data.get("done") or data.get("done_reason") not in (None, "stop")
        native = data["message"]
        text.append(native.get("content") or "")
        for i, call in enumerate(native.get("tool_calls") or []):
            fn = call["function"]
            tool(call.get("id") or f"generated-{i}", fn["name"], fn["arguments"])
        incoming, outgoing = data.get("prompt_eval_count"), data.get("eval_count")
    else:
        raise ValueError("unknown wire format")
    msg = {"content": "\n".join(text), "_native": native}
    if calls:
        msg["tool_calls"] = calls
    usage = {"prompt_tokens": incoming, "completion_tokens": outgoing}
    if wire == "ollama":
        for key in ("eval_duration", "prompt_eval_duration", "load_duration"):
            if type(data.get(key)) is int:
                usage[key] = data[key]
    reason = "content_filter" if blocked else ("tool_calls" if calls else "stop")
    if wire == "ollama" and data.get("done") is True and data.get("done_reason") == "length":
        reason = "length"
        if native.get("refusal"):
            msg["refusal"] = native["refusal"]
    return {"message": msg, "finish_reason": reason,
            "_usage": usage}


def codex_turn(payload, timeout):
    return worker_turn("codex", payload, timeout)


def worker_turn(worker, payload, timeout):
    """Run a fresh CLI in an operator-supplied container. No host files are mounted."""
    if payload.get("max_tokens"):
        raise ValueError("CLI workers have no output token control")
    if worker not in ("codex", "opencode"):
        raise ValueError("unknown CLI worker")
    image = os.environ["SPITE_" + worker.upper() + "_IMAGE"]
    name = f"spite-{worker}-" + secrets.token_hex(16)
    cmd = ["docker", "run", "--name", name, "--rm", "-i", "--pull=never", "--read-only", "--cap-drop=ALL",
           "--security-opt=no-new-privileges", "--tmpfs", "/tmp:rw,nosuid,nodev,size=128m",
           "--user", "65534:65534", "--workdir", "/tmp", "-e", "HOME=/tmp"]
    payload = payload.copy()
    cmd += payload.pop("_worker_limits", ["--cpus", "1", "--memory", "1024m", "--pids-limit", "128"])
    if worker == "opencode":
        cmd += ["--entrypoint", "opencode", image, "run", "--standalone", "--model", payload["model"]]
    else:
        cmd += ["-e", "CODEX_HOME=/tmp/codex",
           "-e", "CODEX_API_KEY", "--entrypoint", "codex", image, "exec", "--ephemeral", "--ignore-user-config",
           "--ignore-rules", "--no-read-memories", "--no-subagents", "--web-search", "disabled",
           "--disable", "shell_tool", "--sandbox", "read-only", "--skip-git-repo-check",
           "--model", payload["model"], "-"]
    prompt = ('Act as one turn of a role in a remote repository. Do not execute local commands. '
              'Use only the JSON tools supplied below. Respond with exactly one JSON object. '
              'For a tool request use {"calls":[{"name":"Read","args":{"path":"file"}}]}. '
              'For a final reply use {"content":"your reply as a string"}. '
              'The runner will execute tool requests and supply results on the next turn.\n'
              + json.dumps(payload))
    try:
        proc = subprocess.run(cmd, input=prompt, text=True, capture_output=True, encoding="utf-8", timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        try:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=3)
        except (OSError, subprocess.TimeoutExpired):
            pass
        raise TimeoutError(f"{worker} container timed out") from exc
    if proc.returncode:
        raise OSError(f"{worker} container failed")
    reply = json.loads(proc.stdout)
    if reply.get("calls"):
        calls = [{"id": f"call-{i}", "type": "function",
                  "function": {"name": fn["name"], "arguments": json.dumps(fn["args"])}}
                 for i, fn in enumerate(reply["calls"])]
        return {"message": {"tool_calls": calls}, "finish_reason": "tool_calls"}
    return {"message": {"content": reply["content"]}, "finish_reason": "stop"}
