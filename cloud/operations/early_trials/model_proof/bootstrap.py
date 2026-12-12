"""Run only in the pinned CPU Docker image during network-enabled bootstrap."""
import datetime
import importlib.metadata
import json
from pathlib import Path
import re
import sys

from huggingface_hub import HfApi, snapshot_download

ALLOWED_MODELS = {"HuggingFaceTB/SmolLM2-135M-Instruct", "Qwen/Qwen2.5-0.5B-Instruct"}
if not 2 <= len(sys.argv) <= 3:
    raise SystemExit("Usage: bootstrap.py IMAGE_DIGEST [ALLOWLISTED_MODEL]")
MODEL = sys.argv[2] if len(sys.argv) == 3 else "HuggingFaceTB/SmolLM2-135M-Instruct"
if MODEL not in ALLOWED_MODELS:
    raise SystemExit("Model is not an allowed CPU trial model")
image_digest = sys.argv[1]
if not re.fullmatch(r"vllm/vllm-openai-cpu@sha256:[0-9a-f]{64}", image_digest):
    raise SystemExit("Invalid image digest")
revision = HfApi().model_info(MODEL, timeout=30).sha
if not re.fullmatch(r"[0-9a-f]{40}", revision or ""):
    raise SystemExit("Hugging Face did not return an immutable model revision")
snapshot_download(
    repo_id=MODEL,
    revision=revision,
    local_dir="/artifacts/model",
    allow_patterns=[
        "config.json", "generation_config.json", "model.safetensors",
        "tokenizer.json", "tokenizer_config.json", "special_tokens_map.json",
        "merges.txt", "vocab.json",
    ],
    max_workers=2,
    etag_timeout=30,
)
required = ["config.json", "model.safetensors", "tokenizer.json", "tokenizer_config.json"]
for name in required:
    if not Path("/artifacts/model", name).is_file():
        raise SystemExit(f"Bootstrap is incomplete: missing {name}")
manifest = {
    "schema_version": 1,
    "bootstrapped_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    "model": MODEL,
    "model_revision": revision,
    "image_digest": image_digest,
    "vllm_version": importlib.metadata.version("vllm"),
    "dtype": "float32",
    "max_model_len": 1024,
    "max_num_seqs": 1,
    "kv_cache_gib": 0.25 if MODEL == "Qwen/Qwen2.5-0.5B-Instruct" else 1,
    "bootstrap_only_downloads": True,
}
target = Path("/artifacts/manifest.json")
temporary = target.with_suffix(".json.tmp")
temporary.write_text(json.dumps(manifest, indent=2) + "\n")
temporary.chmod(0o600)
temporary.replace(target)
print(json.dumps(manifest, indent=2))
