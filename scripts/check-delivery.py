"""Destructive fault checks for a fresh, disposable CI Compose project only."""

import json
import os
import subprocess
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import NAMESPACE_URL, uuid5

if os.getenv("HMS_DISPOSABLE_COMPOSE") != "1":
    raise SystemExit("A disposable Compose project is required")


def compose(*args):
    return subprocess.check_output(["docker", "compose", *args], text=True).strip()


def sql(query):
    return compose("exec", "-T", "database", "psql", "-U", "hms", "-Atc", query)


def get(path, data=None, **headers):
    url = "http://127.0.0.1:" + path
    req = Request(
        url,
        None if data is None else json.dumps(data).encode(),
        {"Content-Type": "application/json", **headers},
    )
    with urlopen(req, timeout=8) as response:
        return json.load(response)


def wait(condition):
    end = time.monotonic() + 75
    while time.monotonic() < end:
        try:
            if condition():
                return
        except (URLError, OSError):
            pass
        time.sleep(0.5)
    raise RuntimeError(
        f"Delivery condition timed out at line {condition.__code__.co_firstlineno}"
    )


def demo(key):
    return str(uuid5(NAMESPACE_URL, "hms-demo:" + key))


def login(label):
    token = get(
        "8000/v1/auth/token",
        {"email": label + "@hms.example", "password": "hms-demo-local-only"},
    )
    return {"Authorization": "Bearer " + token["access_token"]}


resident = login("resident")
representative = login("representative")
reports = "8000/v1/houses/" + demo("house-1") + "/reports"
cache_key = "hms:summary:v1:" + demo("house-1") + ":2026-11:" + demo("report")
assert get(reports, **resident)["items"][0]["total_minor"] == 18500000
assert compose("exec", "-T", "valkey", "valkey-cli", "get", cache_key) == "18500000"
compose("stop", "worker", "broker", "valkey")
assert get(reports, **resident)["items"][0]["total_minor"] == 18500000
charge = "8000/v1/charges/" + demo("charge-current")
attempt = get(charge + "/payments", {}, **resident, **{"Idempotency-Key": "delivery"})
get(
    "8000/v1/payments/" + attempt["id"] + "/simulate",
    {"outcome": "succeeded"},
    **resident,
)
assert get(charge, **resident)["balance_minor"] == 0
assert sql("SELECT count(*) FROM outbox WHERE delivered_at IS NULL") == "1"
compose("start", "broker", "valkey")
wait(lambda: sql("SELECT count(*) FROM outbox WHERE delivered_at IS NULL") == "0")
assert sql("SELECT count(*) FROM inbox") == "0"
# Wait for the worker to route a failed SMTP attempt before restoring Mailpit.
compose("stop", "mailpit")
compose("start", "worker")
wait(lambda: "notify.retry.5" in compose("logs", "--no-color", "worker"))
assert sql("SELECT count(*) FROM inbox") == "0"
compose("start", "mailpit")
wait(lambda: get("8025/api/v1/messages")["total"] == 1)
assert get(reports, **resident)["items"][0]["total_minor"] == 18500000
revision = get(
    "8000/v1/reports/" + demo("report") + "/revisions",
    {"reason": "Уточнение"},
    **representative,
)
get(
    "8000/v1/reports/" + revision["id"] + "/publish",
    {},
    **representative,
    **{"If-Match": '"' + str(revision["version"]) + '"', "Idempotency-Key": "publish"},
)
assert get(reports, **resident)["items"][0]["id"] == revision["id"]
wait(lambda: sql("SELECT count(*) FROM inbox WHERE consumer='invalidate'") == "1")
assert compose("exec", "-T", "valkey", "valkey-cli", "exists", cache_key) == "0"
wait(lambda: get("8025/api/v1/messages")["total"] == 3)
# A warm cache must not bypass a revoked house membership.
sql(
    "UPDATE membership SET revoked_at=now() WHERE user_id='" + demo("co-resident") + "'"
)
for label in ("co-resident", "outsider"):
    try:
        get(reports, **login(label))
    except HTTPError as exc:
        assert exc.code == 404
    else:
        raise AssertionError("Unexpected report access")
compose("stop", "database")
assert get("8000/health")["status"] == "ok"
for path in ("8000/ready", reports):
    try:
        get(path, **resident)
    except HTTPError as exc:
        assert exc.code == 503
    else:
        raise AssertionError("Expected 503")
compose("start", "database")
wait(lambda: get("8000/ready"))
assert get(charge, **resident)["balance_minor"] == 0
