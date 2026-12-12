#!/usr/bin/env python3
"""Repeatable local verification; no AWS, installations or model calls.

Exit 0: selected local contract passed; excluded image/host/model assurance is
still excluded. Exit 1: a finding/check failed. Exit 2: a required check could
not finish or was explicitly skipped. Reports never contain scanned secret text.
"""
from __future__ import annotations

import argparse
import ast
from contextlib import ExitStack
from datetime import UTC, datetime
import hashlib
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
OSV_URL = "https://api.osv.dev/v1/querybatch"


class CheckError(ValueError):
    pass


def normalize(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def lock_packages(path):
    text = path.read_text(encoding="utf-8")
    if "--require-hashes" not in text or "--only-binary=:all:" not in text:
        raise CheckError("Lock must require hashes and binary artifacts")
    packages = {}
    for line in text.replace("\\\n", " ").splitlines():
        if not line.strip() or line.lstrip().startswith(("#", "--")):
            continue
        match = re.fullmatch(r"([A-Za-z0-9_.-]+)(?:\[[A-Za-z0-9_,.-]+\])?==([^\s]+)\s+((?:--hash=sha256:[0-9a-f]{64}\s*)+)", line.strip())
        if not match:
            raise CheckError("A requirement is not an exact hash-locked package")
        name = normalize(match[1])
        if name in packages:
            raise CheckError("Duplicate locked package")
        packages[name] = {"version": match[2], "hashes": sorted(re.findall(r"sha256:([0-9a-f]{64})", match[3]))}
    if not packages:
        raise CheckError("Empty dependency lock")
    return packages


def check_locks(root):
    full = lock_packages(root / "requirements-lock.txt")
    runtime = lock_packages(root / "requirements-runtime-lock.txt")
    if not all(full.get(name) == value for name, value in runtime.items()):
        raise CheckError("Runtime/full lock versions or hashes disagree")
    for filename in ("requirements.txt", "requirements-dev.txt"):
        for line in (root / filename).read_text().splitlines():
            if not line.strip() or line.startswith(("#", "-r ")):
                continue
            match = re.fullmatch(r"([A-Za-z0-9_.-]+)(?:\[[^]]+\])?==([^\s]+)", line.strip())
            if not match or full.get(normalize(match[1]), {}).get("version") != match[2]:
                raise CheckError("Direct dependency and full lock disagree")
    return full


def check_compose(root):
    config = json.loads((root / "deploy/compose.yaml").read_text())
    services = config["services"]
    if set(services) != {"proxy", "app", "vllm"}:
        raise CheckError("Unexpected deployment service set")
    if any("ports" in services[name] for name in ("app", "vllm")):
        raise CheckError("App/model must not publish host ports")
    if "vllm" in services["app"].get("depends_on", {}):
        raise CheckError("Optional inference must not block core startup")
    if not all(config["networks"][name].get("internal") is True for name in ("front", "inference")):
        raise CheckError("Private deployment networks required")
    if len({service.get("user") for service in services.values()}) != 3:
        raise CheckError("Dedicated container identities required")
    for service in services.values():
        if not service.get("read_only") or service.get("cap_drop") != ["ALL"] or "no-new-privileges:true" not in service.get("security_opt", []):
            raise CheckError("Container hardening differs")
        if service.get("pull_policy") != "never" or any("docker.sock" in str(item) for item in service.get("volumes", [])):
            raise CheckError("Runtime downloads/Docker socket mounts are forbidden")
    if services["app"]["environment"].get("AEGIS_ENABLE_EXPERIMENTAL_GUIDANCE") != "${AEGIS_ENABLE_EXPERIMENTAL_GUIDANCE:-false}":
        raise CheckError("Experimental guidance must default off")
    pins = json.loads((root / "deploy/image-pins.json").read_text())
    if services["vllm"]["image"] != pins["model"]["repository"] + "@" + pins["model"]["image_digest"] or services["proxy"]["image"] != pins["proxy"]["repository"] + "@" + pins["proxy"]["linux_amd64_digest"]:
        raise CheckError("Image pins disagree")
    return {"services": 3, "model_pin_unchanged": True, "core_independent_of_inference": True}


def check_manifests(root):
    checked = 0
    records = [(root / "data/demo_documents/pdfs", item["filename"], item["sha256"], item["bytes"])
               for item in json.loads((root / "data/demo_documents/pdfs/manifest.json").read_text())["documents"]]
    for item in json.loads((root / "data/guidance/guidance_manifest.json").read_text())["sources"]:
        records.append((root / "data/guidance/source", item["filename"], item["sha256"], item["bytes"]))
        if item.get("reader_filename"):
            records.append((root / "data/guidance/source", item["reader_filename"], item["reader_sha256"], item["reader_bytes"]))
    for directory, name, digest, size in records:
        if Path(name).name != name:
            raise CheckError("Manifest path is not a simple file name")
        path = directory / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size != size or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise CheckError("A bundled document differs from its recorded manifest")
        checked += 1
    return {"verified_manifest_entries": checked, "publisher_authentication_established": False}


def check_source(root):
    from jinja2 import Environment
    modules = list((root / "app").rglob("*.py")) + list((root / "scripts").glob("*.py")) + list((root / "deploy").glob("*.py"))
    for path in modules:
        ast.parse(path.read_text(), filename=str(path.relative_to(root)))
    templates = list((root / "app/templates").rglob("*.html"))
    for path in templates:
        Environment().parse(path.read_text())
    node = shutil.which("node")
    if not node:
        return {"status": "incomplete", "reason": "Node is needed for JavaScript syntax checks"}
    for path in sorted((root / "app/static").glob("*.js")):
        if subprocess.run([node, "--check", str(path)], capture_output=True, timeout=30).returncode:
            raise CheckError("JavaScript syntax check failed")
    return {"python_files": len(modules), "templates": len(templates), "javascript": "pass"}


def check_secret_patterns(root):
    # Deliberately bounded scope: application/release sources, not private runtime,
    # .env, backup directories, the virtual environment, or unrelated education work.
    patterns = [re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
                re.compile(rb"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
                re.compile(rb"\bgh[pousr]_[A-Za-z0-9]{30,}\b")]
    files = [path for directory in ("app", "scripts", "deploy") for path in (root / directory).rglob("*")
             if path.is_file() and not path.is_symlink() and path.suffix in {".py", ".js", ".html", ".json", ".yaml", ".txt", ".example", ".service", ".conf"}
             and "__pycache__" not in path.parts]
    findings = []
    for path in files:
        if path.stat().st_size > 2_000_000:
            raise CheckError("Unexpectedly large source file in bounded secret scan")
        value = path.read_bytes()
        if any(pattern.search(value) for pattern in patterns):
            findings.append(str(path.relative_to(root)))
    if findings:
        return {"status": "failed", "files": findings, "matched_values_disclosed": False}
    return {"files_checked": len(files), "scope": "Selected release source patterns; not a full Git-history or secret-detection guarantee"}


def check_advisories(packages, opener=None):
    query = {"queries": [{"package": {"ecosystem": "PyPI", "name": name}, "version": value["version"]}
                          for name, value in sorted(packages.items())]}
    request = urllib.request.Request(OSV_URL, data=json.dumps(query).encode(), headers={"Content-Type": "application/json"}, method="POST")
    opener = opener or urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=30) as response:
        value = response.read(2_000_001)
    if len(value) > 2_000_000:
        raise CheckError("Advisory response exceeded its expected size")
    results = json.loads(value).get("results")
    if not isinstance(results, list) or len(results) != len(packages):
        raise CheckError("Advisory response was incomplete")
    findings = []
    for name, result in zip(sorted(packages), results):
        if not isinstance(result, dict) or result.get("next_page_token"):
            raise CheckError("Advisory response requires more pages or is malformed")
        vulnerabilities = result.get("vulns", [])
        if not isinstance(vulnerabilities, list):
            raise CheckError("Malformed advisory list")
        ids = [item.get("id") for item in vulnerabilities if isinstance(item, dict)]
        if len(ids) != len(vulnerabilities) or any(not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", value) for value in ids):
            raise CheckError("Malformed advisory identifier")
        if ids:
            findings.append({"package": name, "version": packages[name]["version"], "advisory_ids": sorted(set(ids))})
    return {"status": "failed" if findings else "pass", "packages_queried": len(packages), "findings": findings,
            "scope": "Current OSV exact-PyPI-version matches; excludes host, image OS, vLLM and model weights"}


def child_environment():
    value = os.environ.copy()
    for name in list(value):
        if name.startswith(("AEGIS_", "AWS_")):
            value.pop(name)
    value.update(PYTHONDONTWRITEBYTECODE="1", AEGIS_VLLM_BASE_URL="", AEGIS_VLLM_API_KEY="", AEGIS_VLLM_API_KEY_FILE="", AWS_EC2_METADATA_DISABLED="true")
    return value


def run_local_command(command, *, timeout=900):
    result = subprocess.run(command, cwd=ROOT, env=child_environment(), capture_output=True, text=True, timeout=timeout)
    # Do not copy assertions/output that might contain accidental credentials.
    # A caller can rerun the printed documented check locally for diagnostics.
    return {"status": "pass" if result.returncode == 0 else "failed", "exit_code": result.returncode,
            "summary": next((line for line in reversed(result.stdout.splitlines()) if re.search(r"\d+ passed", line)), "Command completed; raw output not retained")}


def container_scan(root):
    if not shutil.which("docker") or not shutil.which("trivy"):
        return {"status": "incomplete", "reason": "Docker, cached images and an independently prepared Trivy vulnerability database are required"}
    pins = json.loads((root / "deploy/image-pins.json").read_text())
    images = [pins["proxy"]["repository"] + "@" + pins["proxy"]["linux_amd64_digest"], pins["model"]["repository"] + "@" + pins["model"]["image_digest"]]
    app_image = os.getenv("DECLASSIFY_APP_IMAGE", "")
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", app_image):
        return {"status": "incomplete", "reason": "Set the reviewed cached DECLASSIFY_APP_IMAGE ID; no image is downloaded"}
    images.append(app_image)
    environment = child_environment()
    for name in ("DOCKER_CONTEXT", "DOCKER_TLS_VERIFY", "DOCKER_CERT_PATH"):
        environment.pop(name, None)
    environment["DOCKER_HOST"] = "unix:///var/run/docker.sock"
    for image in images:
        if subprocess.run(["docker", "--host", "unix:///var/run/docker.sock", "image", "inspect", image], capture_output=True, timeout=30, env=environment).returncode:
            return {"status": "incomplete", "reason": "A configured image is not cached; no image was downloaded"}
        result = subprocess.run(["trivy", "image", "--image-src", "docker", "--skip-db-update", "--skip-java-db-update", "--offline-scan",
                                 "--scanners", "vuln", "--format", "json", image], capture_output=True, text=True, timeout=600, env=environment)
        if result.returncode:
            return {"status": "incomplete", "reason": "Cached image scanning did not complete; no downloads attempted"}
        data = json.loads(result.stdout)
        if any(item.get("Vulnerabilities") for item in data.get("Results", [])):
            return {"status": "failed", "reason": "Container vulnerability findings require review; rerun scanner locally for details"}
    return {"status": "pass", "images_scanned": len(images), "scope": "Cached Trivy database matches only; freshness must be reviewed separately"}


def reserve_report(path):
    if path.exists() or path.is_symlink():
        raise CheckError("Report already exists")
    # Reuse the path/ownership implementation without importing settings/main.
    spec = importlib.util.spec_from_file_location("local_check_private_storage", ROOT / "app/storage.py")
    storage = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(storage)
    path = storage.create_private_file(path)
    descriptor = os.open(path, os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC)
    handle = os.fdopen(descriptor, "w+", encoding="utf-8")
    json.dump({"local_contract": "incomplete", "phase": "running", "checks_completed": False,
               "note": "A reserved/interrupted report is not a passing result."}, handle, indent=2)
    handle.write("\n"); handle.flush(); os.fsync(handle.fileno())
    return handle


def run_checks(args, report_handle=None):
    checks = {}
    packages = None
    def execute(name, function):
        try:
            value = function()
            checks[name] = {"status": "pass", **value}
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError, importlib.metadata.PackageNotFoundError):
            checks[name] = {"status": "failed", "reason": "Local check failed; no private exception/output content retained"}
    execute("syntax", lambda: check_source(ROOT))
    try:
        packages = check_locks(ROOT)
        checks["dependency_locks"] = {"status": "pass", "locked_packages": len(packages)}
        mismatches = [name for name, value in packages.items() if importlib.metadata.version(name) != value["version"]]
        checks["installed_versions"] = {"status": "failed" if mismatches else "pass", "mismatched_packages": mismatches}
    except (OSError, ValueError, importlib.metadata.PackageNotFoundError):
        checks["dependency_locks"] = {"status": "failed", "reason": "Lock/installed-version check did not complete"}
    execute("deployment_configuration", lambda: check_compose(ROOT))
    execute("bundled_manifests", lambda: check_manifests(ROOT))
    execute("secret_patterns", lambda: check_secret_patterns(ROOT))
    execute("installed_compatibility", lambda: run_local_command([sys.executable, "-m", "pip", "check"]))
    execute("current_corpus_acceptance", lambda: run_local_command([sys.executable, "scripts/check_model_acceptance.py"]))
    if args.skip_tests:
        checks["regression_tests"] = {"status": "incomplete", "reason": "Explicit --skip-tests; no claim of a completed regression"}
    else:
        execute("regression_tests", lambda: run_local_command([sys.executable, "-m", "pytest", "-q", "--tb=short", "-p", "no:cacheprovider"]))
    if args.advisories == "online" and packages:
        try:
            checks["python_advisories"] = check_advisories(packages)
        except (OSError, ValueError, KeyError, TypeError):
            checks["python_advisories"] = {"status": "incomplete", "reason": "Current advisory lookup unavailable or incomplete; not a clean scan"}
    else:
        checks["python_advisories"] = {"status": "incomplete", "reason": "No current advisory lookup requested/completed; not a clean scan"}
    if args.containers:
        try:
            checks["container_advisories"] = container_scan(ROOT)
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            checks["container_advisories"] = {"status": "incomplete", "reason": "Cached image scan unavailable/incomplete; not a clean scan"}
    else:
        checks["container_advisories"] = {"status": "not_requested", "scope": "Image/host/vLLM/model assurance excluded from this local run"}
    statuses = {value["status"] for value in checks.values()}
    exit_code = 1 if "failed" in statuses else 2 if "incomplete" in statuses else 0
    report = {"observed_at_utc": datetime.now(UTC).isoformat(timespec="seconds"), "local_contract": "failed" if exit_code == 1 else "incomplete" if exit_code == 2 else "passed",
              "security_assurance": "partial; no claim of vulnerability absence or deployed-host/model certification", "checks": checks,
              "aws_or_model_calls": False, "downloads_or_installs": False, "exit_code": exit_code}
    if report_handle:
        report_handle.seek(0); report_handle.truncate()
        json.dump(report, report_handle, indent=2); report_handle.write("\n")
        report_handle.flush(); os.fsync(report_handle.fileno())
    print(json.dumps(report, indent=2))
    return exit_code


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--advisories", choices=["offline", "online"], default="offline")
    parser.add_argument("--skip-tests", action="store_true", help="Explicitly incomplete check, useful during focused integration")
    parser.add_argument("--containers", action="store_true", help="Inspect only cached images with preinstalled Trivy/offline DB; never pulls")
    parser.add_argument("--output", type=Path, help="Reserve a NEW0600 report in a dedicated0700 directory before checks; refuses overwrite")
    args = parser.parse_args(argv)
    try:
        with ExitStack() as stack:
            report = stack.enter_context(reserve_report(args.output)) if args.output else None
            return run_checks(args, report)
    except (OSError, ValueError):
        print("Report destination must be a new private file in a dedicated directory; no existing file replaced.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
