#!/usr/bin/env python3
"""Record operator-reviewed local artifact baselines and verify them offline.

A locally recorded SHA-256 baseline detects later changes relative to that record.
It does not authenticate a publisher or prove that recorded content is benign.
Store the baseline in a trusted, read-only image/mount and review its digest through
an independent release channel. No command downloads models, images or packages.
"""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys


MODEL = "Qwen/Qwen2.5-0.5B-Instruct"
MODEL_REVISION = "7ae557604adf67be50417f59c2c2f167def9a775"
MODEL_IMAGE = "vllm/vllm-openai-cpu@sha256:b14c3a46a4b08852b32528643e070d57f3731cccb0fa33ef86d4f3b3f8ac36c4"
MODEL_FILES = {
    "config.json", "generation_config.json", "model.safetensors", "tokenizer.json",
    "tokenizer_config.json", "special_tokens_map.json", "merges.txt", "vocab.json",
}
MODEL_REQUIRED = {"config.json", "model.safetensors", "tokenizer.json", "tokenizer_config.json"}
HELPER_FILES = {"model_entrypoint.py", "model_health.py", "verify_artifacts.py"}
SOURCE_TOP_FILES = {
    "requirements.txt", "requirements-dev.txt", "requirements-lock.txt",
    "requirements-runtime-lock.txt", "pyproject.toml",
}
SOURCE_DIRECTORIES = {"app", "scripts", "deploy", "data"}
SOURCE_IGNORED_COMPONENTS = {"__pycache__", ".pytest_cache", ".cache"}


class ArtifactError(ValueError):
    pass


def _checked_path(root: Path, relative: str) -> Path:
    path = PurePosixPath(relative)
    if not relative or path.is_absolute() or ".." in path.parts or path.as_posix() != relative:
        raise ArtifactError("Artifact paths must be normalized relative paths")
    target = root
    for component in path.parts:
        target = target / component
        if target.is_symlink():
            raise ArtifactError("Artifact symlinks are not permitted")
    if not target.is_file():
        raise ArtifactError("A recorded artifact is missing or is not a regular file")
    return target


def artifact_paths(root: Path, kind: str) -> list[str]:
    if root.is_symlink() or not root.is_dir():
        raise ArtifactError("The artifact root must be an existing, non-symlink directory")
    found = []
    for path in root.rglob("*"):
        relative = path.relative_to(root)
        if kind == "model":
            if relative.parts[0] == ".cache":
                continue  # Download bookkeeping is not a model input.
            if path.is_symlink():
                raise ArtifactError("Model artifact symlinks are not permitted")
            if path.is_dir():
                continue
            if relative.as_posix() not in MODEL_FILES:
                raise ArtifactError("The model directory contains an unexpected artifact")
        elif kind == "helpers":
            if path.is_symlink():
                raise ArtifactError("Helper artifact symlinks are not permitted")
            if path.is_dir():
                continue
            if relative.as_posix() not in HELPER_FILES:
                raise ArtifactError("The helper release contains an unexpected artifact")
        elif kind == "source":
            if relative.parts[0] not in SOURCE_DIRECTORIES and relative.as_posix() not in SOURCE_TOP_FILES:
                continue
            if any(component in SOURCE_IGNORED_COMPONENTS for component in relative.parts):
                continue
            if relative.parts[:2] == ("data", "runtime"):
                continue
            if relative.as_posix() == "deploy/source-manifest.json":
                continue
            if path.is_symlink():
                raise ArtifactError("Source artifact symlinks are not permitted")
            if path.is_dir():
                continue
        else:
            raise ArtifactError("Unknown artifact kind")
        _checked_path(root, relative.as_posix())
        found.append(relative.as_posix())
    found.sort()
    if not found or (kind == "model" and not MODEL_REQUIRED <= set(found)):
        raise ArtifactError("Required artifacts are missing")
    if kind == "helpers" and set(found) != HELPER_FILES:
        raise ArtifactError("The dedicated model helper release is incomplete")
    if kind == "source" and not {"app/main.py", "app/settings.py", "scripts/verify_artifacts.py", "data/evaluation_cases.json"} <= set(found):
        raise ArtifactError("The application source baseline is incomplete")
    return found


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def record(root: Path, kind: str, label: str) -> dict:
    if not label.strip():
        raise ArtifactError("Record the operator/release review label")
    paths = artifact_paths(root, kind)
    return {
        "schema_version": 1, "kind": kind,
        "recorded_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "trust": "operator_recorded_local_baseline",
        "publisher_authentication_established": False,
        "review_label": label,
        "pins": {"model": MODEL, "model_revision": MODEL_REVISION, "image": MODEL_IMAGE} if kind == "model" else {},
        "files": [{"path": name, "size_bytes": _checked_path(root, name).stat().st_size, "sha256": _digest(_checked_path(root, name))} for name in paths],
    }


