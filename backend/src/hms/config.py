from typing import Literal

from pydantic import AnyHttpUrl, Field, PostgresDsn, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="forbid")

    app_env: Literal["development", "test", "production"] = "development"
    app_version: str = Field(default="0.12.0", pattern=r"^[a-zA-Z0-9._-]{1,64}$")
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    port: int = Field(default=8000, ge=1, le=65535)
    valkey_url: SecretStr | None = None
    summary_ttl: int = Field(default=60, ge=1, le=60)
    database_url: SecretStr
    signing_secret: SecretStr = Field(min_length=32)
    public_origin: str = "http://localhost:8000"
    demo_enabled: bool = False
    demo_password: SecretStr | None = None

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: SecretStr) -> SecretStr:
        url = value.get_secret_value()
        if not url.startswith(("postgresql://", "postgres://")):
            raise ValueError("use a PostgreSQL connection URI")
        PostgresDsn(url)
        return value

    @field_validator("public_origin")
    @classmethod
    def validate_origin(cls, value: str) -> str:
        url = AnyHttpUrl(value)
        if url.path not in ("", "/") or url.username or url.password or url.query or url.fragment:
            raise ValueError("use an origin with no path or credentials")
        return value.rstrip("/")

    @model_validator(mode="after")
    def check_production(self) -> "Settings":
        if self.app_env == "production" and (
            self.demo_enabled
            or self.signing_secret.get_secret_value().startswith("hms-local-")
            or not self.public_origin.startswith("https://")
        ):
            raise ValueError(
                "production requires HTTPS, a deployment secret and disabled demo mode"
            )
        return self
