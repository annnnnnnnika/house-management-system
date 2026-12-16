from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, text
from sqlalchemy.engine import Engine

from hms.expiry import expire_batch
from hms.infrastructure.clock import SystemClock
from hms.infrastructure.seed import DEMO
from tests.http import ORIGIN, SECRET, login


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


@pytest.mark.parametrize("sweep_first", [False, True])
def test_expiry_visible_before_sweep_and_committed_once(
    client: TestClient,
    migrated_postgres: Engine,
    sweep_first: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("hms.progress.MARKER", tmp_path / "progress")
    monkeypatch.setattr("hms.progress._next_write", 0.0)
    resident = login(client, "resident")
    started = client.post(
        f"/v1/charges/{DEMO.charge}/payments", headers={**resident, "Idempotency-Key": "wait"}
    )
    url = started.headers["Location"]
    history = f"/v1/accounts/{DEMO.account}/payments"

    def check_pending(expected: bool) -> None:
        detail = client.get(f"/v1/charges/{DEMO.charge}", headers=resident).json()
        items = client.get(f"/v1/accounts/{DEMO.account}/charges", headers=resident).json()["items"]
        assert detail["status"] == "published"
        assert client.get(url, headers=resident).json()["can_simulate"] is expected
        assert detail["has_pending_payment"] is expected
        assert [x["has_pending_payment"] for x in items] == [expected, False]

    check_pending(True)
    with migrated_postgres.begin() as conn:
        conn.execute(
            text("UPDATE payment SET created_at=now()-interval '16 minutes' WHERE status='pending'")
        )
    assert client.get(url, headers=resident).json()["reason"] == "expired"
    assert client.get(history + "?status=pending", headers=resident).json()["items"] == []
    failed = client.get(history + "?status=failed", headers=resident).json()["items"]
    assert failed == [client.get(url, headers=resident).json()]
    check_pending(False)
    if sweep_first:
        assert expire_batch(migrated_postgres, SystemClock()) == 1
        assert (tmp_path / "progress").is_file()
    response = client.post(url + "/simulate", headers=resident, json={"outcome": "succeeded"})
    assert response.status_code == 409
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


def test_charge_summary_and_detail_match_resident_requirements(client: TestClient) -> None:
    resident = login(client, "resident")
    charges = f"/v1/accounts/{DEMO.account}/charges"
    listing = client.get(charges, headers=resident)
    assert listing.status_code == 200
    assert [(item["period"], item["status"]) for item in listing.json()["items"]] == [
        ("2025-02", "published"),
        ("2025-01", "paid"),
    ]
    assert client.get(charges, params={"period": "2025-13"}, headers=resident).status_code == 422
    empty = client.get(charges, params={"period": "2025-04"}, headers=resident)
    assert empty.status_code == 200 and empty.json()["items"] == []

    detail = client.get(f"/v1/charges/{DEMO.charge}", headers=resident)
    assert detail.status_code == 200
    assert detail.json()["account_id"] == str(DEMO.account)
    assert detail.json()["period"] == "2025-02"
    assert detail.json()["balance_minor"] == detail.json()["total_minor"] == 160050
    assert sum(line["amount_minor"] for line in detail.json()["lines"]) == 160050


def test_payment_attempt_can_only_be_resolved_by_its_initiator(client: TestClient) -> None:
    resident = login(client, "resident")
    co_resident = login(client, "co-resident")
    path = f"/v1/charges/{DEMO.charge}/payments"
    attempt = client.post(path, headers={**resident, "Idempotency-Key": "start"})
    assert attempt.status_code == 201
    location = attempt.headers["Location"]
    assert attempt.json()["can_simulate"] is True
    history = f"/v1/accounts/{DEMO.account}/payments?status=pending"
    for viewer, allowed in (
        (resident, True),
        (co_resident, False),
        (login(client, "specialist"), False),
    ):
        item = client.get(location, headers=viewer).json()
        assert item["can_simulate"] is allowed
        assert "actor_id" not in item
        assert client.get(history, headers=viewer).json()["items"] == [item]
    denied = client.post(location + "/simulate", headers=co_resident, json={"outcome": "failed"})
    assert denied.status_code == 404
    assert client.get(location, headers=resident).json()["status"] == "pending"
    resolved = client.post(location + "/simulate", headers=resident, json={"outcome": "failed"})
    assert resolved.status_code == 200 and resolved.json()["status"] == "failed"
    assert resolved.json()["can_simulate"] is False
