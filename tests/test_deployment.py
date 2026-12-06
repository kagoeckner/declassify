"""Offline deployment boundary and artifact-integrity regression checks."""

import importlib.util
import json
from pathlib import Path
import shutil

import pytest

from app.settings import Settings


ROOT = Path(__file__).resolve().parents[1]


def load_script(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


artifacts = load_script("deployment_artifacts", ROOT / "scripts/verify_artifacts.py")
proxy = load_script("deployment_proxy", ROOT / "deploy/render_proxy_config.py")


def manifest_file(tmp_path, value):
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(value))
    return path


def test_model_baseline_detects_changes_added_code_and_symlinks(tmp_path):
    model = tmp_path / "model"
    model.mkdir()
    for name in artifacts.MODEL_REQUIRED:
        (model / name).write_bytes(b"synthetic artifact fixture")
    value = artifacts.record(model, "model", "Synthetic test baseline; no real model")
    path = manifest_file(tmp_path, value)
    assert artifacts.verify(model, path, "model")["verified"]
    (model / "config.json").write_text("changed")
    with pytest.raises(artifacts.ArtifactError):
        artifacts.verify(model, path, "model")
    (model / "config.json").write_bytes(b"synthetic artifact fixture")
    (model / "unreviewed.py").write_text("pass")
    with pytest.raises(artifacts.ArtifactError):
        artifacts.verify(model, path, "model")
    (model / "unreviewed.py").unlink()
    (model / "config.json").unlink()
    (model / "config.json").symlink_to(tmp_path / "manifest.json")
    with pytest.raises(artifacts.ArtifactError):
        artifacts.verify(model, path, "model")


def test_source_baseline_excludes_real_runtime_but_covers_runtime_named_code(tmp_path):
    source = tmp_path / "source"
    for name in ("app/main.py", "app/settings.py", "app/runtime/handler.py", "scripts/verify_artifacts.py", "data/evaluation_cases.json", "data/runtime/cloud.db", ".env"):
        target = source / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("synthetic fixture")
    value = artifacts.record(source, "source", "Test release")
    names = {entry["path"] for entry in value["files"]}
    assert "data/runtime/cloud.db" not in names and ".env" not in names
    assert "app/runtime/handler.py" in names and "data/evaluation_cases.json" in names
    path = manifest_file(tmp_path, value)
    assert artifacts.verify(source, path, "source")["verified"]
    (source / "app/runtime/handler.py").write_text("unreviewed change")
    with pytest.raises(artifacts.ArtifactError):
        artifacts.verify(source, path, "source")


def test_manifest_cannot_escape_root_or_duplicate_paths(tmp_path):
    model = tmp_path / "model"
    model.mkdir()
    for name in artifacts.MODEL_REQUIRED:
        (model / name).write_text("fixture")
    value = artifacts.record(model, "model", "Test baseline")
    value["files"].append(dict(value["files"][0]))
    with pytest.raises(artifacts.ArtifactError):
        artifacts.verify(model, manifest_file(tmp_path, value), "model")
    value["files"][-1]["path"] = "../outside"
    (tmp_path / "outside").write_text("fixture")
    with pytest.raises(artifacts.ArtifactError):
        artifacts.verify(model, manifest_file(tmp_path, value), "model")


def test_dedicated_model_helper_release_is_complete_and_checked(tmp_path):
    helpers = tmp_path / "helpers"
    helpers.mkdir()
    for name in artifacts.HELPER_FILES:
        (helpers / name).write_text("# Synthetic fixture\n")
    value = artifacts.record(helpers, "helpers", "Reviewed helper test fixture")
    path = manifest_file(tmp_path, value)
    assert artifacts.verify(helpers, path, "helpers")["files"] == 3
    (helpers / "model_entrypoint.py").write_text("changed")
    with pytest.raises(artifacts.ArtifactError):
        artifacts.verify(helpers, path, "helpers")


def test_compose_publishes_only_proxy_and_separates_inference_network():
    config = json.loads((ROOT / "deploy/compose.yaml").read_text())
    services = config["services"]
    assert set(services) == {"proxy", "app", "vllm"}
    assert services["proxy"]["ports"] == ["${DECLASSIFY_HTTP_PORT:-80}:8080", "${DECLASSIFY_HTTPS_PORT:-443}:8443"]
    assert "ports" not in services["app"] and "ports" not in services["vllm"]
    assert set(services["vllm"]["networks"]) == {"inference"}
    assert "edge" not in services["app"]["networks"]
    assert config["networks"]["front"]["internal"] and config["networks"]["inference"]["internal"]
    assert len({service["user"] for service in services.values()}) == 3
    for service in services.values():
        assert service["read_only"] and service["cap_drop"] == ["ALL"]
        assert "no-new-privileges:true" in service["security_opt"]
        assert service["pull_policy"] == "never" and "privileged" not in service
        assert not any("docker.sock" in str(volume) for volume in service.get("volumes", []))
    assert services["vllm"]["mem_limit"] == "6g" and services["vllm"]["cpus"] == 2
    assert "mem_limit" not in services["app"] and "mem_limit" not in services["proxy"]
    assert "AEGIS_VLLM_API_KEY" not in services["app"]["environment"]
    assert services["app"]["environment"]["AEGIS_VLLM_API_KEY_FILE"] == "/run/secrets/vllm-api-key"
    assert all(volume.get("read_only") for volume in services["vllm"]["volumes"])


