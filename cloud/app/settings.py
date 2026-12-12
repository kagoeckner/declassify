"""Runtime configuration with conservative, explicit defaults."""

from __future__ import annotations

import os
import ipaddress
import re
import stat
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _read_model_key_file(path: Path) -> str:
    """Read one private, immutable-mounted key without following a file symlink."""
    if not path.is_absolute():
        raise ValueError("The model secret file must use an absolute path")
    descriptor = None
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
        details = os.fstat(descriptor)
        if not stat.S_ISREG(details.st_mode) or stat.S_IMODE(details.st_mode) not in {0o400, 0o440}:
            raise ValueError("The model secret file must be regular and read-only with mode0400 or0440")
        if not 1 <= details.st_size <= 4097:
            raise ValueError("The model secret file must contain one nonempty API key")
        raw = os.read(descriptor, 4097)
        key = raw.decode("ascii").removesuffix("\n")
        if not 1 <= len(key) <= 4096 or any(not 33 <= ord(character) <= 126 for character in key):
            raise ValueError("The model secret file must contain one nonempty API key")
        return key
    except (OSError, UnicodeError):
        raise ValueError("The model secret file cannot be read securely") from None
    finally:
        if descriptor is not None:
            os.close(descriptor)


def _valid_production_origin(value: str) -> bool:
    try:
        if any(ord(character) <= 32 or ord(character) >= 127 for character in value):
            return False
        parsed = urlsplit(value)
        hostname = parsed.hostname
        if (
            parsed.scheme != "https" or not hostname or parsed.username is not None
            or parsed.password is not None or parsed.query or parsed.fragment
            or parsed.path not in {"", "/"} or (parsed.port is not None and not 1 <= parsed.port <= 65535)
        ):
            return False
        try:
            ipaddress.ip_address(hostname)
        except ValueError:
            if len(hostname) > 253 or any(
                not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
                for label in hostname.rstrip(".").split(".")
            ):
                return False
        return True
    except (ValueError, TypeError):
        return False


@dataclass(frozen=True)
class Settings:
    app_name: str = "declassify"
    environment: str = os.getenv("AEGIS_ENV", "cloud")
    demo_mode: bool = _env_bool("AEGIS_DEMO_MODE", False)
    database_path: Path = Path(
        os.getenv("AEGIS_DATABASE_PATH", PROJECT_ROOT / "data" / "runtime" / "cloud.db")
    )
    session_hours: int = int(os.getenv("AEGIS_SESSION_HOURS", "8"))
    secure_cookies: bool = _env_bool("AEGIS_SECURE_COOKIES", False)
    max_upload_bytes: int = int(os.getenv("AEGIS_MAX_UPLOAD_BYTES", str(5 * 1024 * 1024)))
    max_pdf_pages: int = int(os.getenv("AEGIS_MAX_PDF_PAGES", "100"))
    daily_review_quota: int = int(os.getenv("AEGIS_DAILY_REVIEW_QUOTA", "100"))
    public_origin: str = os.getenv("AEGIS_PUBLIC_ORIGIN", "http://127.0.0.1:8000")
    guidance_profile: str = os.getenv(
        "AEGIS_GUIDANCE_PROFILE", "STATE-REFERRAL-WAIVER-2026-DEMO"
    )
    vllm_base_url: str = os.getenv("AEGIS_VLLM_BASE_URL", "")
    vllm_api_key: str = field(default_factory=lambda: os.getenv("AEGIS_VLLM_API_KEY", ""), repr=False)
    vllm_api_key_file: Path | None = field(
        default_factory=lambda: Path(os.environ["AEGIS_VLLM_API_KEY_FILE"]) if os.getenv("AEGIS_VLLM_API_KEY_FILE") else None,
        repr=False,
    )
    vllm_model: str = os.getenv("AEGIS_VLLM_MODEL", "Qwen/Qwen2.5-0.5B-Instruct")
    vllm_model_revision: str = os.getenv(
        "AEGIS_VLLM_MODEL_REVISION", "7ae557604adf67be50417f59c2c2f167def9a775"
    )
    vllm_timeout_seconds: int = int(os.getenv("AEGIS_VLLM_TIMEOUT_SECONDS", "120"))
    enable_experimental_guidance: bool = field(
        default_factory=lambda: _env_bool("AEGIS_ENABLE_EXPERIMENTAL_GUIDANCE", False)
    )
    enable_demo_reset: bool = field(default_factory=lambda: _env_bool("AEGIS_ENABLE_DEMO_RESET", False))

    def __post_init__(self) -> None:
        if self.vllm_api_key_file is not None:
            if self.vllm_api_key:
                raise ValueError("Configure the model API key through the environment or a secret file, not both")
            object.__setattr__(self, "vllm_api_key", _read_model_key_file(Path(self.vllm_api_key_file)))

    @property
    def is_production(self) -> bool:
        return isinstance(self.environment, str) and self.environment.lower() == "production"

    @property
    def local_demo(self) -> bool:
        return isinstance(self.environment, str) and self.environment.lower() == "demo" and self.demo_mode

    def validate(self) -> None:
        if not isinstance(self.environment, str) or self.environment.lower() not in {"cloud", "demo", "production"}:
            raise ValueError("AEGIS_ENV must be cloud, demo or production; unrecognized modes cannot start.")
        if type(self.enable_experimental_guidance) is not bool:
            raise ValueError("Experimental guidance must be enabled or disabled explicitly.")
        if type(self.enable_demo_reset) is not bool:
            raise ValueError("Demo reset must be enabled or disabled explicitly.")
        if self.demo_mode and not self.local_demo:
            raise ValueError("Demo mode requires AEGIS_ENV=demo; use it only on loopback.")
        if self.is_production and not self.secure_cookies:
            raise ValueError("Production requires AEGIS_SECURE_COOKIES=true and HTTPS.")
        if self.is_production and not _valid_production_origin(self.public_origin):
            raise ValueError("Production requires one HTTPS public origin without credentials, query, fragment or a path prefix.")
        if self.session_hours <= 0:
            raise ValueError("AEGIS_SESSION_HOURS must be positive.")
        if not 1 <= self.vllm_timeout_seconds <= 120:
            raise ValueError("AEGIS_VLLM_TIMEOUT_SECONDS must be between 1 and 120.")


settings = Settings()
