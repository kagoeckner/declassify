"""Containment drift fixtures and the actual app's fixed private-chat adapter."""
from __future__ import annotations

import copy
import hashlib
import importlib.util
from pathlib import Path

import pytest

from app import inference
from test_inference import EXCERPT, QUESTION, config, transport


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("model_boundary", ROOT / "scripts/check_model_dependency_boundary.py")
boundary = importlib.util.module_from_spec(spec)
spec.loader.exec_module(boundary)


@pytest.fixture
def reviewed():
    # These are source-only fixtures, never imported as serving/model modules.
    sources = {
        boundary.CHAT: '''from fastapi.responses import JSONResponse, StreamingResponse
async def create_chat_completion(request, raw_request):
    generator = await handler.create_chat_completion(request, raw_request)
    if isinstance(generator, ErrorResponse):
        return JSONResponse(content=generator.model_dump(), status_code=400)
    elif isinstance(generator, ChatCompletionResponse):
        return JSONResponse(content=generator.model_dump())
    return StreamingResponse(generator)
''',
        "fastapi/responses.py": "from starlette.responses import JSONResponse\n",
        "starlette/responses.py": "import json\nclass JSONResponse:\n def render(self, content): return json.dumps(content).encode()\n",
        "starlette/requests.py": "import json\nclass Request:\n async def json(self): return json.loads(await self.body())\n",
        "vllm/entrypoints/launchers/app.py": "def build_app(): return FastAPI(lifespan=lifespan)\n",
        "vllm/entrypoints/serve/middleware/authenticate.py": "from starlette.responses import JSONResponse\n",
        boundary.ENTRYPOINT: (ROOT / "deploy/model_entrypoint.py").read_text(),
    }
    dirs = {name: {"uid": 0 if name == "/model" else 10002, "gid": 10002,
            "mode": 0o750 if name == "/model" else 0o700, "is_directory": True,
            "symlink": False, "readonly": name == "/model"} for name in ("/tmp", "/model")}
    host = {"configured_image": "pinned-image", "user": "10002:10002", "read_only_rootfs": True,
            "published_ports": [], "networks": [{"name": "private-inference", "internal": True}],
            "model_mount_readonly": True, "model": inference.SELECTED_MODEL,
            "reviewed_entrypoint": True, "empty_command": True, "no_new_privileges": True, "cap_drop_all": True,
            "model_revision": "7ae557604adf67be50417f59c2c2f167def9a775"}
    facts = {"sources": sources, "versions": {"vllm": "reviewed", "orjson": "known-vulnerable"},
             "directories": dirs, "uid": 10002, "readonly_root": True, "vllm_entrypoints": [],
             "environment": {"CUSTOM_PRE_PROCESS": None}, "custom_model_script_absent": True}
    manifest = {"schema_version": 1, "review_id": "fixture-review", "versions": copy.deepcopy(facts["versions"]),
                "sources": {name: {"sha256": hashlib.sha256(text.encode()).hexdigest()}
                            for name, text in sources.items()}, "directories": copy.deepcopy(dirs),
                "environment": copy.deepcopy(facts["environment"]), "vllm_entrypoints": [],
                "expected_host_scope": copy.deepcopy(host)}
    return facts, manifest, host


def test_reviewed_boundary_reports_containment_and_keeps_known_advisories_visible(reviewed):
    report = boundary.validate(*reviewed)
    assert report["passed"] is True
    assert report["known_vulnerable_packages_remain_installed"] is True
    assert report["status"] == "known_advisories_conditionally_contained"
    assert report["model_called"] is report["runtime_mutations"] is False


@pytest.mark.parametrize("change", ["chat_alias", "chat_success", "chat_error", "stdlib_render",
                                    "default_response", "custom_argv", "source_bytes"])
