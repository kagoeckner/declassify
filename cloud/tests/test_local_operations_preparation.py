"""Prepared host operations are gated and local verification reports its scope."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec); spec.loader.exec_module(value)
    return value


ops = module("prepared_host_operations", ROOT / "deploy/host_operations.py")
local = module("repeatable_local_checks", ROOT / "scripts/local_security_check.py")


def env_file(tmp_path, **updates):
    values = {"DECLASSIFY_STATE_DIR": "/srv/declassify", "DECLASSIFY_MODEL_STATE_DIR": "/srv/model",
              "DECLASSIFY_APP_IMAGE": "sha256:" + "a" * 64, "AEGIS_PUBLIC_ORIGIN": "https://example.test",
              "AEGIS_ENABLE_EXPERIMENTAL_GUIDANCE": "false", **updates}
    p = tmp_path / "deployment.env"
    p.write_text("\n".join(f"{key}={value}" for key, value in values.items()) + "\n")
    return p


def test_default_host_plan_does_not_load_private_files_or_execute_commands(monkeypatch, capsys):
    monkeypatch.setattr(ops, "run", lambda *a, **k: pytest.fail("Plan ran a host command"))
    monkeypatch.setattr(ops, "load_config", lambda *a, **k: pytest.fail("Plan read a host config"))
    assert ops.main(["start-core", "--config", "/absent/private-config.json"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["mode"] == "plan_only" and not result["mutations_performed"]
    assert len(result["metadata_rule_plan"]) == 6


def test_apply_requires_root_without_issuing_commands(monkeypatch):
    monkeypatch.setattr(ops.os, "geteuid", lambda: 1000)
    monkeypatch.setattr(ops, "run", lambda *a, **k: pytest.fail("Unprivileged apply ran a command"))
    with pytest.raises(ops.OperationError):
        ops.apply_action("metadata-prepare", None)


@pytest.mark.parametrize("updates", [
    {"AEGIS_PUBLIC_ORIGIN": "http://example.test"},
    {"AEGIS_PUBLIC_ORIGIN": "https://user:secret@example.test"},
    {"DECLASSIFY_APP_IMAGE": "latest"},
    {"DECLASSIFY_STATE_DIR": "/srv/../other"},
    {"AEGIS_ENABLE_EXPERIMENTAL_GUIDANCE": "true"},
    {"UNREVIEWED": "setting"},
    {"DECLASSIFY_STATE_DIR": "$(unreviewed-command)"},
])
def test_prepared_environment_refuses_unsafe_or_unaccepted_settings(tmp_path, updates):
    with pytest.raises(ops.OperationError):
        ops.load_environment(env_file(tmp_path, **updates), enforce_permissions=False)


@pytest.mark.parametrize("preexisting_bypass", [False, True])
def test_firewall_prepare_is_idempotent_and_checks_both_families(monkeypatch, preexisting_bypass):
    chains = set(); rules = {}; mutations = []
    if preexisting_bypass:
        for family, destination in ops.METADATA:
            chains.add(family)
            rules[(family, "DOCKER-USER")] = [("DOCKER-USER", "-j", "RETURN"), ("DOCKER-USER", "-d", destination, "-j", "REJECT")]
            rules[(family, "FORWARD")] = [("FORWARD", "-j", "ACCEPT"), ("FORWARD", "-j", "DOCKER-USER")]
    def fake(command, check=True):
        family = command[0]
        output = ""
        if "-S" in command:
            chain = command[-1]
            exists = chain == "FORWARD" or family in chains
            output = "\n".join(" ".join(["-A", *rule]) for rule in rules.get((family, chain), []))
        elif "-N" in command:
            chains.add(family); mutations.append(command); exists = True
        elif "-C" in command:
            tail = command[command.index("-C") + 1:]
            exists = tuple(tail) in rules.get((family, tail[0]), [])
        elif "-I" in command:
            tail = command[command.index("-I") + 1:]; tail.pop(1)
            rules.setdefault((family, tail[0]), []).insert(0, tuple(tail)); mutations.append(command); exists = True
        else: pytest.fail("Unexpected host command")
        if check and not exists: raise ops.OperationError("Required rule absent")
        return SimpleNamespace(returncode=0 if exists else 1, stdout=output)
    monkeypatch.setattr(ops, "run", fake)
    if preexisting_bypass:
        with pytest.raises(ops.OperationError, match="precede"):
            ops.check_metadata()
    ops.prepare_metadata(); first = len(mutations)
    ops.prepare_metadata(); ops.check_metadata()
    assert first == (4 if preexisting_bypass else 6) and len(mutations) == first
    assert {family for family, _ in rules} == {"iptables", "ip6tables"}
    if preexisting_bypass:
        assert all(("DOCKER-USER", "-j", "RETURN") in rules[(family, "DOCKER-USER")] for family, _ in ops.METADATA)
        assert all(("FORWARD", "-j", "ACCEPT") in rules[(family, "FORWARD")] for family, _ in ops.METADATA)


def test_core_start_never_starts_proxy_when_readiness_fails(monkeypatch):
    commands = []
    monkeypatch.setattr(ops.os, "geteuid", lambda: 0)
    monkeypatch.setattr(ops, "checked_host", lambda c: {})
    monkeypatch.setattr(ops, "run", lambda command, **kw: commands.append(command))
    monkeypatch.setattr(ops, "core_ready", lambda c: False)
    monkeypatch.setattr(ops.time, "sleep", lambda _: None)
    config = {"release_dir": "/reviewed/release", "env_file": "/reviewed/env"}
    with pytest.raises(ops.OperationError, match="proxy was not started"):
        ops.apply_action("start-core", config)
    assert len(commands) == 2 and commands[0][-2:] == ["stop", "proxy"] and commands[1][-1] == "app"
    assert all("vllm" not in command for command in commands)


def test_core_and_optional_model_start_separately_after_host_gates(monkeypatch):
    commands = []; gates = []
    monkeypatch.setattr(ops.os, "geteuid", lambda: 0)
    monkeypatch.setattr(ops, "checked_host", lambda c: gates.append("checked"))
    monkeypatch.setattr(ops, "run", lambda command, **kw: commands.append(command))
    monkeypatch.setattr(ops, "core_ready", lambda c: True)
    config = {"release_dir": "/reviewed/release", "env_file": "/reviewed/env"}
    ops.apply_action("start-core", config)
    assert [command[-1] for command in commands] == ["proxy", "app", "proxy"]
    ops.apply_action("start-model", config)
    assert commands[-1][-1] == "vllm" and gates == ["checked", "checked"]
    assert all("--no-deps" in command for command in commands if "up" in command)


def test_expired_certificate_cannot_prevent_stopping_only_the_project_stack(monkeypatch):
    commands = []
    monkeypatch.setattr(ops.os, "geteuid", lambda: 0)
    monkeypatch.setattr(ops, "protected", lambda path, **kw: Path(path))
    monkeypatch.setattr(ops, "load_environment", lambda path: {})
    monkeypatch.setattr(ops, "checked_host", lambda c: pytest.fail("Stop required startup/certificate gate"))
    monkeypatch.setattr(ops, "run", lambda command, **kw: commands.append(command))
    config = {"release_dir": "/reviewed/release", "env_file": "/reviewed/env"}
    ops.apply_action("stop-core", config); ops.apply_action("stop-model", config)
    assert commands[0][-3:] == ["stop", "proxy", "app"]
    assert commands[1][-2:] == ["stop", "vllm"]
    assert all("--project-name" in command and "down" not in command for command in commands)


def test_proxy_certificate_reload_recreates_individual_file_mounts(monkeypatch):
    commands = []
    monkeypatch.setattr(ops.os, "geteuid", lambda: 0)
    monkeypatch.setattr(ops, "checked_host", lambda c: {})
    monkeypatch.setattr(ops, "core_ready", lambda c: True)
    monkeypatch.setattr(ops, "run", lambda command, **kw: commands.append(command))
    ops.apply_action("reload-proxy", {"release_dir": "/reviewed/release", "env_file": "/reviewed/env"})
    assert commands[0][-3:] == ["--force-recreate", "--no-deps", "proxy"]


def test_proxy_reload_refuses_to_expose_an_unready_application(monkeypatch):
    monkeypatch.setattr(ops.os, "geteuid", lambda: 0)
    monkeypatch.setattr(ops, "checked_host", lambda c: {})
    monkeypatch.setattr(ops, "core_ready", lambda c: False)
    monkeypatch.setattr(ops, "run", lambda command, **kw: pytest.fail("An unready proxy was recreated"))
    with pytest.raises(ops.OperationError, match="not recreated"):
        ops.apply_action("reload-proxy", {"release_dir": "/reviewed/release", "env_file": "/reviewed/env"})


@pytest.fixture
def certificate(tmp_path):
    if not shutil.which("openssl"):
        pytest.skip("Local certificate checks require OpenSSL")
    cert, key = tmp_path / "cert.pem", tmp_path / "key.pem"
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
                    "-subj", "/CN=example.test", "-addext", "subjectAltName=DNS:example.test,IP:127.0.0.1",
                    "-keyout", str(key), "-out", str(cert)], check=True, capture_output=True)
    return cert, key


@pytest.mark.parametrize("origin", ["https://example.test", "https://127.0.0.1"])
def test_real_local_certificate_identity_key_expiry_and_trust(certificate, origin):
    cert, key = certificate
    result = ops.check_certificate(origin, cert, key, 3600, ca_file=cert, enforce_permissions=False)
    assert result["local_trust_chain_verified"] and result["key_matches"]
    assert result["remote_served_certificate_verified"] is False


@pytest.mark.parametrize("kind", ["wrong-host", "too-soon-expiry", "untrusted"])
def test_local_certificate_failures_are_rejected(certificate, kind):
    cert, key = certificate
    with pytest.raises(ops.OperationError):
        ops.check_certificate("https://wrong.test" if kind == "wrong-host" else "https://example.test", cert, key,
                              3 * 86400 if kind == "too-soon-expiry" else 3600,
                              ca_file=None if kind == "untrusted" else cert, enforce_permissions=False)


@pytest.mark.parametrize("extension", [None, "subjectAltName=DNS:wrong.test", "subjectAltName=IP:127.0.0.1"])
def test_common_name_cannot_replace_matching_dns_san(tmp_path, extension):
    if not shutil.which("openssl"):
        pytest.skip("Local certificate checks require OpenSSL")
    cert, key = tmp_path / "cert.pem", tmp_path / "key.pem"
    command = ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=example.test",
               "-keyout", str(key), "-out", str(cert)]
    if extension:
        command += ["-addext", extension]
    subprocess.run(command, check=True, capture_output=True)
    with pytest.raises(ops.OperationError):
        ops.check_certificate("https://example.test", cert, key, 3600, ca_file=cert, enforce_permissions=False)


def test_prepared_units_gate_docker_and_keep_model_optional():
    units = ROOT / "deploy/systemd"
    guard = (units / "docker-declassify-firewall.conf").read_text()
    assert "Requires=declassify-metadata-firewall.service" in guard
    core = (units / "declassify-core.service").read_text()
    assert "start-core --apply" in core and "declassify-model.service" not in core
    config = json.loads((ROOT / "deploy/compose.yaml").read_text())
    assert "vllm" not in config["services"]["app"].get("depends_on", {})
    assert all(item["restart"] == "on-failure" for item in config["services"].values())


def test_locks_compose_and_bundled_manifests_match_current_source():
    assert len(local.check_locks(ROOT)) >= 26
    assert local.check_compose(ROOT)["core_independent_of_inference"]
    assert local.check_manifests(ROOT)["verified_manifest_entries"] >= 100


def test_secret_pattern_check_never_prints_matched_value(tmp_path):
    for name in ("app", "scripts", "deploy"): (tmp_path / name).mkdir()
    secret = "AKIA" + "Q" * 16
    (tmp_path / "app/main.py").write_text(secret)
    result = local.check_secret_patterns(tmp_path)
    assert result["status"] == "failed" and result["files"] == ["app/main.py"]
    assert secret not in json.dumps(result)


def test_child_commands_clear_live_model_configuration(monkeypatch):
    monkeypatch.setenv("AEGIS_DATABASE_PATH", "/never/use/real.db")
    monkeypatch.setenv("AEGIS_VLLM_BASE_URL", "https://never-call.test")
    monkeypatch.setenv("AEGIS_VLLM_API_KEY", "private-value")
    monkeypatch.setenv("AWS_PROFILE", "never-use-cloud-profile")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "never-pass-cloud-credential")
    env = local.child_environment()
    assert "AEGIS_DATABASE_PATH" not in env and not env["AEGIS_VLLM_BASE_URL"]
    assert "private-value" not in json.dumps(env)
    assert "AWS_PROFILE" not in env and "AWS_ACCESS_KEY_ID" not in env
    assert env["AWS_EC2_METADATA_DISABLED"] == "true"


def test_container_checks_cannot_inherit_a_remote_docker_target(monkeypatch):
    monkeypatch.setenv("DOCKER_HOST", "tcp://remote-do-not-use.test:2376")
    monkeypatch.setenv("DOCKER_CONTEXT", "remote-context")
    monkeypatch.setenv("DOCKER_TLS_VERIFY", "1")
    monkeypatch.setenv("DOCKER_CERT_PATH", "/do-not-read/remote-certs")
    monkeypatch.setenv("DECLASSIFY_APP_IMAGE", "sha256:" + "a" * 64)
    monkeypatch.setattr(local.shutil, "which", lambda name: "/mock/" + name)
    commands = []
    def fake(command, **kwargs):
        commands.append((command, kwargs["env"]))
        return SimpleNamespace(returncode=0, stdout=json.dumps({"Results": []}))
    monkeypatch.setattr(local.subprocess, "run", fake)
    result = local.container_scan(ROOT)
    assert result["status"] == "pass" and result["images_scanned"] == 3
    assert len(commands) == 6
    for command, env in commands:
        assert env["DOCKER_HOST"] == "unix:///var/run/docker.sock"
        assert not {"DOCKER_CONTEXT", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH"} & env.keys()
        assert "remote-do-not-use" not in json.dumps(command) + json.dumps(env)
        if command[0] == "docker":
            assert command[1:3] == ["--host", "unix:///var/run/docker.sock"]


def test_advisory_results_fail_on_findings_or_unfinished_pagination():
    class Opener:
        def __init__(self, result): self.result = result
        def open(self, request, timeout):
            value = self
            class Response:
                def __enter__(self): return self
                def __exit__(self, *args): pass
                def read(self, size): return json.dumps(value.result).encode()
            return Response()
    packages = {"example": {"version": "1"}}
    assert local.check_advisories(packages, Opener({"results": [{}]}))["status"] == "pass"
    found = local.check_advisories(packages, Opener({"results": [{"vulns": [{"id": "GHSA-test-example"}]}]}))
    assert found["status"] == "failed"
    with pytest.raises(local.CheckError):
        local.check_advisories(packages, Opener({"results": [{"next_page_token": "more"}]}))


def test_offline_and_skipped_checks_are_incomplete_not_clean(monkeypatch, capsys):
    monkeypatch.setattr(local, "check_source", lambda root: {})
    monkeypatch.setattr(local, "check_locks", lambda root: {})
    monkeypatch.setattr(local, "check_compose", lambda root: {})
    monkeypatch.setattr(local, "check_manifests", lambda root: {})
    monkeypatch.setattr(local, "check_secret_patterns", lambda root: {})
    monkeypatch.setattr(local, "run_local_command", lambda command: {"status": "pass"})
    assert local.main(["--advisories", "offline", "--skip-tests"]) == 2
    report = json.loads(capsys.readouterr().out)
    assert report["local_contract"] == "incomplete"
    assert report["checks"]["python_advisories"]["status"] == "incomplete"
    assert report["checks"]["regression_tests"]["status"] == "incomplete"


def test_report_destination_is_reserved_privately_before_any_checks(tmp_path, monkeypatch):
    destination = tmp_path / "new-private-directory" / "report.json"
    def interrupted(root):
        assert destination.is_file()
        assert destination.stat().st_mode & 0o777 == 0o600
        assert destination.parent.stat().st_mode & 0o777 == 0o700
        assert json.loads(destination.read_text())["local_contract"] == "incomplete"
        raise KeyboardInterrupt
    monkeypatch.setattr(local, "check_source", interrupted)
    with pytest.raises(KeyboardInterrupt):
        local.main(["--output", str(destination)])
    report = json.loads(destination.read_text())
    assert report["phase"] == "running" and report["checks_completed"] is False


@pytest.mark.parametrize("kind", ["existing", "file-symlink", "parent-symlink", "shared-parent"])
def test_unsafe_report_destinations_fail_before_commands_or_network(tmp_path, monkeypatch, kind):
    private = tmp_path / "private"; private.mkdir(mode=0o700)
    destination = private / "report.json"
    original = tmp_path / "original"; original.write_text("must remain unchanged")
    if kind == "existing": destination.write_text("existing result")
    elif kind == "file-symlink": destination.symlink_to(original)
    elif kind == "parent-symlink":
        alias = tmp_path / "alias"; alias.symlink_to(private, target_is_directory=True); destination = alias / "report.json"
    else:
        private.chmod(0o755); (private / "unrelated.txt").write_text("unrelated")
    monkeypatch.setattr(local, "check_source", lambda root: pytest.fail("Unsafe report path reached heavy checks"))
    assert local.main(["--output", str(destination)]) == 1
    assert original.read_text() == "must remain unchanged"
    if kind == "existing": assert destination.read_text() == "existing result"
    if kind == "shared-parent": assert private.stat().st_mode & 0o777 == 0o755
