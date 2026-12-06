#!/usr/bin/env python3
"""Render a reviewed HTTPS origin into the fixed proxy configuration offline."""
import argparse
import ipaddress
import os
from pathlib import Path
import re
from urllib.parse import urlsplit


def render(origin: str) -> str:
    parsed = urlsplit(origin)
    if (
        parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
        or parsed.query or parsed.fragment or parsed.path not in {"", "/"}
        or (parsed.port is not None and not 1 <= parsed.port <= 65535)
        or any(ord(character) <= 32 or ord(character) >= 127 for character in origin)
        or not re.fullmatch(r"[A-Za-z0-9.:[\]-]+", parsed.netloc)
    ):
        raise ValueError("Use a certificate-matching HTTPS origin without a path prefix")
    hostname = parsed.hostname
    try:
        address = ipaddress.ip_address(hostname)
        if address.version == 6:
            hostname = "[" + hostname + "]"
    except ValueError:
        if len(hostname) > 253 or any(not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label) for label in hostname.rstrip(".").split(".")):
            raise ValueError("Use a valid HTTPS hostname or IP address") from None
    template = Path(__file__).with_name("nginx.conf.template").read_text()
    return template.replace("@@SERVER_NAME@@", hostname).replace("@@PUBLIC_ORIGIN@@", origin.rstrip("/"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    content = render(args.origin)
    descriptor = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o444)
    with os.fdopen(descriptor, "w") as handle:
        handle.write(content)
    print("Proxy configuration prepared; certificate trust and live TLS still require verification.")


if __name__ == "__main__":
    main()
