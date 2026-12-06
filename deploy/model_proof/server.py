"""Verify installed serving options and load the API key without command-line secrets."""
import importlib.metadata
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys


def verify():
    manifest = json.loads(Path("/artifacts/manifest.json").read_text())
    if importlib.metadata.version("vllm") != manifest["vllm_version"]:
        raise RuntimeError("Installed vLLM differs from the pinned manifest")
    if manifest["model"] not in {"HuggingFaceTB/SmolLM2-135M-Instruct", "Qwen/Qwen2.5-0.5B-Instruct"}:
        raise RuntimeError("Manifest does not contain an allowed CPU trial model")
    kv_cache_gib = manifest["kv_cache_gib"]
    if isinstance(kv_cache_gib, bool) or kv_cache_gib not in (1, 0.25):
        raise RuntimeError("Manifest must select a 1GiB or 0.25GiB CPU KV cache")
    from vllm import envs
    if "VLLM_CPU_KVCACHE_SPACE" not in envs.environment_variables:
        raise RuntimeError("Selected image lacks the required bounded CPU KV-cache environment setting")
    if "VLLM_API_KEY" not in envs.environment_variables:
        raise RuntimeError("Selected image lacks environment-based API authentication")
    result = subprocess.run(
        [sys.executable, "-m", "vllm.entrypoints.openai.api_server", "--help"],
        capture_output=True, text=True, timeout=120, check=True,
    )
    help_text = result.stdout + result.stderr
    flags = ["--model", "--dtype", "--max-model-len", "--max-num-seqs",
             "--max-num-batched-tokens", "--enforce-eager", "--served-model-name",
             "--disable-uvicorn-access-log", "--host", "--port"]
    if kv_cache_gib == 0.25:
        flags.append("--kv-cache-memory-bytes")
    for flag in flags:
        if not re.search(re.escape(flag) + r"(?:[\s=,]|$)", help_text):
            raise RuntimeError(f"Selected vLLM version does not advertise {flag}")
    args = ["--model", "/model", "--served-model-name", manifest["model"],
            "--dtype", "float32", "--max-model-len", "1024",
            "--max-num-seqs", "1", "--max-num-batched-tokens", "1024",
            "--enforce-eager", "--host", "0.0.0.0", "--port", "8000",
            "--disable-uvicorn-access-log"]
    if "--disable-log-requests" in help_text:
        args.append("--disable-log-requests")
    if kv_cache_gib == 0.25:
        args.extend(["--kv-cache-memory-bytes", "268435456"])
    return args, manifest


def main():
    key = ""
    try:
        args, manifest = verify()
        if sys.argv[1:] == ["--check"]:
            print(f"Verified serving flags and CPU cache/auth settings in vLLM {manifest['vllm_version']}")
            return 0
        if sys.argv[1:]:
            raise RuntimeError("Usage: server.py [--check]")
        if manifest["kv_cache_gib"] == 0.25:
            # The CPU worker's legacy integer-GiB setting overrides the byte flag.
            # Remove it before serving so spawned workers inherit the byte limit.
            os.environ.pop("VLLM_CPU_KVCACHE_SPACE", None)
        key = Path("/run/secrets/vllm-api-key").read_text().strip()
        if len(key) < 32:
            raise RuntimeError("Invalid runtime API key")
        os.environ["VLLM_API_KEY"] = key
        sys.argv = ["vllm.entrypoints.openai.api_server", *args]
        runpy.run_module("vllm.entrypoints.openai.api_server", run_name="__main__")
    except Exception as error:
        message = str(error).replace(key, "[REDACTED]") if key else str(error)
        print(f"Model server failed ({type(error).__name__}): {message}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
