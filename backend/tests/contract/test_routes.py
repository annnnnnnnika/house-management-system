from fastapi import FastAPI

from hms.api.app import create_app
from hms.api.contract import load_contract
from hms.config import Settings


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
    assert len(expected) == 48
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
