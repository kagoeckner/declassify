"""Runtime configuration with conservative, explicit defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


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
    vllm_model: str = os.getenv("AEGIS_VLLM_MODEL", "Qwen/Qwen2.5-0.5B-Instruct")
    vllm_model_revision: str = os.getenv(
        "AEGIS_VLLM_MODEL_REVISION", "7ae557604adf67be50417f59c2c2f167def9a775"
    )
    vllm_timeout_seconds: int = int(os.getenv("AEGIS_VLLM_TIMEOUT_SECONDS", "120"))

    @property
    def is_production(self) -> bool:
        return self.environment.lower() == "production"

    @property
    def local_demo(self) -> bool:
        return self.environment.lower() == "demo" and self.demo_mode

    def validate(self) -> None:
        if self.demo_mode and not self.local_demo:
            raise ValueError("Demo mode requires AEGIS_ENV=demo; use it only on loopback.")
        if self.is_production and not self.secure_cookies:
            raise ValueError("Production requires AEGIS_SECURE_COOKIES=true and HTTPS.")
        if self.session_hours <= 0:
            raise ValueError("AEGIS_SESSION_HOURS must be positive.")
        if not 1 <= self.vllm_timeout_seconds <= 120:
            raise ValueError("AEGIS_VLLM_TIMEOUT_SECONDS must be between 1 and 120.")


settings = Settings()
