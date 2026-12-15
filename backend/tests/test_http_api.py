from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import event, text
from sqlalchemy.engine import Engine

from hms.api.app import create_app
from hms.api.contract import load_contract
from hms.config import Settings
from hms.expiry import expire_batch
from hms.infrastructure.clock import SystemClock
from hms.infrastructure.seed import DEMO, seed_demo

SECRET = "hms-test-signing-key-with-at-least-32-characters"
PASSWORD = "disposable-api-test"
ORIGIN = {"Origin": "http://localhost:8000"}


@pytest.fixture
def config() -> Settings:
    return Settings(  # type: ignore[call-arg]
        _env_file=None,
        database_url=SecretStr("postgresql://test@localhost/test"),
        signing_secret=SecretStr(SECRET),
        app_env="test",
        public_origin=ORIGIN["Origin"],
        demo_enabled=True,
    )


@pytest.fixture
def client(migrated_postgres: Engine, config: Settings) -> Iterator[TestClient]:
    seed_demo(migrated_postgres, PASSWORD)
    with TestClient(create_app(config, database_engine=migrated_postgres)) as client:
        yield client


def login(client: TestClient, label: str) -> dict[str, str]:
    response = client.post(
        "/v1/auth/token", json={"email": f"{label}@hms.example", "password": PASSWORD}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_contract_matches_every_registered_versioned_method(config: Settings) -> None:
    app = create_app(config)
    runtime_paths = FastAPI.openapi(app)["paths"]
    actual = {
        (path, method)
        for path, methods in runtime_paths.items()
        if path.startswith("/v1/")
        for method in methods
    }
    spec = load_contract()
    expected = {(path, method) for path, methods in spec["paths"].items() for method in methods}
    assert len(expected) == 33
    assert actual == expected
    for operations in spec["paths"].values():
        for operation in operations.values():
            if operation.get("security") == [{"bearerAuth": []}]:
                assert "401" in operation["responses"]
            if body := operation.get("requestBody"):
                assert "example" in body["content"]["application/json"]
            for code, response in operation["responses"].items():
                if code in {"200", "201"}:
                    assert "example" in response["content"]["application/json"]


def test_access_and_refresh_rotation_revoke_replayed_family(client: TestClient) -> None:
    auth = login(client, "resident")
    old_refresh = client.cookies["hms_refresh"]
    assert client.get("/v1/me", headers=auth).status_code == 200
    assert (
        client.post("/v1/auth/refresh", headers={"Origin": "https://other.invalid"}).status_code
        == 403
    )
    rotated = client.post("/v1/auth/refresh", headers=ORIGIN)
    assert rotated.status_code == 200, rotated.text
    assert "httponly" in rotated.headers["Set-Cookie"].lower()
    replacement = client.cookies["hms_refresh"]
    assert replacement != old_refresh
    client.cookies.clear()
    client.cookies.set("hms_refresh", old_refresh)
    assert client.post("/v1/auth/refresh", headers=ORIGIN).status_code == 401
    client.cookies.clear()
    client.cookies.set("hms_refresh", replacement)
    assert client.post("/v1/auth/refresh", headers=ORIGIN).status_code == 401


def test_access_rejects_missing_expired_and_wrong_kind(client: TestClient) -> None:
    assert client.get("/v1/me").status_code == 401
    now = datetime.now(UTC)
    for expires, kind in (
        (now - timedelta(seconds=1), "at+jwt"),
        (now + timedelta(seconds=60), "rt+jwt"),
    ):
        token = jwt.encode(
            {
                "sub": str(DEMO.resident),
                "iss": "hms",
                "aud": "hms-web",
                "iat": now,
                "exp": expires,
                "jti": str(uuid4()),
            },
            SECRET,
            algorithm="HS256",
            headers={"typ": kind},
        )
        reply = client.get("/v1/me", headers={"Authorization": f"Bearer {token}"})
        assert reply.status_code == 401
        assert reply.headers["WWW-Authenticate"] == "Bearer"
        assert reply.headers["X-Request-Id"] == reply.json()["request_id"]
        assert reply.headers["content-type"] == "application/problem+json"
    assert client.get("/openapi.json").status_code == 404


def test_password_failures_are_neutral_and_throttled(client: TestClient) -> None:
    for email in ("resident@hms.example", "absent@hms.example"):
        responses = [
            client.post("/v1/auth/token", json={"email": email, "password": "wrong"})
            for _ in range(5)
        ]
        assert all(
            r.status_code == 401 and r.json()["type"].endswith("invalid_credentials")
            for r in responses
        )
        throttled = client.post("/v1/auth/token", json={"email": email, "password": "wrong"})
        assert throttled.status_code == 429
        assert int(throttled.headers["Retry-After"]) > 0


def test_invitation_charge_and_payment_through_http(client: TestClient) -> None:
    representative = login(client, "representative")
    specialist = login(client, "specialist")
    outsider = login(client, "outsider")
    register = client.post(
        "/v1/auth/register", json={"email": "new@hms.example", "password": PASSWORD}
    )
    assert register.status_code == 201
    assert (
        client.post(
            "/v1/auth/register",
            json={
                "email": "elevated@hms.example",
                "password": PASSWORD,
                "role": "specialist",
            },
        ).status_code
        == 422
    )
    resident = login(client, "new")
    account = f"/v1/accounts/{DEMO.account}"
    issued = client.post(
        account + "/invitations", headers=representative, json={"email": "new@hms.example"}
    )
    assert issued.status_code == 200, issued.text
    redeemed = client.post(
        "/v1/invitations/redeem", headers=resident, json={"code": issued.json()["code"]}
    )
    assert redeemed.status_code == 200, redeemed.text
    assert client.get("/v1/me/accounts", headers=resident).json()["items"][0]["id"] == str(
        DEMO.account
    )

    prepared = client.post(
        account + "/charges",
        headers=specialist,
        json={
            "period": "2025-03",
            "lines": [{"name": "Отопление", "amount_minor": 125000}],
        },
    )
    assert prepared.status_code == 201, prepared.text
    charge = prepared.headers["Location"]
    assert client.get(charge, headers=resident).status_code == 404
    assert (
        client.post(
            account + "/charges",
            headers=resident,
            json={
                "period": "2025-04",
                "lines": [],
            },
        ).status_code
        == 403
    )
    assert client.patch(charge, headers=specialist, json={"lines": []}).status_code == 428
    changed = client.patch(
        charge,
        headers={**specialist, "If-Match": prepared.headers["ETag"]},
        json={
            "lines": [{"name": "Отопление", "amount_minor": 160050}],
        },
    )
    assert changed.status_code == 200
    assert (
        client.patch(
            charge, headers={**specialist, "If-Match": prepared.headers["ETag"]}, json={"lines": []}
        ).status_code
        == 412
    )
    url = charge + "/publish"
    headers = {**specialist, "Idempotency-Key": "pub"}
    assert client.post(url, headers=headers).status_code == 428
    stale = {**headers, "If-Match": prepared.headers["ETag"]}
    assert client.post(url, headers=stale).status_code == 412
    assert client.get(charge, headers=resident).status_code == 404
    current = {**headers, "If-Match": changed.headers["ETag"]}
    published = client.post(url, headers=current)
    assert client.post(url, headers=current).json() == published.json()
    assert client.post(url, headers=stale).status_code == 422
    assert published.status_code == 200
    assert client.get(charge, headers=outsider).status_code == 404
    pay_headers = {**resident, "Idempotency-Key": "initial-payment"}
    assert (
        client.post(charge + "/payments", headers=pay_headers, json={"amount_minor": 1}).status_code
        == 422
    )
    attempt = client.post(charge + "/payments", headers=pay_headers)
    assert attempt.status_code == 201, attempt.text
    assert client.post(charge + "/payments", headers=pay_headers).json() == attempt.json()
    assert (
        client.post(f"/v1/charges/{DEMO.charge}/payments", headers=pay_headers).status_code == 422
    )
    result = client.post(
        attempt.headers["Location"] + "/simulate", headers=resident, json={"outcome": "succeeded"}
    )
    assert result.status_code == 200 and result.json()["status"] == "succeeded"
    assert client.get(charge, headers=specialist).json()["balance_minor"] == 0
    assert all(
        "actor_id" not in p
        for p in client.get(account + "/payments", headers=resident).json()["items"]
    )

    assert (
        client.get(charge, headers=resident).json()["successful_payment_id"] == result.json()["id"]
    )
    members = client.get(account + "/memberships", headers=representative).json()["items"]
    assert any(m["email"] == "new@hms.example" for m in members)
    assert client.get(account + "/memberships", headers=resident).status_code == 403
    membership = f"/v1/memberships/{redeemed.json()['id']}"
    assert client.delete(membership, headers=representative).status_code == 409
    assert (
        client.delete(membership + "?confirm_last=true", headers=representative).status_code == 204
    )
    assert client.get(charge, headers=resident).status_code == 404
    assert client.post(charge + "/payments", headers=pay_headers).status_code == 404


def test_reports_announcements_and_cursor_scope(client: TestClient) -> None:
    resident = login(client, "resident")
    representative = login(client, "representative")
    root = f"/v1/houses/{DEMO.house}"
    assert client.get("/v1/me/houses", headers=resident).json()["items"][0]["roles"] == ["resident"]
    assert client.get(root + "/accounts", headers=representative).status_code == 200
    assert client.get(root + "/reports", headers=resident).status_code == 200
    invalid_report = client.post(
        root + "/reports",
        headers=representative,
        json={
            "period": "2025-03",
            "expenses": [
                {"category": "Уборка", "explanation": "", "amount_minor": 125000},
                {"category": " УБОРКА ", "explanation": "", "amount_minor": 1000},
            ],
        },
    )
    assert invalid_report.status_code == 422
    assert invalid_report.json()["errors"][0]["field"] == "body.expenses.1.category"
    report = client.post(
        root + "/reports",
        headers=representative,
        json={
            "period": "2025-03",
            "expenses": [{"category": "Уборка", "explanation": "Подъезд", "amount_minor": 125000}],
        },
    )
    assert report.status_code == 201, report.text
    url = report.headers["Location"]
    assert client.get(url, headers=resident).status_code == 404
    for headers, code in [({}, 428), ({"If-Match": '"9"'}, 412)]:
        assert (
            client.post(
                url + "/publish", headers={**representative, **headers, "Idempotency-Key": "report"}
            ).status_code
            == code
        )
    published = client.post(
        url + "/publish",
        headers={**representative, "If-Match": report.headers["ETag"], "Idempotency-Key": "report"},
    )
    assert published.status_code == 200
    assert client.get(url, headers=resident).json()["expenses"][0]["share_basis_points"] == 10000
    revision = client.post(
        url + "/revisions", headers=representative, json={"reason": "Уточнить статью"}
    )
    assert revision.status_code == 201
    final = client.post(
        revision.headers["Location"] + "/publish",
        headers={
            **representative,
            "If-Match": revision.headers["ETag"],
            "Idempotency-Key": "revision",
        },
    )
    assert final.status_code == 200
    assert client.get(url, headers=resident).status_code == 404
    announcement = client.post(
        root + "/announcements",
        headers=representative,
        json={"title": "Работы", "body": "<b>Текст</b>"},
    )
    assert announcement.status_code == 201
    notice = announcement.headers["Location"]
    for headers, code in [({}, 428), ({"If-Match": '"9"'}, 412)]:
        assert (
            client.post(
                notice + "/publish",
                headers={**representative, **headers, "Idempotency-Key": "notice"},
            ).status_code
            == code
        )
    assert (
        client.post(
            notice + "/publish",
            headers={
                **representative,
                "If-Match": announcement.headers["ETag"],
                "Idempotency-Key": "notice",
            },
        ).status_code
        == 200
    )
    feed = root + "/announcements"
    first_notice = client.get(feed + "?limit=1", headers=resident).json()
    assert first_notice["next_cursor"]
    following = client.get(feed, headers=resident, params={"cursor": first_notice["next_cursor"]})
    assert following.json()["items"][0]["id"] != first_notice["items"][0]["id"]
    assert client.get(notice, headers=resident).json()["body"] == "<b>Текст</b>"
    assert client.post(notice + "/archive", headers=representative).status_code == 200
    assert client.get(notice, headers=resident).status_code == 404

    first = client.get("/v1/me/accounts?limit=1", headers=resident).json()
    cursor = first["next_cursor"]
    assert cursor
    second = client.get("/v1/me/accounts", headers=resident, params={"cursor": cursor}).json()
    assert first["items"][0]["id"] != second["items"][0]["id"]
    assert (
        client.get(root + "/reports", headers=resident, params={"cursor": cursor}).status_code
        == 422
    )


def test_expiry_visible_before_sweep_and_committed_once(
    client: TestClient, migrated_postgres: Engine
) -> None:
    resident = login(client, "resident")
    started = client.post(
        f"/v1/charges/{DEMO.charge}/payments", headers={**resident, "Idempotency-Key": "wait"}
    )
    url = started.headers["Location"]
    history = f"/v1/accounts/{DEMO.account}/payments"
    with migrated_postgres.begin() as conn:
        conn.execute(
            text("UPDATE payment SET created_at=now()-interval '16 minutes' WHERE status='pending'")
        )
    assert client.get(url, headers=resident).json()["reason"] == "expired"
    assert client.get(history + "?status=pending", headers=resident).json()["items"] == []
    failed = client.get(history + "?status=failed", headers=resident).json()["items"]
    assert failed == [client.get(url, headers=resident).json()]
    assert expire_batch(migrated_postgres, SystemClock()) == 1
    assert expire_batch(migrated_postgres, SystemClock()) == 0
    with migrated_postgres.connect() as conn:
        assert (
            conn.scalar(text("SELECT count(*) FROM outbox WHERE event_type='PaymentFailed'")) == 1
        )
    assert client.get(url, headers=resident).json() == failed[0]


def test_charge_cursor_limits_sql_and_preserves_filters(
    client: TestClient, migrated_postgres: Engine
) -> None:
    resident = login(client, "resident")
    url = f"/v1/accounts/{DEMO.account}/charges"
    statements: list[str] = []

    @event.listens_for(migrated_postgres, "before_cursor_execute")
    def capture(conn: object, cursor: object, statement: str, *args: object) -> None:
        statements.append(statement)

    first = client.get(url + "?limit=1", headers=resident).json()
    assert [row["id"] for row in first["items"]] == [str(DEMO.charge)]
    assert not any("FROM charge_line" in sql for sql in statements)
    assert any("FROM charge WHERE" in sql and "LIMIT" in sql for sql in statements)
    cursor = first["next_cursor"]
    assert cursor
    second = client.get(url, params={"cursor": cursor}, headers=resident).json()
    assert second["next_cursor"] is None
    assert [row["id"] for row in second["items"]] == [str(DEMO.paid_charge)]
    assert client.get(url + "?status=paid", headers=resident).json() == second
    assert (
        client.get(url, params={"cursor": cursor, "status": "paid"}, headers=resident).status_code
        == 422
    )
    assert client.get(url + "?status=draft", headers=resident).json()["items"] == []
