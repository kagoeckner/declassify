#!/usr/bin/env python3
"""One bounded, real synthetic-excerpt request; stdlib only, run with sudo on EC2."""
import argparse
import contextlib
import datetime
import ipaddress
import json
import os
from pathlib import Path
import platform
import signal
import socket
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid

STATE = Path("/var/lib/cloud-final-model-proof")
CONTAINER = "cloud-final-model-proof"
NETWORK = "cloud-final-model-proof-internal"
EXCERPT = (
    "SYNTHETIC TRAINING RECORD. On October 2, the fictional Records Office "
    "reviewed a public outreach plan. The team scheduled an open meeting for "
    "October 16 and assigned Jordan Lee to prepare a one-page agenda. "
    "The office will review the agenda on October 9. No actual person or agency "
    "is described in this training example."
)


def bounded_integer(low, high):
    def convert(value):
        number = int(value)
        if not low <= number <= high:
            raise argparse.ArgumentTypeError(f"must be between {low} and {high}")
        return number
    return convert


@contextlib.contextmanager
def deadline(seconds):
    def expired(signum, frame):
        raise TimeoutError("HTTP operation exceeded its wall-clock deadline")
    old_handler = signal.signal(signal.SIGALRM, expired)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old_handler)


def docker_state():
    result = subprocess.run(["docker", "inspect", CONTAINER], capture_output=True,
                            text=True, check=True, timeout=10)
    item = json.loads(result.stdout)[0]
    if item["Config"].get("Labels", {}).get("cloud-final.component") != "model-proof":
        raise RuntimeError("Container name belongs to another workload")
    state = item["State"]
    return {"running": state["Running"], "exit_code": state["ExitCode"],
            "oom_killed": state["OOMKilled"], "pid": state["Pid"],
            "image_digest": item["Config"]["Image"],
            "memory_limit_bytes": item["HostConfig"]["Memory"],
            "port_bindings": item["HostConfig"].get("PortBindings", {}),
            "network_mode": item["HostConfig"]["NetworkMode"]}


def resolve_endpoint(container, network):
    labels = {"Project": "CloudFinal", "cloud-final.component": "model-proof"}
    if any(container.get("Config", {}).get("Labels", {}).get(key) != value
           for key, value in labels.items()):
        raise RuntimeError("Container labels do not identify the model proof")
    attachments = container.get("NetworkSettings", {}).get("Networks", {})
    if (container.get("HostConfig", {}).get("NetworkMode") != NETWORK
            or set(attachments) != {NETWORK}):
        raise RuntimeError("Model container must use only the expected internal network")
    if (network.get("Name") != NETWORK or network.get("Internal") is not True
            or network.get("Driver") != "bridge"
            or any(network.get("Labels", {}).get(key) != value for key, value in labels.items())):
        raise RuntimeError("Network is not the labelled internal model-proof bridge")
    attachment = attachments[NETWORK]
    network_id = network.get("Id")
    container_id = container.get("Id")
    member = network.get("Containers", {}).get(container_id)
    if (not network_id or attachment.get("NetworkID") != network_id
            or not container_id or not member):
        raise RuntimeError("Container and network membership do not match")
    try:
        address = ipaddress.IPv4Address(attachment["IPAddress"])
        member_address = ipaddress.IPv4Interface(member["IPv4Address"])
        subnets = [ipaddress.ip_network(config["Subnet"], strict=False)
                   for config in network.get("IPAM", {}).get("Config", []) if config.get("Subnet")]
        subnet = next((subnet for subnet in subnets if subnet.version == 4 and address in subnet), None)
    except (KeyError, ValueError, TypeError):
        raise RuntimeError("Model bridge has invalid IPv4 addressing") from None
    if (not address.is_private or address.is_loopback or address.is_link_local
            or address.is_unspecified or address.is_multicast or subnet is None
            or address in (subnet.network_address, subnet.broadcast_address)
            or member_address.ip != address or member_address.network != subnet):
        raise RuntimeError("Model IPv4 address does not match the internal bridge subnet and membership")
    facts = {"name": NETWORK, "network_id": network_id, "driver": "bridge", "internal": True,
             "container_id": container_id, "container_ipv4": str(address), "subnet": str(subnet)}
    return f"http://{address}:8000", facts


def docker_endpoint():
    inspected = []
    for command in (["docker", "inspect", CONTAINER], ["docker", "network", "inspect", NETWORK]):
        result = subprocess.run(command, capture_output=True, text=True, check=True, timeout=10)
        inspected.append(json.loads(result.stdout)[0])
    return resolve_endpoint(*inspected)


def memory(pid):
    info = {"container_memory_current_bytes": None,
            "container_lifetime_peak_memory_bytes": None}
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith(("MemTotal:", "MemAvailable:")):
            name, value, _ = line.split()
            info["host_" + name.rstrip(":") + "_bytes"] = int(value) * 1024
    try:
        membership = Path(f"/proc/{pid}/cgroup").read_text().splitlines()
        relative = next(line[3:] for line in membership if line.startswith("0::"))
        root = Path("/sys/fs/cgroup").resolve()
        group = (root / relative.lstrip("/")).resolve()
        if root not in group.parents:
            raise ValueError("Unexpected cgroup path")
        for source, dest in [("memory.current", "container_memory_current_bytes"),
                             ("memory.peak", "container_lifetime_peak_memory_bytes")]:
            path = group / source
            if path.is_file():
                info[dest] = int(path.read_text().strip())
        info["measurement_source"] = "Linux cgroup v2; peak covers container lifetime, including startup"
    except (OSError, ValueError, StopIteration) as error:
        info["measurement_unavailable"] = type(error).__name__
    return info


