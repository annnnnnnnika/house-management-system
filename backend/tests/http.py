from secrets import token_urlsafe

from fastapi.testclient import TestClient

SECRET = token_urlsafe(32)
PASSWORD = "disposable-api-test"
ORIGIN = {"Origin": "http://localhost:8000"}


def login(client: TestClient, label: str) -> dict[str, str]:
    response = client.post(
        "/v1/auth/token", json={"email": f"{label}@hms.example", "password": PASSWORD}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}
