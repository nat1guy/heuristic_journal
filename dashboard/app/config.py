from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """App settings. Override with DASHBOARD_* env vars or a .env file."""

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env", env_prefix="DASHBOARD_", extra="ignore"
    )

    db_path: str = str(BASE_DIR / "data" / "dashboard.db")
    # IANA name like "America/New_York". Empty means the machine's local timezone.
    timezone: str = ""
    # Hardcover personal access token (hardcover.app/account/api). Keep it in .env only.
    hardcover_token: str = ""