def hardware():
    info = {"architecture": platform.machine(), "logical_cpu_count": os.cpu_count()}
    first_cpu = Path("/proc/cpuinfo").read_text().split("\n\n", 1)[0]
    for line in first_cpu.splitlines():
        if line.startswith("model name"):
            info["cpu_model_name"] = line.split(":", 1)[1].strip()
        elif line.startswith("flags"):
            flags = line.split(":", 1)[1].split()
            info["relevant_cpu_flags"] = [name for name in flags if name.startswith(("avx", "amx"))]
    return info


def request(base, path, key=None, body=None, timeout=10):
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(base + path, data=data, headers=headers)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with deadline(timeout):
        with opener.open(req, timeout=timeout) as response:
            raw = response.read(131073)
            if len(raw) > 131072:
                raise RuntimeError("Response exceeded the 128KiB evidence limit")
            return json.loads(raw), response.status


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wait-ready", type=bounded_integer(0, 900), default=600,
                        metavar="SECONDS", help="startup wait,0..900 (default600)")
    parser.add_argument("--timeout", type=bounded_integer(1, 180), default=120,
                        metavar="SECONDS", help="generation wall-clock limit,1..180")
    parser.add_argument("--output", type=Path,
                        help="optional nonsecret JSON evidence file; never overwritten")
    args = parser.parse_args()
    if os.geteuid() != 0:
        parser.error("run with sudo to read the root-only runtime API key and cgroup")
    os.umask(0o077)
    stamp = datetime.datetime.now(datetime.timezone.utc)
    output = args.output or STATE / "evidence" / (stamp.strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:8] + ".json")
    if output.exists():
        parser.error("output already exists; evidence files are not overwritten")
    evidence = {"status": "failure", "started_at_utc": stamp.isoformat(),
                "endpoint": None, "synthetic_excerpt": EXCERPT,
                "timeout_seconds": args.timeout}
    key = ""
    phase = "runtime inspection"
    try:
        key_path = STATE / "api-key"
        details = key_path.lstat()
        if not stat.S_ISREG(details.st_mode) or details.st_uid != 0 or details.st_mode & 0o077:
            raise RuntimeError("Runtime key must be root-owned with mode0600")
        key = key_path.read_text().strip()
        if len(key) < 32:
            raise RuntimeError("Runtime key is invalid")
        evidence["configuration"] = json.loads((STATE / "manifest.json").read_text())
        evidence["hardware"] = hardware()
        initial = docker_state()
        evidence["container_before"] = initial
        if initial["image_digest"] != evidence["configuration"]["image_digest"]:
            raise RuntimeError("Container image differs from the pinned manifest")
        base, network = docker_endpoint()
        evidence["endpoint"] = base + "/v1/chat/completions"
        evidence["model_network"] = network
        phase = "readiness"
        ready_deadline = time.monotonic() + args.wait_ready
        while True:
            state = docker_state()
            if not state["running"]:
                evidence["container_failure"] = state
                raise RuntimeError("Model container exited before readiness")
            try:
                models, _ = request(base, "/v1/models", key=key, timeout=5)
                if evidence["configuration"]["model"] not in [entry["id"] for entry in models.get("data", [])]:
                    raise RuntimeError("Expected selected model was not advertised")
                break
            except urllib.error.HTTPError as error:
                if error.code != 503:
                    raise RuntimeError(f"Authenticated discovery failed with HTTP{error.code}") from None
                if time.monotonic() >= ready_deadline:
                    raise TimeoutError("Model endpoint did not become ready") from None
                time.sleep(min(2, max(0, ready_deadline - time.monotonic())))
            except (urllib.error.URLError, TimeoutError, socket.timeout):
                if time.monotonic() >= ready_deadline:
                    raise TimeoutError("Model endpoint did not become ready")
                time.sleep(min(2, max(0, ready_deadline - time.monotonic())))
        phase = "authentication check"
        try:
            request(base, "/v1/models", timeout=5)
        except urllib.error.HTTPError as error:
            if error.code != 401:
                raise RuntimeError(f"Unauthenticated request returned HTTP{error.code}, expected401")
            evidence["unauthenticated_model_discovery_denied"] = True
        else:
            raise RuntimeError("Model endpoint accepted a request without the API key")
        phase = "generation"
        payload = {"model": evidence["configuration"]["model"], "messages": [
            {"role": "user", "content": "Summarize the following synthetic record in two short sentences. Include the dates and assigned task. Use only facts in the record.\n\n" + EXCERPT}],
            "max_tokens": 100, "temperature": 0.0, "stream": False}
        evidence["request"] = payload
        evidence["memory_before_request"] = memory(state["pid"])
        start = time.perf_counter()
        try:
            response, status = request(base, "/v1/chat/completions", key, payload, args.timeout)
        finally:
            evidence["elapsed_to_full_response_seconds"] = round(time.perf_counter() - start, 6)
            evidence["memory_after_request"] = memory(state["pid"])
        content = response["choices"][0]["message"].get("content")
        if not isinstance(content, str) or not content.strip():
            raise RuntimeError("Model returned no nonempty text output")
        evidence.update(status="success", http_status=status, response=response,
                        note="Generation succeeded; factual quality still requires human review.")
    except Exception as error:
        message = str(error)
        if key:
            message = message.replace(key, "[REDACTED]")
        evidence["failure"] = {"phase": phase, "type": type(error).__name__, "message": message[:1000]}
    evidence["finished_at_utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x") as handle:
        json.dump(evidence, handle, indent=2)
        handle.write("\n")
    print(f"{evidence['status'].upper()}: evidence written to {output}")
    if evidence["status"] != "success":
        print(json.dumps(evidence["failure"]), file=sys.stderr)
        return 1
    print(evidence["response"]["choices"][0]["message"]["content"])
    print(f"Elapsed to full response: {evidence['elapsed_to_full_response_seconds']}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
