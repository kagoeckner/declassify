#!/usr/bin/env python3
"""Prepared single-host operations. Plan is the default; apply is explicit.

No AWS API, certificate issuance, image pull, model download, host shutdown or
database restoration is performed here. Install/run only during a separately
approved host window. Configuration and release files must be root-controlled.
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time
from urllib.parse import urlsplit


class OperationError(ValueError):
    pass


ENV_KEYS = {"DECLASSIFY_STATE_DIR", "DECLASSIFY_MODEL_STATE_DIR", "DECLASSIFY_APP_IMAGE", "AEGIS_PUBLIC_ORIGIN",
            "DECLASSIFY_HTTP_PORT", "DECLASSIFY_HTTPS_PORT", "AEGIS_ENABLE_EXPERIMENTAL_GUIDANCE", "AEGIS_ENABLE_DEMO_RESET"}
METADATA = (("iptables", "169.254.169.254/32"), ("ip6tables", "fd00:ec2::254/128"))


def run(argv, *, check=True):
    env = os.environ.copy()
    for key in ("DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH", "COMPOSE_FILE", "COMPOSE_PROFILES", "COMPOSE_PROJECT_NAME"):
        env.pop(key, None)
    result = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=180, env=env)
    if check and result.returncode:
        raise OperationError("A required local host command failed")
    return result


def protected(path, *, directory=False, private=False, owners=(0,)):
    path = Path(path)
    if not path.is_absolute():
        raise OperationError("Host paths must be absolute")
    current = Path(path.anchor)
    for part in path.parts[1:]:
        current /= part
        if current.is_symlink():
            raise OperationError("Host configuration paths must not contain symlinks")
    details = path.stat()
    if details.st_uid not in owners or stat.S_IMODE(details.st_mode) & 0o022:
        raise OperationError("Host inputs must be root-owned and not group/world writable")
    if directory and not stat.S_ISDIR(details.st_mode) or not directory and (not stat.S_ISREG(details.st_mode) or details.st_nlink != 1):
        raise OperationError("Host input has the wrong file type")
    if private and stat.S_IMODE(details.st_mode) & 0o077:
        raise OperationError("The host operations config/environment must be private")
    return path


def load_config(path, *, enforce_permissions=True):
    path = protected(path, private=True) if enforce_permissions else Path(path)
    value = json.loads(path.read_text())
    if not isinstance(value, dict) or set(value) != {"release_dir", "env_file", "minimum_certificate_seconds"}:
        raise OperationError("Unknown or missing host operation settings")
    if type(value["minimum_certificate_seconds"]) is not int or value["minimum_certificate_seconds"] < 3600:
        raise OperationError("Certificate margin must be at least one hour")
    for key in ("release_dir", "env_file"):
        if not isinstance(value[key], str) or not Path(value[key]).is_absolute() or ".." in Path(value[key]).parts:
            raise OperationError("A normalized absolute host path is required")
    return value


def load_environment(path, *, enforce_permissions=True):
    path = protected(path, private=True) if enforce_permissions else Path(path)
    values = {}
    for line in path.read_text().splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, separator, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if not separator or key not in ENV_KEYS or key in values or not value or any(character in value for character in ("$", "`", "\x00")):
            raise OperationError("Deployment environment must contain only explicit approved settings")
        if value[0:1] in {"'", '"'}:
            if len(value) < 2 or value[-1] != value[0]:
                raise OperationError("Malformed environment quoting")
            value = value[1:-1]
        values[key] = value
    if not {"DECLASSIFY_STATE_DIR", "DECLASSIFY_MODEL_STATE_DIR", "DECLASSIFY_APP_IMAGE", "AEGIS_PUBLIC_ORIGIN"} <= values.keys():
        raise OperationError("Required explicit deployment settings are missing")
    for key in ("DECLASSIFY_STATE_DIR", "DECLASSIFY_MODEL_STATE_DIR"):
        if not Path(values[key]).is_absolute() or ".." in Path(values[key]).parts:
            raise OperationError("State paths must be normalized and absolute")
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", values["DECLASSIFY_APP_IMAGE"]):
        raise OperationError("A reviewed immutable local application image ID is required")
    parsed = urlsplit(values["AEGIS_PUBLIC_ORIGIN"])
    try:
        valid = parsed.scheme == "https" and parsed.hostname and parsed.username is None and parsed.password is None and parsed.path in {"", "/"} and not parsed.query and not parsed.fragment and (parsed.port is None or 1 <= parsed.port <= 65535)
    except ValueError:
        valid = False
    if not valid or any(character.isspace() for character in values["AEGIS_PUBLIC_ORIGIN"]):
        raise OperationError("A single certificate-matching HTTPS origin is required")
    if values.get("AEGIS_ENABLE_EXPERIMENTAL_GUIDANCE", "false").lower() != "false":
        raise OperationError("This prepared deployment keeps unaccepted guidance disabled")
    if values.get("AEGIS_ENABLE_DEMO_RESET", "false").lower() not in {"true", "false"}:
        raise OperationError("Demo reset must be explicitly enabled or disabled")
    return values


def metadata_commands(action):
    commands = []
    for binary, destination in METADATA:
        base = [binary, "-w", "5", "-t", "filter"]
        if action == "prepare":
            commands += [base + ["-N", "DOCKER-USER"], base + ["-I", "DOCKER-USER", "1", "-d", destination, "-j", "REJECT"], base + ["-I", "FORWARD", "1", "-j", "DOCKER-USER"]]
        elif action == "check":
            commands += [base + ["-C", "DOCKER-USER", "-d", destination, "-j", "REJECT"]]
        else:
            raise OperationError("Unknown firewall operation")
    return commands


def prepare_metadata():
    for binary, destination in METADATA:
        base = [binary, "-w", "5", "-t", "filter"]
        if run(base + ["-S", "DOCKER-USER"], check=False).returncode:
            run(base + ["-N", "DOCKER-USER"])
        rule = ["-A", "DOCKER-USER", "-d", destination, "-j", "REJECT"]
        if not leading_rule(base, "DOCKER-USER", rule):
            run(base + ["-I", "DOCKER-USER", "1", "-d", destination, "-j", "REJECT"])
        if not leading_rule(base, "FORWARD", ["-A", "FORWARD", "-j", "DOCKER-USER"]):
            run(base + ["-I", "FORWARD", "1", "-j", "DOCKER-USER"])
    check_metadata(require_forward_jump=False)


def leading_rule(base, chain, expected):
    result = run(base + ["-S", chain], check=False)
    rules = [line.split() for line in result.stdout.splitlines() if line.startswith("-A ")]
    return result.returncode == 0 and bool(rules) and rules[0][:len(expected)] == expected


def check_metadata(*, require_forward_jump=True):
    for command in metadata_commands("check"):
        run(command)
    for binary, destination in METADATA:
        if not leading_rule([binary, "-w", "5", "-t", "filter"], "DOCKER-USER", ["-A", "DOCKER-USER", "-d", destination, "-j", "REJECT"]):
            raise OperationError("Metadata denial must precede other user-chain rules")
    if require_forward_jump:
        # Docker's iptables backend must actually route forwarded traffic through
        # this chain. A native-nftables deployment needs separately reviewed rules.
        for binary, _ in METADATA:
            run([binary, "-w", "5", "-t", "filter", "-C", "FORWARD", "-j", "DOCKER-USER"])
            if not leading_rule([binary, "-w", "5", "-t", "filter"], "FORWARD", ["-A", "FORWARD", "-j", "DOCKER-USER"]):
                raise OperationError("The metadata user-chain hook must precede forward accepts")


def check_certificate(origin, certificate, key, margin, *, ca_file=None, enforce_permissions=True):
    certificate, key = Path(certificate), Path(key)
    if enforce_permissions:
        protected(certificate.parent, directory=True)
        protected(certificate, owners=(0, 10003))
        # The serving proxy owns the key; its root-only parent is not app-writable.
        info = key.lstat()
        if key.is_symlink() or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid not in {0, 10003} or info.st_gid not in {0, 10003} or stat.S_IMODE(info.st_mode) not in {0o400, 0o440, 0o600}:
            raise OperationError("Certificate key must be a private root/proxy-owned regular file")
    host = urlsplit(origin).hostname
    if not host:
        raise OperationError("Certificate host is missing")
    try:
        address = ipaddress.ip_address(host)
        host_option = "-checkip"
        verify_option = "-verify_ip"
    except ValueError:
        address = None
        host_option = "-checkhost"
        verify_option = "-verify_hostname"
    san_output = run(["openssl", "x509", "-in", str(certificate), "-noout", "-ext", "subjectAltName"]).stdout
    entries = [item.strip() for item in " ".join(san_output.splitlines()[1:]).split(",")]
    if address is None:
        if not any(entry.startswith("DNS:") for entry in entries):
            raise OperationError("A DNS subjectAltName is required; common-name fallback is not accepted")
    else:
        matching_ip = False
        for entry in entries:
            if entry.startswith("IP Address:"):
                try:
                    matching_ip |= ipaddress.ip_address(entry.removeprefix("IP Address:").strip()) == address
                except ValueError:
                    pass
        if not matching_ip:
            raise OperationError("A matching IP subjectAltName is required")
    run(["openssl", "x509", "-in", str(certificate), "-noout", host_option, host])
    run(["openssl", "x509", "-in", str(certificate), "-noout", "-checkend", str(margin)])
    verify = ["openssl", "verify", "-untrusted", str(certificate), verify_option, host]
    if ca_file:
        verify += ["-CAfile", str(ca_file)]
    run(verify + [str(certificate)])
    public = run(["openssl", "x509", "-in", str(certificate), "-pubkey", "-noout"]).stdout.strip()
    private_public = run(["openssl", "pkey", "-in", str(key), "-pubout"]).stdout.strip()
    if not public or public != private_public:
        raise OperationError("Certificate and private key do not match")
    return {"hostname_matches": True, "minimum_validity_seconds": margin, "key_matches": True,
            "local_trust_chain_verified": True, "remote_served_certificate_verified": False}


def compose_command(config):
    return ["docker", "--host", "unix:///var/run/docker.sock", "compose", "--project-name", "declassify",
            "--env-file", config["env_file"], "-f", str(Path(config["release_dir"]) / "deploy/compose.yaml")]


def checked_host(config):
    release = protected(config["release_dir"], directory=True)
    protected(release / "deploy/compose.yaml")
    values = load_environment(config["env_file"])
    state = protected(values["DECLASSIFY_STATE_DIR"], directory=True)
    check_metadata()
    check_certificate(values["AEGIS_PUBLIC_ORIGIN"], state / "tls/server.crt", state / "tls/server.key", config["minimum_certificate_seconds"])
    run(compose_command(config) + ["config", "--quiet"])
    return values


def core_ready(config):
    identifier = run(compose_command(config) + ["ps", "-q", "app"]).stdout.strip()
    if not re.fullmatch(r"[0-9a-f]{12,64}", identifier):
        raise OperationError("The application container identity is unavailable")
    status = run(["docker", "--host", "unix:///var/run/docker.sock", "inspect", "--format", "{{.State.Health.Status}}", identifier]).stdout.strip()
    return status == "healthy"


def apply_action(action, config):
    if os.geteuid() != 0:
        raise OperationError("Host apply operations require the approved host's root operator")
    if action == "metadata-prepare":
        prepare_metadata()
        return {"metadata_rules_prepared": True, "forward_jump_checked": False}
    command = compose_command(config)
    if action in {"stop-core", "stop-model"}:
        # An expired certificate or failed firewall must never prevent stopping
        # this stack. Retain trusted config/path checks without startup gates.
        protected(config["release_dir"], directory=True)
        protected(Path(config["release_dir"]) / "deploy/compose.yaml")
        load_environment(config["env_file"])
        run(command + ["stop", *( ["proxy", "app"] if action == "stop-core" else ["vllm"] )])
        return {"action": action, "completed": True, "aws_api_called": False, "certificate_issued": False}
    checked_host(config)
    if action == "start-core":
        # The prepared one-host workflow is a maintenance-window operation.
        # Existing public proxy must not serve a newly replaced, unready app.
        run(command + ["stop", "proxy"])
        run(command + ["up", "-d", "--no-deps", "app"])
        for _ in range(90):
            if core_ready(config):
                break
            time.sleep(2)
        else:
            raise OperationError("Application readiness failed; public proxy was not started")
        run(command + ["up", "-d", "--no-deps", "proxy"])
    elif action == "start-model":
        run(command + ["up", "-d", "--no-deps", "vllm"])
    elif action == "reload-proxy":
        # Individual-file bind mounts retain old inodes after an atomic file
        # replacement. Recreate rather than merely reload the proxy process.
        if not core_ready(config):
            raise OperationError("Application readiness failed; public proxy was not recreated")
        run(command + ["up", "-d", "--force-recreate", "--no-deps", "proxy"])
    elif action == "check":
        pass
    else:
        raise OperationError("Unknown host action")
    return {"action": action, "completed": True, "aws_api_called": False, "certificate_issued": False,
            "scope": "Existing local declassify stack only; actual remote browser/network checks still required"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["plan", "metadata-prepare", "check", "start-core", "start-model", "reload-proxy", "stop-core", "stop-model"], nargs="?", default="plan")
    parser.add_argument("--config", type=Path, default=Path("/etc/declassify/operations.json"))
    parser.add_argument("--apply", action="store_true", help="Explicit approved-host action; never used by local preparation/tests")
    args = parser.parse_args(argv)
    try:
        if not args.apply:
            print(json.dumps({"mode": "plan_only", "requested_action": args.action, "configuration": str(args.config),
                              "mutations_performed": False, "aws_api_called": False,
                              "metadata_rule_plan": metadata_commands("prepare"),
                              "notes": ["Root-controlled reviewed inputs and a separately approved AWS window are required for apply.",
                                        "The two-hour host shutdown guard is untouched.", "Certificate issuance/ingress changes and database rollback are operator tasks, not automatic actions."]}, indent=2))
            return 0
        if args.action == "plan":
            raise OperationError("Select an explicit action before apply")
        config = None if args.action == "metadata-prepare" else load_config(args.config)
        print(json.dumps(apply_action(args.action, config), indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        print("Host operation/check failed. Inspect the approved local service/configuration state; private command output was not printed.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
