"""Optional real NGINX/TLS/Uvicorn integration using isolated synthetic state.

Set NGINX_TEST_BINARY to an independently obtained NGINX binary. This exercises
the proxy contract locally, not the pinned container image or AWS networking.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import time

import pytest
import requests
from requests.adapters import HTTPAdapter


NGINX = os.getenv("NGINX_TEST_BINARY")
pytestmark = pytest.mark.skipif(not NGINX or not shutil.which("openssl"),
                                reason="Optional local TLS integration needs NGINX_TEST_BINARY and OpenSSL")
ROOT = Path(__file__).resolve().parents[1]


def port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


class OtherLoopback(HTTPAdapter):
    def init_poolmanager(self, *args, **kwargs):
        kwargs["source_address"] = ("127.0.0.2", 0)
        return super().init_poolmanager(*args, **kwargs)


def test_real_tls_proxy_enforces_host_secure_sessions_and_proxy_trust(tmp_path):
    from deploy.render_proxy_config import render
    backend_port, tls_port, http_port = port(), port(), port()
    origin = f"https://127.0.0.1:{tls_port}"
    cert, key = tmp_path / "server.crt", tmp_path / "server.key"
    subprocess.run([shutil.which("openssl"), "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                    "-days", "1", "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1",
                    "-keyout", str(key), "-out", str(cert)], check=True, capture_output=True, timeout=15)
    key.chmod(0o600)
    config = render(origin).replace("listen 8080;", f"listen 127.0.0.1:{http_port};")
    config = config.replace("listen 8443 ssl;", f"listen 127.0.0.1:{tls_port} ssl;")
    config = config.replace("/tmp/", str(tmp_path) + "/")
    config = config.replace("/run/tls/server.crt", str(cert)).replace("/run/tls/server.key", str(key))
    config = config.replace("http://app:8000", f"http://127.0.0.1:{backend_port}")
    config_path = tmp_path / "nginx.conf"
    config_path.write_text(config)
    subprocess.run([NGINX, "-t", "-p", str(tmp_path), "-c", str(config_path)],
                   check=True, capture_output=True, timeout=10)
    environment = dict(os.environ)
    environment.pop("AEGIS_VLLM_API_KEY_FILE", None)
    environment.update(AEGIS_ENV="production", AEGIS_DEMO_MODE="false", AEGIS_SECURE_COOKIES="true",
                       AEGIS_DATABASE_PATH=str(tmp_path / "database" / "cloud.db"),
                       AEGIS_PUBLIC_ORIGIN=origin, AEGIS_VLLM_BASE_URL="", AEGIS_VLLM_API_KEY="")
    subprocess.run([sys.executable, "-c", "from app import db; db.init_database(); db.create_admin('tls-test-admin', 'synthetic-tls-test-password-2026')"],
                   cwd=ROOT, env=environment, check=True, capture_output=True, timeout=15)
    with (tmp_path / "app.log").open("wb") as app_log, (tmp_path / "proxy.log").open("wb") as proxy_log:
        app = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                                "--port", str(backend_port), "--proxy-headers", "--forwarded-allow-ips", "127.0.0.1",
                                "--no-access-log"], cwd=ROOT, env=environment, stdout=app_log, stderr=app_log)
        proxy = None
        try:
            with requests.Session() as browser:
                browser.trust_env = False
                deadline = time.monotonic() + 40
                while True:
                    try:
                        ready = browser.get(f"http://127.0.0.1:{backend_port}/healthz", timeout=1)
                        if ready.status_code == 200:
                            break
                    except requests.RequestException:
                        pass
                    assert app.poll() is None and time.monotonic() < deadline, "Temporary test app failed to become ready"
                    time.sleep(0.05)
                proxy = subprocess.Popen([NGINX, "-p", str(tmp_path), "-c", str(config_path), "-g", "daemon off;"],
                                         stdout=proxy_log, stderr=proxy_log)
                while True:
                    try:
                        page = browser.get(origin + "/login", verify=str(cert), timeout=1)
                        break
                    except requests.ConnectionError:
                        assert proxy.poll() is None and time.monotonic() < deadline, "Temporary TLS proxy failed to become ready"
                        time.sleep(0.05)
                assert page.status_code == 200
                assert "max-age=" in page.headers["Strict-Transport-Security"]
                csrf = re.search(r'name="csrf_token" value="([^"]+)"', page.text).group(1)
                signed_in = browser.post(origin + "/login", data={"username": "tls-test-admin",
                    "password": "synthetic-tls-test-password-2026", "csrf_token": csrf}, verify=str(cert), timeout=10)
                assert signed_in.status_code == 200 and "Declassification review queue" in signed_in.text
                assert browser.cookies.get_dict().get("aegis_session")
                assert all(cookie.secure for cookie in browser.cookies if cookie.name == "aegis_session")
                assert browser.get(origin + "/login", headers={"Host": "untrusted.example"}, verify=str(cert), timeout=5).status_code == 400
                redirect = browser.get(f"http://127.0.0.1:{http_port}/login", allow_redirects=False, timeout=5)
                assert redirect.status_code == 308 and redirect.headers["Location"] == origin + "/login"
            with requests.Session() as untrusted:
                untrusted.trust_env = False
                untrusted.mount("http://", OtherLoopback())
                response = untrusted.get(f"http://127.0.0.1:{backend_port}/login", headers={
                    "Host": f"127.0.0.1:{tls_port}", "X-Forwarded-Proto": "https"}, timeout=5)
                assert response.status_code == 400
        finally:
            for process in (proxy, app):
                if process is not None:
                    process.terminate()
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)
