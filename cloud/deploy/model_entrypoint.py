#!/usr/bin/env python3
"""Serve only the reviewed cached Qwen artifacts as an unprivileged process."""

import importlib.metadata
import json
import os
from pathlib import Path
import runpy
import stat
import subprocess
import sys


def main() -> int:
    os.umask(0o077)
    key = ""
    try:
        verifier = runpy.run_path("/opt/declassify/helpers/verify_artifacts.py")
        verifier["verify"](Path("/opt/declassify/helpers"), Path("/artifacts/helper-files.json"), "helpers")
        verifier["verify"](Path("/model"), Path("/artifacts/model-files.json"), "model")
        manifest = json.loads(Path("/artifacts/manifest.json").read_text())
        if (
            manifest.get("model") != verifier["MODEL"] or manifest.get("model_revision") != verifier["MODEL_REVISION"]
            or manifest.get("image_digest") != verifier["MODEL_IMAGE"]
            or manifest.get("dtype") != "float32" or manifest.get("max_model_len") != 4096
            or manifest.get("max_num_seqs") != 1 or manifest.get("kv_cache_gib") != 0.25
            or manifest.get("max_num_batched_tokens") != 1024 or manifest.get("enable_chunked_prefill") is not True
            or importlib.metadata.version("vllm") != "0.34.0+cpu"
        ):
            raise ValueError("Cached model/image/runtime pins differ")
        for variable in ("VLLM_CACHE_ROOT", "XDG_CACHE_HOME", "HF_HOME", "TORCHINDUCTOR_CACHE_DIR", "TRITON_CACHE_DIR"):
            Path(os.environ[variable]).mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor = os.open("/run/secrets/vllm-api-key", os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
        try:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) not in {0o400, 0o440} or not 1 <= info.st_size <= 4097:
                raise ValueError("Model key permissions or type differ")
            key = os.read(descriptor, 4097).decode("ascii").removesuffix("\n")
        finally:
            os.close(descriptor)
        if not 32 <= len(key) <= 4096 or any(not 33 <= ord(character) <= 126 for character in key):
            raise ValueError("Invalid mounted model key")
        result = subprocess.run(
            [sys.executable, "-m", "vllm.entrypoints.openai.api_server", "--help"],
            capture_output=True, text=True, check=True, timeout=120,
        )
        help_text = result.stdout + result.stderr
        if "--no-enable-log-requests" in help_text:
            request_log_flag = "--no-enable-log-requests"
        elif "--disable-log-requests" in help_text:
            request_log_flag = "--disable-log-requests"
        else:
            raise ValueError("The pinned image cannot provide the required request-log suppression")
        os.environ.pop("VLLM_CPU_KVCACHE_SPACE", None)
        os.environ["VLLM_API_KEY"] = key
        sys.argv = ["vllm.entrypoints.openai.api_server", "--model", "/model", "--served-model-name", verifier["MODEL"],
                    "--dtype", "float32", "--max-model-len", "4096", "--max-num-seqs", "1",
                    "--max-num-batched-tokens", "1024", "--kv-cache-memory-bytes", "268435456",
                    "--enable-chunked-prefill",
                    "--enforce-eager", "--host", "0.0.0.0", "--port", "8000",
                    request_log_flag, "--disable-uvicorn-access-log"]
        runpy.run_module("vllm.entrypoints.openai.api_server", run_name="__main__")
    except Exception:
        # Do not include arbitrary upstream errors, key values or prompt content.
        print("Private model startup failed: verify the pinned artifacts, file permissions and supported serving flags.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
