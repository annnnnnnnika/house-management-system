from fastapi.testclient import TestClient

from hms.infrastructure.seed import DEMO
from tests.http import PASSWORD, login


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
    assert client.get("/v1/me/accounts", headers=resident).json()["items"] == []
    locked = client.get(account + "/charges", headers=resident)
    assert locked.status_code == 404
    assert "160050" not in locked.text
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
            "lines": [
                {"name": "Отопление", "amount_minor": 125000},
                {"name": "Содержание жилья", "amount_minor": 35050},
            ],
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
    hidden = client.get(charge, headers=outsider)
    assert hidden.status_code == 404
    assert all(field not in hidden.json() for field in ("account_id", "total_minor", "address"))
    detail = client.get(charge, headers=resident).json()
    assert detail["total_minor"] == 160050
    assert [(row["name"], row["amount_minor"]) for row in detail["lines"]] == [
        ("Отопление", 125000),
        ("Содержание жилья", 35050),
    ]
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
