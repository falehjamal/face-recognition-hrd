"""
Configuration loader for Face Recognition HRD Service.

Aligned with Laravel HRD (stancl/tenancy):
- Central DB: hrd_central (tenants table)
- Tenant DB: {TENANCY_DATABASE_PREFIX}{tenant_id} e.g. hrd_tenant_demo
"""

import os
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

ENV_PATH = Path(__file__).resolve().parent.parent / ".env"
load_dotenv(ENV_PATH)


class Settings:
    """Application settings loaded from environment variables."""

    # Central (gateway) database — same as HRD DB_* / connection central
    DB_HOST: str = os.getenv("DB_HOST", "127.0.0.1")
    DB_PORT: int = int(os.getenv("DB_PORT", "3306"))
    DB_DATABASE: str = os.getenv("DB_DATABASE", "hrd_central")
    DB_USERNAME: str = os.getenv("DB_USERNAME", "root")
    DB_PASSWORD: str = os.getenv("DB_PASSWORD", "")

    # Stancl tenancy DB naming (must match HRD TENANCY_DATABASE_PREFIX)
    TENANCY_DATABASE_PREFIX: str = os.getenv("TENANCY_DATABASE_PREFIX", "hrd_tenant_")

    # Shared credentials for tenant DBs (Laragon / typical local setup)
    TENANT_DB_HOST: str = os.getenv("TENANT_DB_HOST") or DB_HOST
    TENANT_DB_PORT: int = int(os.getenv("TENANT_DB_PORT") or DB_PORT)
    TENANT_DB_USERNAME: str = os.getenv("TENANT_DB_USERNAME") or DB_USERNAME
    TENANT_DB_PASSWORD: str = os.getenv("TENANT_DB_PASSWORD", DB_PASSWORD)

    # Redis cache
    REDIS_HOST: str = os.getenv("REDIS_HOST", "127.0.0.1")
    REDIS_PORT: int = int(os.getenv("REDIS_PORT", "6379"))
    REDIS_DB: int = int(os.getenv("REDIS_DB", "1"))
    REDIS_PASSWORD: Optional[str] = os.getenv("REDIS_PASSWORD") or None

    # Cache TTL (seconds)
    TENANT_CACHE_TTL: int = int(os.getenv("TENANT_CACHE_TTL", "300"))
    ENCODING_CACHE_TTL: int = int(os.getenv("ENCODING_CACHE_TTL", "60"))

    # Optional API key (X-API-Key). Empty = disabled (local only).
    API_KEY: str = os.getenv("API_KEY", "")

    # Face match default threshold (cosine distance)
    DEFAULT_THRESHOLD: float = float(os.getenv("DEFAULT_THRESHOLD", "0.35"))


settings = Settings()
