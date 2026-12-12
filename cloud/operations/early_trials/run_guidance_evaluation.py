#!/usr/bin/env python3
"""Prepare or execute one explicitly approved, bounded cached-model evaluation.

Default --plan is entirely offline. --run-approved is a deliberate execution gate,
not a record that approval has been granted. No infrastructure is created, no
ingress is changed, and no image, model or Python dependency is downloaded.
"""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
import hashlib
import io
import ipaddress
import json
import os
from pathlib import Path
import re
import shlex
import signal
import subprocess
import sys
import tarfile
import time
import uuid


ROOT = Path(__file__).resolve().parents[1]
INSTANCE_ID = "i-0fa92e89bcb43d0f2"
INSTANCE_TYPE = "m7i-flex.large"
REGION = "us-east-1"
CONTAINER = "cloud-final-model-proof"
NETWORK = "cloud-final-model-proof-internal"
REMOTE_DIRECTORY = "/tmp/guidance-evaluation"
WORK_SECONDS = 27 * 60
SHUTDOWN_SECONDS = 3 * 60
PACKAGE_FILES = (
    "app/__init__.py", "app/settings.py", "app/inference.py",
    "app/evaluation.py", "data/evaluation_cases.json", "scripts/evaluate_ai.py",
)
HELPER_FILES = ("bootstrap.py", "server.py", "probe.py", "start.sh")


class EvaluationRunError(RuntimeError):
    """Safe operational category; never include subprocess output or secrets."""


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def offline_plan() -> dict:
    return {
        "mode": "offline_plan",
        "execution_requested": False,
        "instance": INSTANCE_ID,
        "region": REGION,
        "instance_type": INSTANCE_TYPE,
        "storage": "Reuse the one original encrypted 60 GiB gp3 volume.",
        "time_budget": "27 minutes work plus up to 3 minutes shutdown verification; existing 2-hour host stop timer is a fallback.",
        "estimated_30_minute_compute_and_ipv4_usd": 0.05038,
        "cost_basis": "Previously retrieved compute $0.09576/hour plus IPv4 $0.005/hour; excludes retained storage, transfer and tax. Not a fresh price check or hard spending cap.",
        "package_files": list(PACKAGE_FILES),
        "steps": [
            "Verify the project identity and exact stopped instance, original encrypted disk and SSH-only /32 ingress.",
            "Resolve the previously trusted host-key alias locally; refuse unknown keys and already-running instances.",
            "Start only this existing instance and use its fresh public address privately for SSH.",
            "Verify cached Qwen/image pins, unchanged historical helpers and the active two-hour stop timer.",
            "Start the existing cached private model through start.sh start, with no bootstrap or download.",
            "Copy only the six allowlisted code/synthetic-case files into the existing model container.",
            "Wait for authenticated private readiness, then run the unchanged evaluation CLI inside that container.",
            "Retrieve only the JSON evaluation report, preserving its original scores/status and CLI exit code.",
            "Always request EC2 stop and verify stopped after any start attempt, including exceptions or interruption.",
        ],
        "operator_access": "If SSH is blocked by a changed operator address, refresh only the approved /32 separately. This runner changes no security-group rules.",
        "execution_command": "python3 session_1/run_guidance_evaluation.py --run-approved",
        "approval_note": "Run that command only after explicit approval for this bounded evaluation. Printing this plan grants no approval.",
    }