def test_triton_native_launcher_uses_only_a_private_executable_cache_mount():
    """The CPU launcher cannot dlopen its .so from Docker's noexec /tmp."""
    services = json.loads((ROOT / "deploy/compose.yaml").read_text())["services"]
    model = services["vllm"]
    cache = model["environment"]["TRITON_CACHE_DIR"]
    assert model["environment"]["TMPDIR"] == cache
    mounts = {
        target: set(options.split(","))
        for target, options in (entry.split(":", 1) for entry in model["tmpfs"])
    }
    assert cache != "/tmp" and not cache.startswith("/tmp/")
    assert mounts[cache] == {"uid=10002", "gid=10002", "mode=0700", "exec"}
    assert mounts["/tmp"] == {"uid=10002", "gid=10002", "mode=0700"}
    assert {target for target, options in mounts.items() if "exec" in options} == {cache}
    for name in ("app", "proxy"):
        assert all("exec" not in entry.split(":", 1)[1].split(",") for entry in services[name]["tmpfs"])


@pytest.mark.parametrize("origin", ["https://example.test", "https://localhost:8443", "https://[::1]:8443"])
def test_proxy_preserves_host_authority_and_fixed_https_redirect(origin):
    rendered = proxy.render(origin)
    assert "proxy_set_header Host $http_host;" in rendered
    assert "proxy_set_header X-Forwarded-For $remote_addr;" in rendered
    assert "return 308 " + origin + "$request_uri;" in rendered
    assert "ssl_protocols TLSv1.2 TLSv1.3;" in rendered
    assert "@@" not in rendered


@pytest.mark.parametrize("origin", ["http://example.test", "https://user:secret@example.test", "https://example.test/path", "https://example.test?x=1", "https://example.test#fragment", "https://example.test;return 200", "https://bad host", "https://example.test:99999"])
def test_proxy_rejects_untrusted_configuration_injection(origin):
    with pytest.raises(ValueError):
        proxy.render(origin)


def test_readonly_secret_file_is_loaded_without_repr_disclosure(tmp_path):
    secret = "synthetic-model-key-2026-never-a-real-key"
    path = tmp_path / "model-key"
    path.write_text(secret + "\n")
    path.chmod(0o440)
    config = Settings(vllm_api_key="", vllm_api_key_file=path)
    assert config.vllm_api_key == secret
    assert secret not in repr(config) and str(path) not in repr(config)
    with pytest.raises(ValueError):
        Settings(vllm_api_key=secret, vllm_api_key_file=path)


@pytest.mark.parametrize("kind", ["writable", "world_readable", "symlink", "empty", "multiline", "directory"])
def test_secret_files_fail_closed(tmp_path, kind):
    target = tmp_path / "secret"
    target.write_text("synthetic-model-key-2026-never-a-real-key\n")
    target.chmod(0o400)
    path = target
    if kind == "writable":
        target.chmod(0o600)
    elif kind == "world_readable":
        target.chmod(0o444)
    elif kind == "symlink":
        path = tmp_path / "link"
        path.symlink_to(target)
    elif kind == "empty":
        target.chmod(0o600)
        target.write_text("")
        target.chmod(0o400)
    elif kind == "multiline":
        target.chmod(0o600)
        target.write_text("one\ntwo\n")
        target.chmod(0o400)
    elif kind == "directory":
        path = tmp_path
    with pytest.raises(ValueError):
        Settings(vllm_api_key="", vllm_api_key_file=path)


@pytest.mark.parametrize("origin", ["http://example.test", "https://user:secret@example.test", "https://example.test/path", "https://example.test:99999", "https://bad host"])
def test_production_origin_is_a_single_https_authority(origin):
    with pytest.raises(ValueError):
        Settings(environment="production", secure_cookies=True, demo_mode=False, public_origin=origin).validate()


def test_evaluation_input_is_shipped_in_the_app_image():
    dockerfile = (ROOT / "deploy/Dockerfile.app").read_text()
    assert "COPY data/evaluation_cases.json ./data/evaluation_cases.json" in dockerfile
    assert "--require-hashes" in dockerfile and "--only-binary=:all:" in dockerfile
