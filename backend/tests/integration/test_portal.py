from fastapi.testclient import TestClient

from hms.infrastructure.seed import DEMO
from tests.http import login


def test_personal_reply_and_notifications(client: TestClient) -> None:
    author = login(client, "resident")
    neighbor = login(client, "co-resident")
    staff = login(client, "representative")
    account = f"/v1/accounts/{DEMO.account}/inquiries"
    house = f"/v1/houses/{DEMO.house}/inquiries"
    body = {"body": "Плохо закрывается дверь"}
    assert client.post(account, headers=staff, json=body).status_code == 404
    assert client.post(account, headers=author, json={"body": " "}).status_code == 422
    key = client.post(account, headers=author, json=body).json()["id"]
    assert client.get(account, headers=neighbor).json()["items"] == []
    assert client.get(house, headers=neighbor).status_code == 404
    assert client.get(house, headers=staff).json()["items"][0]["id"] == key
    path = f"/v1/inquiries/{key}/reply"
    assert client.post(path, headers=author, json=body).status_code == 404
    assert client.post(path, headers=staff, json=body).status_code == 200
    assert client.post(path, headers=staff, json=body).status_code == 409
    assert client.get(account, headers=author).json()["items"][0]["reply"] == body["body"]
    feed = client.get("/v1/me/portal", headers=author).json()["events"]
    assert {e["kind"] for e in feed} == {"inquiry", "news", "bill", "attempt", "report"}
    keys = {"keys": ["inquiry:" + key]}
    assert client.post("/v1/me/seen", headers=neighbor, json=keys).status_code == 404
    assert client.post("/v1/me/seen", headers=author, json=keys).status_code == 200
    seen = client.get("/v1/me/portal", headers=author).json()["events"]
    assert [e["target"] for e in seen if e["seen"]] == [key]


def test_atomic_import(client: TestClient) -> None:
    rep = login(client, "representative")
    staff = login(client, "specialist")
    path = f"/v1/houses/{DEMO.house}/import"
    rows = [["0007", "007"]]

    def send(kind: str, content: list[list[str]], commit: bool = True) -> dict[str, object]:
        response = client.post(
            path,
            headers=rep if kind == "accounts" else staff,
            json=dict(kind=kind, rows=content, commit=commit),
        )
        assert response.status_code == 200, response.text
        return dict(response.json())

    assert send("accounts", rows, False)["count"] == 1
    assert send("accounts", rows + rows)["errors"]
    assert send("accounts", rows) == dict(count=1, errors=[])
    assert send("accounts", rows)["errors"]
    charges = [["0007", "2026-11", "Отопление", "120,01"]]
    assert (
        client.post(
            path, headers=rep, json=dict(kind="charges", rows=charges, commit=True)
        ).status_code
        == 404
    )
    assert send("charges", charges + charges)["errors"]
    assert send("charges", charges + [["0007", "2026-11", "Свет", "10"]]) == dict(
        count=1, errors=[]
    )
    assert send("charges", charges)["errors"]
    items = client.get(path.replace("/import", "/accounts"), headers=staff).json()["items"]
    account = next(a for a in items if a["number"] == "0007")
    charge = client.get("/v1/accounts/" + account["id"] + "/charges", headers=staff).json()[
        "items"
    ][0]
    assert charge["total_minor"] == 13001 and charge["status"] == "draft"


def test_platform_scope(client: TestClient) -> None:
    operator = login(client, "operator")
    rep = login(client, "representative")
    resident = login(client, "resident")
    assert client.get("/v1/platform", headers=rep).status_code == 404
    assert client.get(f"/v1/accounts/{DEMO.account}/payments", headers=operator).status_code == 404
    path = "/v1/platform/organizations"
    plan = dict(tariff=10, enabled=True)
    key = client.post(path, headers=operator, json=dict(name="Тест", **plan)).json()["id"]
    assert client.put(path + "/" + key, headers=operator, json=plan).status_code == 200
    h = client.post(
        path + "/" + key + "/houses", headers=operator, json=dict(address="Дом 2")
    ).json()["id"]
    url = f"/v1/houses/{h}/contact"
    assert client.get(url, headers=rep).status_code == 404
    grant = client.post(
        f"/v1/platform/houses/{h}/staff",
        headers=operator,
        json=dict(email="representative@hms.example", role="representative"),
    ).json()["id"]
    contact = client.get(url, headers=rep).json()
    assert contact.pop("name") == "Тест"
    assert client.put(url, headers=resident, json=contact).status_code == 404
    assert client.put(url, headers=rep, json=contact).status_code == 200
    assert client.get("/v1/platform", headers=operator).status_code == 200
    assert client.post(f"/v1/platform/staff/{grant}/revoke", headers=operator).status_code == 200
    assert client.get(url, headers=rep).status_code == 404