def build_package(app_root: Path) -> tuple[bytes, list[dict]]:
    """Build a deterministic archive from an explicit six-file allowlist only."""
    output = io.BytesIO()
    manifest = []
    with tarfile.open(fileobj=output, mode="w") as archive:
        total = 0
        for name in PACKAGE_FILES:
            source = app_root / name
            if source.is_symlink() or not source.is_file():
                raise EvaluationRunError("Allowlisted package source is missing or is a symlink")
            raw = source.read_bytes()
            total += len(raw)
            if total > 1024 * 1024:
                raise EvaluationRunError("The evaluation-only package exceeds its 1 MiB limit")
            if name == "data/evaluation_cases.json":
                value = json.loads(raw)
                if value.get("synthetic_only") is not True or not 8 <= len(value.get("cases", [])) <= 12:
                    raise EvaluationRunError("Evaluation cases must be the fixed synthetic-only dataset")
            member = tarfile.TarInfo(name)
            member.size, member.mode, member.mtime = len(raw), 0o644, 0
            archive.addfile(member, io.BytesIO(raw))
            manifest.append({"path": name, "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)})
    return output.getvalue(), manifest


def validate_instance(instance: dict, recorded: dict) -> str:
    if instance.get("InstanceId") != INSTANCE_ID or instance.get("InstanceType") != INSTANCE_TYPE:
        raise EvaluationRunError("Instance identity or hardware differs from the approved host")
    tags = {item["Key"]: item["Value"] for item in instance.get("Tags", [])}
    if tags.get("Project") != "CloudFinal" or instance.get("IamInstanceProfile"):
        raise EvaluationRunError("Instance ownership or instance-role configuration needs review")
    if instance.get("MetadataOptions", {}).get("HttpTokens") != "required":
        raise EvaluationRunError("The approved IMDSv2 requirement is missing")
    mappings = instance.get("BlockDeviceMappings", [])
    previous = recorded.get("BlockDeviceMappings", [])
    if len(mappings) != 1 or len(previous) != 1:
        raise EvaluationRunError("The host must have exactly its one original disk")
    volume_id = mappings[0].get("Ebs", {}).get("VolumeId")
    if not volume_id or volume_id != previous[0].get("Ebs", {}).get("VolumeId"):
        raise EvaluationRunError("The attached disk differs from the approved original disk")
    groups = {item["GroupId"] for item in instance.get("SecurityGroups", [])}
    old_groups = {item["GroupId"] for item in recorded.get("SecurityGroups", [])}
    if not groups or groups != old_groups:
        raise EvaluationRunError("Security-group attachment differs from the original host")
    return volume_id


def validate_volume(volume: dict) -> None:
    attachments = volume.get("Attachments", [])
    if (
        volume.get("Size") != 60 or volume.get("VolumeType") != "gp3"
        or volume.get("Encrypted") is not True or len(attachments) != 1
        or attachments[0].get("InstanceId") != INSTANCE_ID
    ):
        raise EvaluationRunError("The existing encrypted 60 GiB gp3 disk was not verified")


def validate_ingress(groups: list[dict]) -> None:
    rules = [rule for group in groups for rule in group.get("IpPermissions", [])]
    if len(rules) != 1:
        raise EvaluationRunError("Expected exactly one operator-only SSH ingress rule")
    rule = rules[0]
    ranges = rule.get("IpRanges", [])
    if (
        rule.get("IpProtocol") != "tcp" or rule.get("FromPort") != 22 or rule.get("ToPort") != 22
        or len(ranges) != 1 or rule.get("Ipv6Ranges") or rule.get("UserIdGroupPairs") or rule.get("PrefixListIds")
    ):
        raise EvaluationRunError("Ingress differs from the approved SSH-only configuration")
    try:
        source = ipaddress.ip_network(ranges[0]["CidrIp"], strict=True)
    except (KeyError, ValueError):
        raise EvaluationRunError("Operator SSH ingress must be one IPv4 /32") from None
    if source.version != 4 or source.prefixlen != 32:
        raise EvaluationRunError("Operator SSH ingress must be one IPv4 /32")


def remote_python(source: str) -> str:
    return "sudo python3 -c " + shlex.quote(source)


class Runner:
    def __init__(self, root: Path = ROOT):
        self.root = root
        self.started_at = time.monotonic()
        self.work_deadline = self.started_at + WORK_SECONDS
        self.cleanup_required = False
        self.stop_verified = False
        self.address = None
        self.alias = None
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        self.run_id = f"live-{stamp}-{uuid.uuid4().hex[:8]}"
        self.directory = root / ".local/evaluation" / self.run_id
        self.journal = {
            "schema_version": 1, "started_at_utc": utc_now(), "status": "preparing",
            "instance": INSTANCE_ID, "region": REGION, "events": [],
            "model_evaluation_report": None, "stop_verified": False,
        }

    def persist(self) -> None:
        self.directory.mkdir(parents=True, mode=0o700, exist_ok=True)
        temporary = self.directory / "run.json.tmp"
        temporary.write_text(json.dumps(self.journal, indent=2) + "\n")
        temporary.replace(self.directory / "run.json")

    def event(self, step: str, status: str = "completed", **safe_values) -> None:
        self.journal["events"].append({"at_utc": utc_now(), "step": step, "status": status, **safe_values})
        try:
            self.persist()
        except OSError:
            self.journal["journal_write_failed"] = True
            if not self.cleanup_required:
                raise

    def remaining(self, maximum: float = 600) -> float:
        value = min(maximum, self.work_deadline - time.monotonic())
        if value < 1:
            raise EvaluationRunError("The bounded evaluation work window expired")
        return value

    def aws(self, *arguments: str, timeout: float | None = None) -> dict:
        command = [str(self.root / "session_1/aws"), "--region", REGION,
                   "--output", "json", "--no-cli-pager", "--cli-connect-timeout", "8",
                   "--cli-read-timeout", "20", *arguments]
        environment = dict(os.environ, AWS_MAX_ATTEMPTS="1", AWS_CLI_AUTO_PROMPT="off")
        try:
            result = subprocess.run(command, capture_output=True, timeout=timeout or self.remaining(35), env=environment)
        except subprocess.TimeoutExpired:
            raise EvaluationRunError("AWS operation timed out") from None
        except OSError:
            raise EvaluationRunError("Project AWS wrapper is unavailable") from None
        if result.returncode:
            match = re.search(rb"An error occurred \(([A-Za-z0-9_.-]+)\)", result.stderr)
            code = match.group(1).decode() if match else "CLIError"
            raise EvaluationRunError(f"AWS operation failed: {code}")
        try:
            value = json.loads(result.stdout or b"{}")
        except (ValueError, UnicodeError):
            raise EvaluationRunError("AWS returned an invalid response") from None
        if not isinstance(value, dict):
            raise EvaluationRunError("AWS returned an unexpected response shape")
        return value

    def instance(self, *, timeout: float | None = None) -> dict:
        value = self.aws("ec2", "describe-instances", "--instance-ids", INSTANCE_ID, timeout=timeout)
        instances = [item for reservation in value.get("Reservations", []) for item in reservation.get("Instances", [])]
        if len(instances) != 1:
            raise EvaluationRunError("The exact existing instance was not found")
        return instances[0]

    def prepare(self) -> None:
        self.event("local_preparation", "started")
        recorded = json.loads((self.root / ".local/trial/connection.json").read_text())
        if recorded.get("InstanceId") != INSTANCE_ID:
            raise EvaluationRunError("Local connection record does not match the approved host")
        try:
            alias = ipaddress.IPv4Address(recorded["PublicIpAddress"])
        except (KeyError, ValueError):
            raise EvaluationRunError("No previously recorded host-key alias is available") from None
        self.alias = str(alias)
        ssh_dir = self.root / ".local/ssh"
        key, known_hosts = ssh_dir / "cloud-final-session1", ssh_dir / "known_hosts"
        if not key.is_file() or key.stat().st_mode & 0o077 or not known_hosts.is_file():
            raise EvaluationRunError("Existing private SSH key or trusted known-hosts file is unavailable")
        checked = subprocess.run(["ssh-keygen", "-F", self.alias, "-f", str(known_hosts)], capture_output=True, timeout=10)
        if checked.returncode or not checked.stdout.strip():
            raise EvaluationRunError("No matching previously trusted host key; automatic trust is disabled")
        expected_identity = json.loads((self.root / ".local/preflight/account.json").read_text())["identity"]
        if expected_identity.get("matches_expected_identity") is not True:
            raise EvaluationRunError("Recorded project identity has not passed its prior identity check")
        identity = self.aws("sts", "get-caller-identity")
        if identity.get("Account") != expected_identity.get("account") or identity.get("Arn") != expected_identity.get("arn"):
            raise EvaluationRunError("Project AWS identity differs from the recorded identity")
        current = self.instance()
        if current.get("State", {}).get("Name") != "stopped":
            raise EvaluationRunError("Instance is not stopped; refusing to interrupt existing work")
        volume_id = validate_instance(current, recorded)
        volumes = self.aws("ec2", "describe-volumes", "--volume-ids", volume_id).get("Volumes", [])
        if len(volumes) != 1:
            raise EvaluationRunError("The original disk was not found")
        validate_volume(volumes[0])
        group_ids = [group["GroupId"] for group in current["SecurityGroups"]]
        groups = self.aws("ec2", "describe-security-groups", "--group-ids", *group_ids).get("SecurityGroups", [])
        validate_ingress(groups)
        bundle = json.loads((self.root / "cloud_app/docs/model_trial_2026-12-02.json").read_text())
        self.pins = {key: bundle["selected_model_manifest"][key] for key in ("model", "model_revision", "image_digest")}
        if self.pins["model"] != "Qwen/Qwen2.5-0.5B-Instruct":
            raise EvaluationRunError("The bundled historical pins do not select the approved Qwen model")
        self.helper_hashes = {
            name: hashlib.sha256((self.root / "cloud_app/deploy/model_proof" / name).read_bytes()).hexdigest()
            for name in HELPER_FILES
        }
        self.package, package_manifest = build_package(self.root / "cloud_app")
        self.journal["package_manifest"] = package_manifest
        self.journal["artifact_pins"] = self.pins
        self.event("identity_scope_and_local_package_verified", trusted_host_key=True)

    def ssh(self, command: str, *, input_data: bytes | None = None, timeout: float | None = None) -> subprocess.CompletedProcess:
        if not self.address or not self.alias:
            raise EvaluationRunError("SSH target has not been verified")
        ssh_dir = self.root / ".local/ssh"
        arguments = ["ssh", "-i", str(ssh_dir / "cloud-final-session1"),
                     "-o", f"UserKnownHostsFile={ssh_dir / 'known_hosts'}", "-o", "GlobalKnownHostsFile=/dev/null",
                     "-o", f"HostKeyAlias={self.alias}", "-o", "CheckHostIP=no", "-o", "StrictHostKeyChecking=yes",
                     "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10",
                     "-o", "ConnectionAttempts=1", "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=2",
                     "-o", "LogLevel=ERROR", f"ubuntu@{self.address}", command]
        try:
            return subprocess.run(arguments, input=input_data, capture_output=True, timeout=timeout or self.remaining(600))
        except subprocess.TimeoutExpired:
            raise EvaluationRunError("SSH operation exceeded its bounded deadline") from None
        except OSError:
            raise EvaluationRunError("The local SSH client is unavailable") from None

    def checked_ssh(self, command: str, **kwargs) -> bytes:
        result = self.ssh(command, **kwargs)
        if result.returncode:
            raise EvaluationRunError("SSH operation failed; verify the cached host key and operator-only /32 access")
        return result.stdout

    def start_and_connect(self) -> None:
        # Set before the API call: a timed-out StartInstances may still have acted.
        self.cleanup_required = True
        self.event("start_existing_instance", "started")
        self.aws("ec2", "start-instances", "--instance-ids", INSTANCE_ID)
        deadline = min(self.work_deadline, time.monotonic() + 240)
        while time.monotonic() < deadline:
            current = self.instance(timeout=min(self.remaining(35), max(1, deadline - time.monotonic())))
            if current.get("State", {}).get("Name") == "running":
                try:
                    address = ipaddress.IPv4Address(current["PublicIpAddress"])
                except (KeyError, ValueError):
                    raise EvaluationRunError("Running host has no valid fresh public IPv4 address") from None
                if not address.is_global:
                    raise EvaluationRunError("Running host address is not a public IPv4 address")
                self.address = str(address)
                break
            time.sleep(min(5, self.remaining(5)))
        else:
            raise EvaluationRunError("The existing host did not become running within four minutes")
        self.event("instance_running")
        for _ in range(6):
            if self.ssh("true", timeout=self.remaining(15)).returncode == 0:
                self.event("pinned_key_ssh_connected")
                return
            time.sleep(min(5, self.remaining(5)))
        raise EvaluationRunError("SSH blocked or host key changed; no ingress rule was changed")

    def verify_and_start_cached_model(self) -> None:
        self.event("verify_cached_artifacts_and_host_timer", "started")
        checks = f"""
import hashlib,json,subprocess
from pathlib import Path
expected={self.pins!r}
manifest=json.loads(Path('/var/lib/cloud-final-model-proof/manifest.json').read_text())
assert all(manifest.get(k)==v for k,v in expected.items()), 'Selected artifact pins differ'
assert manifest.get('kv_cache_gib')==0.25 and manifest.get('max_model_len')==1024
assert manifest.get('dtype')=='float32' and manifest.get('max_num_seqs')==1
for name,digest in {self.helper_hashes!r}.items():
 assert hashlib.sha256((Path('/opt/cloud-final-proof')/name).read_bytes()).hexdigest()==digest, 'Historical helper differs'
subprocess.run(['docker','image','inspect',expected['image_digest']],check=True,capture_output=True,timeout=15)
subprocess.run(['systemctl','is-active','--quiet','cloudfinal-trial-stop.timer'],check=True,timeout=10)
assert 'OnBootSec=2h' in Path('/etc/systemd/system/cloudfinal-trial-stop.timer').read_text()
assert 'ExecStart=/usr/bin/systemctl poweroff' in Path('/etc/systemd/system/cloudfinal-trial-stop.service').read_text()
print('Cached artifacts, helpers and host stop timer verified.')
"""
        self.checked_ssh(remote_python(checks), timeout=self.remaining(60))
        self.event("cached_artifacts_and_fallback_timer_verified")
        self.checked_ssh("sudo timeout --foreground --kill-after=10 240 bash /opt/cloud-final-proof/start.sh start", timeout=self.remaining(260))
        checks = f"""
import json,subprocess
expected={self.pins!r}
item=json.loads(subprocess.run(['docker','inspect',{CONTAINER!r}],check=True,capture_output=True,text=True,timeout=10).stdout)[0]
assert item['Config']['Image']==expected['image_digest'] and item['State']['Running'] is True
assert item['Config']['Labels'].get('cloud-final.component')=='model-proof'
assert item['HostConfig']['NetworkMode']=={NETWORK!r}
assert item['HostConfig']['Memory']==6442450944
network=json.loads(subprocess.run(['docker','network','inspect',{NETWORK!r}],check=True,capture_output=True,text=True,timeout=10).stdout)[0]
assert network['Internal'] is True and network['Driver']=='bridge'
for bindings in (item['HostConfig'].get('PortBindings',{{}}),item['NetworkSettings'].get('Ports',{{}})):
 for entries in bindings.values():
  for entry in entries or []:
   assert entry.get('HostIp') in ('127.0.0.1','::1'), 'Non-loopback model publication'
print('Existing model container remains private and bounded.')
"""
        self.checked_ssh(remote_python(checks), timeout=self.remaining(60))
        self.event("existing_private_model_started")

    def upload_and_evaluate(self) -> int:
        self.event("upload_allowlisted_evaluation_package", "started")
        prepare = (
            "from pathlib import Path; "
            f"p=Path({REMOTE_DIRECTORY!r}); "
            "p.mkdir(mode=0o700,exist_ok=True); "
            "assert not (p/'result.json').exists(), 'Prior result exists; refusing stale report reuse'"
        )
        self.checked_ssh("sudo docker exec " + CONTAINER + " python3 -c " + shlex.quote(prepare), timeout=self.remaining(30))
        self.checked_ssh(f"sudo docker exec -i {CONTAINER} tar -xf - -C {REMOTE_DIRECTORY}", input_data=self.package, timeout=self.remaining(60))
        self.event("allowlisted_package_uploaded", files=len(PACKAGE_FILES))
        readiness = f"""
import json,time,urllib.request,urllib.error
from pathlib import Path
manifest=json.loads(Path('/artifacts/manifest.json').read_text())
assert all(manifest.get(k)==v for k,v in {self.pins!r}.items())
key=Path('/run/secrets/vllm-api-key').read_text().strip()
assert len(key)>=32
opener=urllib.request.build_opener(urllib.request.ProxyHandler({{}}))
deadline=time.monotonic()+420
while time.monotonic()<deadline:
 try:
  request=urllib.request.Request('http://127.0.0.1:8000/v1/models',headers={{'Authorization':'Bearer '+key}})
  with opener.open(request,timeout=5) as response:
   value=json.loads(response.read(65536))
  assert manifest['model'] in [entry.get('id') for entry in value.get('data',[])], 'Unexpected served model'
  break
 except (urllib.error.URLError,TimeoutError):
  time.sleep(2)
else:
 raise SystemExit('Private model readiness timed out')
try:
 opener.open('http://127.0.0.1:8000/v1/models',timeout=5)
except urllib.error.HTTPError as error:
 assert error.code==401, 'Unauthenticated model access was not denied'
else:
 raise SystemExit('Unauthenticated model discovery succeeded')
print('Authenticated private model readiness verified.')
"""
        readiness_limit = max(1, int(self.remaining(450)) - 10)
        command = "sudo timeout --foreground --kill-after=5 " + str(readiness_limit) + " docker exec " + CONTAINER + " python3 -c " + shlex.quote(readiness)
        self.checked_ssh(command, timeout=self.remaining(readiness_limit + 10))
        self.event("private_model_ready_and_authentication_verified")
        wrapper = f"""
import json,os,runpy,sys
from pathlib import Path
manifest=json.loads(Path('/artifacts/manifest.json').read_text())
assert all(manifest.get(k)==v for k,v in {self.pins!r}.items())
key=Path('/run/secrets/vllm-api-key').read_text().strip()
assert len(key)>=32
os.environ.update(AEGIS_ENV='cloud',AEGIS_DEMO_MODE='false',AEGIS_VLLM_BASE_URL='http://127.0.0.1:8000/v1',AEGIS_VLLM_API_KEY=key,AEGIS_VLLM_MODEL=manifest['model'],AEGIS_VLLM_MODEL_REVISION=manifest['model_revision'],AEGIS_VLLM_TIMEOUT_SECONDS='120')
os.chdir({REMOTE_DIRECTORY!r})
sys.argv=['scripts/evaluate_ai.py','--output',{(REMOTE_DIRECTORY+'/result.json')!r}]
runpy.run_path('scripts/evaluate_ai.py',run_name='__main__')
"""
        limit = max(1, int(self.remaining(600)) - 20)
        command = "sudo timeout --foreground --kill-after=10 " + str(limit) + " docker exec " + CONTAINER + " python3 -c " + shlex.quote(wrapper)
        self.event("real_model_evaluation", "started")
        evaluated = self.ssh(command, timeout=self.remaining(limit + 15))
        self.event("real_model_evaluation", "finished", cli_exit_code=evaluated.returncode)
        # Exit 1 means the CLI completed with failed accuracy checks; retrieve its
        # report unchanged. Other exits may also leave a legitimate partial report.
        retrieved = self.ssh(f"sudo docker exec {CONTAINER} cat {REMOTE_DIRECTORY}/result.json", timeout=self.remaining(30))
        if retrieved.returncode or len(retrieved.stdout) > 2 * 1024 * 1024:
            raise EvaluationRunError("No bounded evaluation report was available to retrieve")
        try:
            report = json.loads(retrieved.stdout)
        except (ValueError, UnicodeError):
            raise EvaluationRunError("Retrieved evaluation report was invalid") from None
        if not isinstance(report, dict) or report.get("execution_backend") != "real_private_service":
            raise EvaluationRunError("Retrieved report is not from the real private service")
        if report.get("model") != self.pins["model"] or report.get("declared_model_revision") != self.pins["model_revision"]:
            raise EvaluationRunError("Evaluation report artifact pins differ")
        report_path = self.directory / "result.json"
        with report_path.open("xb") as handle:
            handle.write(retrieved.stdout)
        self.journal["model_evaluation_report"] = "result.json"
        self.journal["evaluation_cli_exit_code"] = evaluated.returncode
        self.journal["evaluation_status"] = report.get("status")
        self.journal["evaluation_all_cases_passed"] = report.get("all_cases_passed")
        self.journal["evaluation_report_sha256"] = hashlib.sha256(retrieved.stdout).hexdigest()
        self.event("actual_evaluation_report_retrieved")
        return evaluated.returncode

    def stop_and_verify(self) -> None:
        deadline = time.monotonic() + SHUTDOWN_SECONDS
        self.event("stop_existing_instance", "started")
        try:
            self.aws("ec2", "stop-instances", "--instance-ids", INSTANCE_ID, timeout=30)
        except EvaluationRunError:
            self.event("stop_request", "failed")
        while time.monotonic() < deadline:
            try:
                current = self.instance(timeout=min(25, max(1, deadline - time.monotonic())))
                state = current.get("State", {}).get("Name")
                if state == "stopped":
                    self.stop_verified = True
                    self.journal["stop_verified"] = True
                    self.event("stopped_state_verified")
                    return
                if state in {"running", "pending"}:
                    self.aws("ec2", "stop-instances", "--instance-ids", INSTANCE_ID, timeout=min(25, max(1, deadline-time.monotonic())))
            except EvaluationRunError:
                pass
            time.sleep(min(5, max(0, deadline - time.monotonic())))
        raise EvaluationRunError("Stop could not be verified within three minutes; the host stop timer is only a fallback")

    def run(self) -> int:
        code = 2
        try:
            self.prepare()
            self.start_and_connect()
            self.verify_and_start_cached_model()
            code = self.upload_and_evaluate()
            self.journal["status"] = "evaluation_finished"
        except KeyboardInterrupt:
            self.journal["status"] = "interrupted"
            self.event("execution", "interrupted")
            code = 130
        except EvaluationRunError as exc:
            self.journal["status"] = "failed"
            self.event("execution", "failed", reason=str(exc))
            code = 2
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            self.journal["status"] = "failed"
            self.event("execution", "failed", error_type=type(exc).__name__)
            code = 2
        finally:
            if self.cleanup_required:
                old_sigint = signal.signal(signal.SIGINT, signal.SIG_IGN)
                try:
                    self.stop_and_verify()
                except (EvaluationRunError, OSError, ValueError, KeyError, subprocess.SubprocessError, KeyboardInterrupt):
                    self.journal["status"] = "stop_unverified"
                    self.event("shutdown_verification", "failed")
                    code = 3
                finally:
                    signal.signal(signal.SIGINT, old_sigint)
            self.journal["finished_at_utc"] = utc_now()
            self.journal["elapsed_seconds"] = round(time.monotonic() - self.started_at, 3)
            try:
                self.persist()
            except OSError:
                self.journal["journal_write_failed"] = True
        print(json.dumps({
            "status": self.journal["status"], "stop_verified": self.stop_verified,
            "evaluation_status": self.journal.get("evaluation_status"),
            "evaluation_cli_exit_code": self.journal.get("evaluation_cli_exit_code"),
            "report_directory": str(self.directory.relative_to(self.root)),
        }, indent=2))
        return code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--plan", action="store_true", help="Print the offline plan (default)")
    mode.add_argument("--run-approved", action="store_true", help="Execute only after approval for this bounded run")
    args = parser.parse_args(argv)
    if not args.run_approved:
        print(json.dumps(offline_plan(), indent=2))
        return 0
    os.umask(0o077)
    return Runner().run()


if __name__ == "__main__":
    raise SystemExit(main())