def verify(root: Path, manifest_path: Path, expected_kind: str | None = None) -> dict:
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise ArtifactError("A regular trusted manifest file is required")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    kind = manifest.get("kind")
    if manifest.get("schema_version") != 1 or kind not in {"source", "model", "helpers"} or (expected_kind and kind != expected_kind):
        raise ArtifactError("Artifact manifest schema or kind differs")
    if manifest.get("trust") != "operator_recorded_local_baseline" or manifest.get("publisher_authentication_established") is not False:
        raise ArtifactError("Artifact manifest trust scope is invalid")
    if kind == "model" and manifest.get("pins") != {"model": MODEL, "model_revision": MODEL_REVISION, "image": MODEL_IMAGE}:
        raise ArtifactError("Model artifact pins differ from the selected immutable artifacts")
    entries = manifest.get("files")
    if not isinstance(entries, list) or not entries:
        raise ArtifactError("Artifact manifest has no files")
    names = []
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("path"), str) or not re.fullmatch(r"[0-9a-f]{64}", entry.get("sha256", "")):
            raise ArtifactError("Artifact manifest entry is invalid")
        name = entry["path"]
        if name in names:
            raise ArtifactError("Artifact manifest contains duplicate paths")
        target = _checked_path(root, name)
        if target.stat().st_size != entry.get("size_bytes") or _digest(target) != entry["sha256"]:
            raise ArtifactError("Artifact content differs from the reviewed local baseline")
        names.append(name)
    if sorted(names) != artifact_paths(root, kind):
        raise ArtifactError("Artifacts were added or removed after the baseline was recorded")
    return {"verified": True, "kind": kind, "files": len(names), "manifest_sha256": _digest(manifest_path), "trust": manifest["trust"], "publisher_authentication_established": False}


def verify_image(image: str) -> dict:
    if not re.fullmatch(r"(?:[A-Za-z0-9./_-]+@)?sha256:[0-9a-f]{64}", image):
        raise ArtifactError("Images must use an immutable digest or local image ID")
    result = subprocess.run(["docker", "image", "inspect", image], capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise ArtifactError("The pinned image is not present locally; verification never downloads it")
    values = json.loads(result.stdout)
    if len(values) != 1:
        raise ArtifactError("Unexpected local image inspection result")
    item = values[0]
    if ("@" in image and image not in item.get("RepoDigests", [])) or ("@" not in image and item.get("Id") != image):
        raise ArtifactError("Local image does not match its configured immutable identity")
    return {"verified": True, "image": image, "local_image_id": item["Id"], "publisher_signature_verified": False}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("record")
    create.add_argument("--root", type=Path, required=True)
    create.add_argument("--kind", choices=["source", "model", "helpers"], required=True)
    create.add_argument("--label", required=True)
    create.add_argument("--output", type=Path, required=True)
    check = commands.add_parser("verify")
    check.add_argument("--root", type=Path, required=True)
    check.add_argument("--manifest", type=Path, required=True)
    check.add_argument("--kind", choices=["source", "model", "helpers"])
    image = commands.add_parser("verify-image")
    image.add_argument("--image", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "record":
            value = record(args.root, args.kind, args.label)
            descriptor = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o444)
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(value, handle, indent=2)
                handle.write("\n")
            result = {"recorded": True, "kind": args.kind, "files": len(value["files"]), "trust": value["trust"], "publisher_authentication_established": False}
        elif args.command == "verify":
            result = verify(args.root, args.manifest, args.kind)
        else:
            result = verify_image(args.image)
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        print("Artifact verification failed; check the reviewed manifest, immutable pins and local files.", file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
