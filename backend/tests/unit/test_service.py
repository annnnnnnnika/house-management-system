import json
import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from pytest import LogCaptureFixture, MonkeyPatch

from hms.api.app import create_app
from hms.config import Settings
from hms.logging import JsonFormatter


@pytest.fixture(autouse=True)
def clear_settings_environment(monkeypatch: MonkeyPatch) -> None:
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SIGNING_SECRET", "test-signing-key-" + "0" * 32)


@pytest.fixture
def settings() -> Settings:
    return Settings(  # type: ignore[call-arg]
        _env_file=None,
        database_url=SecretStr("postgresql://hms:sentinel@localhost/hms"),
        app_env="test",
        app_version="sha-test",
    )


@pytest.mark.parametrize("port", ["abc", "70000", "0"], ids=["text", "too-high", "zero"])
def test_settings_reject_invalid_ports(monkeypatch: MonkeyPatch, port: str) -> None:
    monkeypatch.setenv("PORT", port)
    monkeypatch.setenv("DATABASE_URL", "postgresql://hms@localhost/hms")
    with pytest.raises(ValidationError, match="port"):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_settings_reject_missing_database_url() -> None:
    with pytest.raises(ValidationError, match="database_url"):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_settings_reject_unknown_dotenv_key(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("DATABASE_URL=postgresql://hms@localhost/hms\nPORRT=9000\n")
    with pytest.raises(ValidationError, match="porrt"):
        Settings(_env_file=env_file)  # type: ignore[call-arg]


def test_settings_accept_valid_environment(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setenv("PORT", "8080")
    monkeypatch.setenv("DATABASE_URL", "postgresql://hms@localhost/hms")
    config = Settings(_env_file=None)  # type: ignore[call-arg]
    assert config.port == 8080


def test_liveness_is_independent_of_storage(settings: Settings) -> None:
    def unavailable(_: str) -> bool:
        pytest.fail("Liveness accessed PostgreSQL")

    client = TestClient(create_app(settings, check_database=unavailable))

    response = client.get("/health", headers={"X-Request-Id": "client-request"})

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["x-request-id"] == "client-request"


def test_version_and_environment_are_supplied_by_factory(settings: Settings) -> None:
    client = TestClient(create_app(settings))
    assert client.get("/version").json() == {"version": "sha-test", "environment": "test"}
    assert client.get("/docs").status_code == 404


@pytest.mark.parametrize("reachable, status", [(True, 200), (False, 503)], ids=["ready", "offline"])
def test_readiness_distinguishes_database_state(
    settings: Settings, reachable: bool, status: int
) -> None:
    client = TestClient(create_app(settings, check_database=lambda _: reachable))
    response = client.get("/ready")
    assert response.status_code == status
    if not reachable:
        assert response.headers["content-type"] == "application/problem+json"
        assert response.json()["request_id"] == response.headers["x-request-id"]
        assert "sentinel" not in response.text


def test_request_log_uses_safe_fields(settings: Settings, caplog: LogCaptureFixture) -> None:
    client = TestClient(create_app(settings))
    with caplog.at_level(logging.INFO, logger="hms"):
        response = client.get("/private@example.invalid?password=secret")

    record = next(record for record in caplog.records if record.getMessage() == "request_handled")
    payload = json.loads(JsonFormatter().format(record))
    assert payload["request_id"] == response.headers["x-request-id"]
    assert payload["route"] == "unmatched"
    assert payload["timestamp"].endswith("+00:00")
    assert "secret" not in json.dumps(payload)
    assert "private@example.invalid" not in json.dumps(payload)


def test_internal_exception_produces_neutral_problem(settings: Settings) -> None:
    def failing_probe(_: str) -> bool:
        raise RuntimeError("password=sentinel")

    client = TestClient(create_app(settings, check_database=failing_probe))
    response = client.get("/ready", headers={"X-Request-Id": "user@example.invalid"})
    assert response.status_code == 500
    assert "sentinel" not in response.text
    assert len(response.headers["x-request-id"]) == 32


def test_invalid_configuration_stops_cli_without_printing_credentials(
    monkeypatch: MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    from hms.__main__ import main

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DATABASE_URL", "postgresql://test:sentinel@localhost/hms")
    monkeypatch.setenv("PORT", "70000")

    assert main() == 2
    error = capsys.readouterr().err
    assert "PORT" in error
    assert "sentinel" not in error


@pytest.mark.parametrize(
    ("path", "status"),
    [("/health", 200), ("/v1/me", 401), ("/v1/nonexistent", 404)],
)
def test_security_headers_on_success_and_error(settings: Settings, path: str, status: int) -> None:
    with TestClient(create_app(settings)) as client:
        response = client.get(path)

    assert response.status_code == status
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
    if path.startswith("/v1/"):
        assert response.headers["Cache-Control"] == "no-store"
