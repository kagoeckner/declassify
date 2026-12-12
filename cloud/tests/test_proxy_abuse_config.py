"""Offline proxy contract; an actual NGINX syntax/live check remains separate."""
from __future__ import annotations

import re

from deploy.render_proxy_config import render


def test_limits_only_key_login_and_health_and_preserve_single_proxy_contract():
    config = render("https://training.example")
    maps = re.findall(r"map \$uri (\$\w+) \{([^}]+)\}", config)
    assert len(maps) == 2
    expected = {"$login_limit_key": "/login", "$health_limit_key": "/healthz"}
    for name, body in maps:
        # No broad default IP key: ordinary document/chat/static paths are exempt.
        assert re.findall(r'([^\s;]+)\s+([^;]+);', body) == [
            ("default", '""'), (expected[name], "$binary_remote_addr")]
    assert "limit_req_zone $login_limit_key zone=login_limit:1m rate=30r/m;" in config
    assert "limit_req_zone $health_limit_key zone=health_limit:1m rate=2r/s;" in config
    http_redirect, https = config.split("listen 8443 ssl;")
    assert "limit_req zone=" not in http_redirect
    assert "limit_req zone=login_limit burst=20 nodelay;" in https
    assert "limit_req zone=health_limit burst=10 nodelay;" in https
    assert config.count("proxy_pass http://app:8000;") == 1
    assert config.count("proxy_set_header X-Forwarded-Proto https;") == 1
    assert config.count("proxy_set_header Host $http_host;") == 1
    assert "client_max_body_size 6m;" in config
    assert "client_max_body_size 0;" not in config


def test_rate_response_is_bounded_generic_and_keeps_hsts():
    config = render("https://training.example")
    assert "limit_req_status 429;" in config
    assert "error_page 429 = @request_rate_limited;" in config
    response = re.search(r"location @request_rate_limited \{([^}]+)\}", config).group(1)
    assert "return 429" in response and "Wait briefly and try again." in response
    assert "Retry-After 2 always;" in response and 'Cache-Control "no-store" always;' in response
    assert 'Strict-Transport-Security "max-age=31536000" always;' in response
    assert "proxy_pass" not in response
