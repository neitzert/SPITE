"""Opt-in local Ollama calibration. No downloads or global configuration changes."""
import hashlib
import json
import os
from pathlib import Path
import statistics
import tempfile
import time
import urllib.request

from spite_hardware import hardware


def atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8") as f:
        temp = Path(f.name)
        json.dump(data, f, indent=2, allow_nan=False)
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def local(base, path, body=None, timeout=10):
    import spite_api
    req = urllib.request.Request(base + path, json.dumps(body).encode() if body is not None else None,
                                 {"Content-Type": "application/json"})
    opener = urllib.request.build_opener(spite_api.NoRedirect, urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as response:
        return json.load(response)


def memory_warning(model):
    """Estimate weight headroom before loading. Never evict another user's model."""
    import spite_api
    try:
        gpus = hardware()["gpus"]
        if not gpus:
            return None
        base = spite_api.endpoint("ollama-native", model)[0].split("/api/")[0]
        names = (model, model + ":latest")
        weights = next(m for m in local(base, "/api/tags", timeout=3)["models"] if m["name"] in names)
        resident = max((m["size_vram"] for m in local(base, "/api/ps", timeout=3)["models"]
                        if m["name"] in names or (weights.get("digest") and m.get("digest") == weights["digest"])),
                       default=0)
        free = sum(g["free_mib"] for g in gpus)
        need = max(0, weights["size"] - resident + 1048575) // 1048576
        if need > free:
            return (f"GPU memory pressure: roughly {need} MiB of additional model weights "
                    f"and {free} MiB free before context allocation. Check other workloads and "
                    "idle model caches before retrying.")
    except (OSError, ValueError, TypeError, KeyError, AttributeError, StopIteration):
        pass
    return None


def check_memory(model, mode):
    if mode in ("warn", "stop"):
        message = memory_warning(model)
        if message:
            if mode == "stop":
                raise SystemExit(message)
            print("Warning:", message, flush=True)


def fingerprint(base, model):
    info = hardware()
    for gpu in info["gpus"]:
        gpu.pop("free_mib", None)
    matches = [item["digest"] for item in local(base, "/api/tags")["models"]
               if item["name"] == model or item["name"] == model + ":latest"]
    if len(matches) != 1:
        raise ValueError("use an exact installed model name from ollama list")
    fields = [base, model, matches[0], local(base, "/api/version")["version"], info]
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def rate(count, duration):
    if not (type(count) is int and count > 0 and type(duration) is int and duration > 0):
        raise ValueError("missing Ollama timing data")
    return round(count * 1e9 / duration, 2)


def sizes(values):
    if not isinstance(values, list) or not 1 <= len(values) <= 8 or any(
            type(n) is not int or not 2048 <= n <= 131072 for n in values):
        raise ValueError("supply 1 to 8 context sizes from 2048 to 131072")
    return sorted(set(values))


def choose(rows):
    if not rows:
        raise ValueError("no measurements")
    peak = max(row["decode_tps"] for row in rows)
    return min(row["context"] for row in rows if row["decode_tps"] >= peak * .90)


def calibrate(args):
    import spite_api
    model = args.model
    if not model or args.provider not in (None, "ollama-native"):
        raise ValueError("select --model MODEL and ollama-native")
    spite_api.check_local("ollama-native", model)
    base = spite_api.endpoint("ollama-native", model)[0].split("/api/")[0]
    check_memory(model, getattr(args, "vram_guard", None) or "warn")
    key = fingerprint(base, model)
    contexts = sizes(args.contexts)
    path = Path(args.out or Path.home() / ".spite" / "tuning" / (key + ".json")).resolve()
    repeats = min(350, (contexts[0] - 768) // 12)
    if args.cmd == "optimize" and path.exists() and not args.refresh:
        data = read_profile(path, key, contexts)
        if data.get("repeats") != repeats or data.get("trials") != args.trials:
            raise ValueError("calibration workload differs. Recalibrate with --refresh")
        print("Using saved calibration", path)
        if not getattr(args, "auto", False):
            print("Recommended context", data["recommended"])
        return
    if path.exists() and args.out:
        if not args.refresh:
            raise ValueError("output exists, use a fresh path or --refresh")
        previous = json.loads(path.read_text(encoding="utf-8"))
        if previous.get("format") != "spite-tuning-1":
            raise ValueError("refusing to overwrite an unrelated file")
    rows = []
    for ctx in contexts:
        trials = []
        for i in range(args.trials + 1):
            prompt = (f"Case {i}. " + "Test a utility for text input and output.\n" * repeats
                      + "Write 50 distinct Python unit tests for counting words. Output code only.")
            body = {"model": model, "stream": False, "messages": [{"role": "user", "content": prompt}],
                    "options": {"num_ctx": ctx, "num_predict": 128, "temperature": 0, "seed": 1}}
            result = local(base, "/api/chat", body, args.timeout)
            if not result.get("done") or result.get("eval_count", 0) < 32:
                raise ValueError("insufficient output to measure throughput")
            active = local(base, "/api/ps")["models"]
            running = next((m for m in active if m.get("name") in (model, model + ":latest")
                            or m.get("digest") == result.get("digest", "missing")), None)
            if not running or running.get("context_length") != ctx:
                raise ValueError(f"Ollama did not apply the requested context ({ctx}). "
                                 "Wait for cached models to expire and retry.")
            trials.append(dict(model_bytes=running.get("size"), vram_bytes=running.get("size_vram"),
                               prompt_tokens=result["prompt_eval_count"], output_tokens=result["eval_count"],
                               prompt_tps=rate(result["prompt_eval_count"], result["prompt_eval_duration"]),
                               decode_tps=rate(result["eval_count"], result["eval_duration"]),
                               load_ms=round(result.get("load_duration", 0)/1e6, 2)))
        warm = trials[1:]
        row = dict(context=ctx, trials=trials, **{k: statistics.median(t[k] for t in warm)
                                                for k in ("decode_tps", "prompt_tps")})
        rows.append(row)
        if running.get("size") and running.get("size_vram", running["size"]) < running["size"]:
            print("  Warning: runtime reports partial GPU residency", flush=True)
        print(f"{ctx:6}  prompt {row['prompt_tps']:.1f} t/s  decode {row['decode_tps']:.1f} t/s", flush=True)
    if fingerprint(base, model) != key:
        raise ValueError("model or hardware changed during calibration")
    data = dict(format="spite-tuning-1", fingerprint=key, model=model, measured=int(time.time()),
                repeats=repeats, trials=args.trials, contexts=contexts, recommended=choose(rows), measurements=rows)
    atomic(path, data)
    if not getattr(args, "auto", False):
        print("Recommended context", data["recommended"], "saved to", path)


def read_profile(path, key, contexts=None):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("format") != "spite-tuning-1" or data.get("fingerprint") != key:
        raise ValueError("calibration does not match local model, endpoint, hardware or runtime")
    values = sizes(data["contexts"])
    if type(data["recommended"]) is not int or data["recommended"] not in values or (contexts and contexts != values):
        raise ValueError("context settings differ, recalibrate with --refresh")
    return data


def compact(messages):
    """Replace only byte-identical repeated tool results. Keep every distinct result."""
    seen = {}
    out = []
    for index, msg in enumerate(messages):
        if msg["role"] == "tool" and len(msg["content"]) > 256:
            value = msg["content"]
            if value in seen:
                msg = dict(msg, content="Identical to earlier tool result " + seen[value])
            else:
                seen[value] = f"at message {index + 1} ({msg['tool_call_id']})"
        out.append(msg)
    return out


def resident_context(base, model, data):
    """Reuse a measured, fast context already loaded on this Ollama server."""
    try:
        measured = sizes(data["contexts"])
        rates = {row["context"]: row["decode_tps"] for row in data["measurements"]}
        if set(rates) != set(measured) or not all(type(r) in (float, int) and r > 0 for r in rates.values()):
            return 0
        peak = max(rates.values())
        for item in local(base, "/api/ps", timeout=3)["models"]:
            if item.get("name") not in (model, model + ":latest"):
                continue
            ctx = item.get("context_length")
            if (type(ctx) is int and ctx in measured and ctx >= data["recommended"]
                    and rates[ctx] >= .9 * peak and item.get("size", 0) > 0
                    and item.get("size_vram", 0) >= item["size"]):
                return ctx
    except (OSError, KeyError, TypeError, ValueError, AttributeError):
        pass
    return 0


def context_for(data, payload, floor=0, prefix=None):
    # Conservative byte estimate plus chat template overhead and completion reserve.
    # Ollama replays the native assistant turn instead of its normalized tool-call copy.
    # Estimate the same turn once, retaining all native content and thinking.
    messages = [m["_native"] if isinstance(m, dict) and m.get("role") == "assistant"
                and isinstance(m.get("_native"), dict) else m for m in payload["messages"]]
    if prefix and len(messages) >= prefix[0]:
        messages = messages[prefix[0]:]
        size = prefix[1] + len(json.dumps(messages, ensure_ascii=False).encode())
    else:
        size = len(json.dumps(dict(payload, messages=messages), ensure_ascii=False).encode())
    size += 512 + 32 * len(messages)
    required = max(floor, data["recommended"], size + (payload.get("max_tokens") or 2048))
    measured = sizes(data["contexts"])
    for n in measured:
        if n >= required:
            return n
    raise ValueError(f"context budget exhausted. Estimated requirement {required} tokens including output, "
                     f"largest measured context {measured[-1]}. Measure a larger context or shorten inputs.")


def register(sub):
    p = sub.add_parser("hardware", help="show local CPU, RAM and NVIDIA memory if available")
    p.set_defaults(standalone=True, fn=lambda args: print(json.dumps(hardware(), indent=2)))
    for name in ("benchmark", "optimize"):
        p = sub.add_parser(name, help="measure native Ollama throughput with synthetic input")
        mode = p.add_mutually_exclusive_group(required=True)
        mode.add_argument("--local", action="store_true")
        if name == "optimize":
            mode.add_argument("--auto", action="store_true", help="calibrate setup's local route and test tools")
            p.add_argument("--preset", choices=("eco", "balanced", "brrr"))
            p.add_argument("--compare", action="append", metavar="MODEL",
                           help="also measure an installed local candidate (repeat up to three times)")
        p.add_argument("--contexts", type=int, nargs="+")
        p.add_argument("--trials", type=int, choices=range(1, 6), default=2)
        p.add_argument("--out")
        p.add_argument("--refresh", action="store_true")
        p.set_defaults(standalone=True, fn=command)


def command(args):
    import spite_api
    if getattr(args, "auto", False):
        import spite_setup
        return spite_setup.optimize(args)
    if getattr(args, "preset", None) or getattr(args, "compare", None):
        raise SystemExit("--preset and --compare require optimize --auto")
    args.contexts = args.contexts or [8192, 12288, 24576]
    try:
        calibrate(args)
    except (OSError, KeyError, TypeError, AttributeError, ValueError, spite_api.SessionError) as exc:
        raise SystemExit(f"calibration failed: {exc}") from exc
