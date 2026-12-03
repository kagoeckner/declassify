"""Runtime configuration with conservative, explicit defaults."""

from __future__ import annotations

import os
from dataclasses import dataclass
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
    environment: str = os.getenv("AEGIS_ENV", "demo")
    demo_mode: bool = _env_bool("AEGIS_DEMO_MODE", True)
    database_path: Path = Path(
        os.getenv("AEGIS_DATABASE_PATH", PROJECT_ROOT / "data" / "runtime" / "aegis.db")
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

    @property
    def is_production(self) -> bool:
        return self.environment.lower() == "production"


settings = Settings()
