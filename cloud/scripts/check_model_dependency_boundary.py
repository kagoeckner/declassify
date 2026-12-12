#!/usr/bin/env python3
"""Read-only review guard for the dated private-model dependency containment.

Run as UID10002 in the existing model container. Supply the reviewed manifest and
sanitized Docker/weight-manifest observations as JSON arguments. Only stdlib and
distribution metadata/source are read: no vLLM/Torch import, inference, key read,
installation or mutation. A pass is scoped containment, not an advisory-free image.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.metadata as metadata
import json
import os
from pathlib import Path
import re
import stat


CHAT = "vllm/entrypoints/openai/chat_completion/api_router.py"
ENTRYPOINT = "/opt/declassify/helpers/model_entrypoint.py"


class BoundaryError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise BoundaryError(message)


def normalized(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def collect(manifest):
    distributions = {normalized(item.metadata["Name"]): item for item in metadata.distributions()}
    sources = {}
    for name, entry in manifest["sources"].items():
        path = (Path(name) if entry["distribution"] is None
                else distributions[entry["distribution"]].locate_file(name))
        require(not path.is_symlink(), "Reviewed source is a symlink: " + name)
        sources[name] = path.read_bytes().decode("utf-8")
    directories = {}
    for name in manifest["directories"]:
        path = Path(name)
        info = path.stat()
        directories[name] = {"uid": info.st_uid, "gid": info.st_gid,
            "mode": stat.S_IMODE(info.st_mode), "is_directory": stat.S_ISDIR(info.st_mode),
            "symlink": any(part.is_symlink() for part in (path, *path.parents)),
            "readonly": bool(os.statvfs(path).f_flag & os.ST_RDONLY)}
    plugins = sorted({(point.group, point.name, point.value)
                      for item in distributions.values() for point in item.entry_points
                      if point.group.startswith("vllm")})
    return {"sources": sources,
        "versions": {name: item.version for name, item in distributions.items()},
        "directories": directories, "uid": os.geteuid(),
        "readonly_root": bool(os.statvfs("/").f_flag & os.ST_RDONLY),
        "environment": {name: os.environ.get(name) for name in manifest["environment"]},
        "custom_model_script_absent": not Path("/opt/ml/model/model.py").exists()
            and not Path("/opt/ml/model/model.py").is_symlink(),
        "vllm_entrypoints": [list(point) for point in plugins]}


def imports(tree, module, name):
    return any(isinstance(node, ast.ImportFrom) and node.module == module
               and any(item.name == name and item.asname in {None, name} for item in node.names)
               for node in tree.body)


def calls(node, name):
    return any(isinstance(item, ast.Call) and isinstance(item.func, ast.Name)
               and item.func.id == name for item in ast.walk(node))


def stdlib_json_call(tree, name):
    standard_import = any(isinstance(node, ast.Import) and any(
        item.name == "json" and item.asname in {None, "json"} for item in node.names)
        for node in tree.body)
    return standard_import and any(isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name) and node.func.value.id == "json"
        and node.func.attr == name for node in ast.walk(tree))


def check_semantics(sources):
    trees = {name: ast.parse(text) for name, text in sources.items()}
    chat = trees[CHAT]
    require(imports(chat, "fastapi.responses", "JSONResponse"), "Chat JSONResponse import changed")
    require(not any(isinstance(node, ast.alias) and node.asname == "JSONResponse"
                    and node.name != "JSONResponse" for node in ast.walk(chat)),
            "Chat serializer alias changed")
    route = next((node for node in chat.body if isinstance(node, ast.AsyncFunctionDef)
                  and node.name == "create_chat_completion"), None)
    require(route is not None, "Chat handler changed")
    for kind in ("ChatCompletionResponse", "ErrorResponse"):
        branch = next((node for node in ast.walk(route) if isinstance(node, ast.If)
            and isinstance(node.test, ast.Call) and isinstance(node.test.func, ast.Name)
            and node.test.func.id == "isinstance" and len(node.test.args) == 2
            and isinstance(node.test.args[1], ast.Name) and node.test.args[1].id == kind), None)
        require(branch is not None and any(isinstance(node, ast.Return)
            and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name)
            and node.value.func.id == "JSONResponse" for node in branch.body),
            "Chat success/error response serializer changed: " + kind)
    require(not calls(route, "ORJSONResponse") and not calls(route, "create_json_response"),
            "Chat invokes an unreviewed serializer")
    require(imports(trees["fastapi/responses.py"], "starlette.responses", "JSONResponse"),
            "FastAPI JSONResponse re-export changed")
    require(stdlib_json_call(trees["starlette/responses.py"], "dumps"), "Response stdlib JSON encoding changed")
    require(stdlib_json_call(trees["starlette/requests.py"], "loads"), "Request stdlib JSON decoding changed")
    for name, tree in trees.items():
        if "/exception_handling/" in name or "/serve/middleware/" in name or name.endswith("elastic_ep/middleware.py"):
            require(not any(isinstance(node, ast.Name) and node.id in {"orjson", "ORJSONResponse"}
                            for node in ast.walk(tree)), "Middleware/error serializer changed: " + name)
    app = trees["vllm/entrypoints/launchers/app.py"]
    require(not any(isinstance(node, ast.keyword) and node.arg == "default_response_class"
                    for node in ast.walk(app)), "Application default serializer changed")
    assignments = [node for node in ast.walk(trees[ENTRYPOINT]) if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name)
                and target.value.id == "sys" and target.attr == "argv" for target in node.targets)]
    require(len(assignments) == 1 and isinstance(assignments[0].value, ast.List), "Model argv construction changed")
    constants = [item.value for item in assignments[0].value.elts if isinstance(item, ast.Constant)]
    require(constants == ["vllm.entrypoints.openai.api_server", "--model", "/model", "--served-model-name",
        "--dtype", "float32", "--max-model-len", "4096", "--max-num-seqs", "1",
        "--max-num-batched-tokens", "1024", "--kv-cache-memory-bytes", "268435456",
        "--enable-chunked-prefill", "--enforce-eager", "--host", "0.0.0.0", "--port", "8000",
        "--disable-uvicorn-access-log"], "Model task/options changed; review custom middleware and routes")


def validate(facts, manifest, host_scope):
    require(manifest.get("schema_version") == 1, "Unknown review manifest")
    require(facts["versions"] == manifest["versions"], "Installed dependency inventory changed")
    require(set(facts["sources"]) == set(manifest["sources"]), "Reviewed source set changed")
    for name, entry in manifest["sources"].items():
        digest = hashlib.sha256(facts["sources"][name].encode("utf-8")).hexdigest()
        require(digest == entry["sha256"], "Reviewed source digest changed: " + name)
    check_semantics(facts["sources"])
    require(facts["uid"] == 10002 and facts["readonly_root"] is True, "Model identity or read-only root changed")
    for name, details in facts["directories"].items():
        require(details["is_directory"] is True and details["symlink"] is False,
                "Unsafe cache/model directory type")
        if name == "/model":
            require((details["uid"], details["gid"], details["mode"], details["readonly"]) == (0, 10002, 0o750, True),
                    "Unsafe model mount permissions")
        else:
            require((details["uid"], details["gid"], details["mode"], details["readonly"]) == (10002, 10002, 0o700, False),
                    "Unsafe private cache permissions")
    require(facts["directories"] == manifest["directories"], "Cache/model directory ownership, mode, symlink or mount changed")
    require(facts["environment"] == manifest["environment"], "Offline/cache/debug/plugin environment changed")
    require(facts["custom_model_script_absent"] is True, "Hosting bootstrap custom model script appeared")
    require(facts["vllm_entrypoints"] == manifest["vllm_entrypoints"], "Model plugin entrypoints changed")
    require(host_scope == manifest["expected_host_scope"], "Operator-observed Docker/model scope changed")
    require(host_scope["published_ports"] == [] and host_scope["read_only_rootfs"] is True
            and host_scope["user"] == "10002:10002" and host_scope["model_mount_readonly"] is True,
            "Unsafe Docker boundary")
    require(all(host_scope[name] is True for name in ("reviewed_entrypoint", "empty_command",
                "no_new_privileges", "cap_drop_all")), "Reviewed launch or container security options changed")
    require(len(host_scope["networks"]) == 1 and host_scope["networks"][0]["internal"] is True,
            "Model network isolation changed")
    return {"passed": True, "status": "known_advisories_conditionally_contained",
        "review_id": manifest["review_id"], "installed_distributions": len(facts["versions"]),
        "reviewed_source_files": len(facts["sources"]), "matching_advisory_records": 37,
        "chat_serialization": "explicit JSONResponse using standard-library JSON",
        "private_directory_and_readonly_mount_checks_passed": True,
        "host_scope_basis": "validated operator-supplied Docker and weight-manifest observations",
        "known_vulnerable_packages_remain_installed": True,
        "model_called": False, "runtime_mutations": False,
        "scope": "Configured nonstreaming chat only; not all endpoints, an OS/image scan or absence of vulnerabilities."}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest-json", required=True)
    parser.add_argument("--host-scope-json", required=True)
    args = parser.parse_args(argv)
    try:
        manifest = json.loads(args.manifest_json)
        result = validate(collect(manifest), manifest, json.loads(args.host_scope_json))
    except (BoundaryError, OSError, ValueError, KeyError, TypeError, StopIteration, SyntaxError):
        print(json.dumps({"passed": False, "status": "review_required",
                          "runtime_mutations": False, "model_called": False}))
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