def test_serializer_or_serving_scope_changes_require_new_review_even_with_rebased_digest(reviewed, change):
    facts, manifest, host = reviewed
    if change == "chat_alias":
        name = boundary.CHAT
        facts["sources"][name] = facts["sources"][name].replace("JSONResponse, StreamingResponse", "ORJSONResponse as JSONResponse, StreamingResponse")
    elif change in {"chat_success", "chat_error"}:
        name = boundary.CHAT
        target = ("return JSONResponse(content=generator.model_dump())" if change == "chat_success"
                  else "return JSONResponse(content=generator.model_dump(), status_code=400)")
        facts["sources"][name] = facts["sources"][name].replace(target, "return create_json_response(generator)")
    elif change == "stdlib_render":
        name = "starlette/responses.py"
        facts["sources"][name] = facts["sources"][name].replace("json.dumps(content)", "orjson.dumps(content)")
    elif change == "default_response":
        name = "vllm/entrypoints/launchers/app.py"
        facts["sources"][name] = facts["sources"][name].replace("lifespan=lifespan", "lifespan=lifespan, default_response_class=ORJSONResponse")
    elif change == "custom_argv":
        name = boundary.ENTRYPOINT
        facts["sources"][name] = facts["sources"][name].replace('"--enforce-eager"', '"--middleware", "custom.Hook", "--enforce-eager"')
    else:
        name = boundary.CHAT
        facts["sources"][name] += "\n# unreviewed source change\n"
    if change != "source_bytes":
        manifest["sources"][name]["sha256"] = hashlib.sha256(facts["sources"][name].encode()).hexdigest()
    with pytest.raises(boundary.BoundaryError):
        boundary.validate(facts, manifest, host)


@pytest.mark.parametrize("change", ["owner", "mode", "symlink", "writable_root", "writable_model",
    "plugin", "hook", "model_script", "public_port", "external_network", "model", "revision", "inventory",
    "entrypoint", "command", "privileges", "capabilities"])
def test_cache_hooks_network_and_model_scope_drift_fail_closed(reviewed, change):
    facts, manifest, host = reviewed
    if change == "owner": facts["directories"]["/tmp"]["uid"] = 10001
    elif change == "mode": facts["directories"]["/tmp"]["mode"] = 0o777
    elif change == "symlink": facts["directories"]["/tmp"]["symlink"] = True
    elif change == "writable_root": facts["readonly_root"] = False
    elif change == "writable_model": facts["directories"]["/model"]["readonly"] = False
    elif change == "plugin": facts["vllm_entrypoints"] = [["vllm.endpoint_plugins", "new", "new:hook"]]
    elif change == "hook": facts["environment"]["CUSTOM_PRE_PROCESS"] = "new:hook"
    elif change == "model_script": facts["custom_model_script_absent"] = False
    elif change == "public_port": host["published_ports"] = [8000]
    elif change == "external_network": host["networks"][0]["internal"] = False
    elif change == "model": host["model"] = "another-model"
    elif change == "revision": host["model_revision"] = "unreviewed"
    elif change == "entrypoint": host["reviewed_entrypoint"] = False
    elif change == "command": host["empty_command"] = False
    elif change == "privileges": host["no_new_privileges"] = False
    elif change == "capabilities": host["cap_drop_all"] = False
    else: facts["versions"]["orjson"] = "unreviewed"
    with pytest.raises(boundary.BoundaryError):
        boundary.validate(facts, manifest, host)


def test_actual_chat_adapter_keeps_reviewed_nonstreaming_endpoint_and_fixed_json_shape(config, transport):
    answer = inference.generate_chat_answer(EXCERPT, QUESTION, [], config=config)
    assert answer.output
    endpoint, call = transport.calls[0]
    assert endpoint == "http://vllm:8000/v1/chat/completions"
    assert call["allow_redirects"] is False
    payload = call["json"]
    assert set(payload) == {"model", "messages", "temperature", "max_tokens", "stream"}
    assert payload["stream"] is False and payload["model"] == inference.SELECTED_MODEL
    assert payload["max_tokens"] == inference.MAX_CHAT_OUTPUT_TOKENS
    assert all(set(message) == {"role", "content"} and isinstance(message["content"], str)
               for message in payload["messages"])
