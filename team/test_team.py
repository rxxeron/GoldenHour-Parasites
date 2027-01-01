"""The team's page is private, tells the truth about rates, and survives what strangers send."""

import base64
import json
import secrets

import pytest
from fastapi.testclient import TestClient

import main
from requests_log import RequestLog, Visit, what_they_did

PASSWORD = secrets.token_urlsafe()


def visit(path: str = "/events", status: int = 200, seconds: float = 0.1) -> Visit:
    return Visit(1, 0, status, "203.0.113.7", "Unknown", "", "POST", path, seconds, "")


def key(password: str) -> dict[str, str]:
    return {"Authorization": "Basic " + base64.b64encode(f"team:{password}".encode()).decode()}


@pytest.mark.parametrize("path", ["/", "/page.js", "/data", "/cases/1"])
@pytest.mark.parametrize("headers", [{}, key("wrong"), {"Authorization": "Basic %%%"}])
def test_nothing_opens_without_the_password(monkeypatch, path, headers):
    monkeypatch.setenv("TEAM_PASSWORD", PASSWORD)
    assert TestClient(main.app).get(path, headers=headers).status_code == 401


@pytest.mark.parametrize("password", ["", "short"])
def test_it_stays_closed_without_a_good_password(monkeypatch, password):
    monkeypatch.setenv("TEAM_PASSWORD", password)
    assert TestClient(main.app).get("/", headers=key(password)).status_code == 503


def test_the_page_opens_with_the_password(monkeypatch):
    monkeypatch.setenv("TEAM_PASSWORD", PASSWORD)
    answer = TestClient(main.app).get("/", headers=key(PASSWORD))
    assert answer.status_code == 200
    assert "default-src 'none'" in answer.headers["Content-Security-Policy"]


def test_rates_count_slow_answers_and_ignore_wrong_keys():
    counts = dict.fromkeys(
        ("events", "events_handled", "freezes_asked", "freezes_accepted", "cases", "cases_closed"), 0
    )
    visits = [visit(), visit(seconds=6), visit(status=502), visit(status=401)]
    rates = {rate["name"]: (rate["good"], rate["total"]) for rate in main.success_rates(visits, counts, [])}
    assert rates["City events answered in 5 seconds"] == (1, 3)
    assert rates["Requests without a server error"] == (3, 4)
    assert rates["AI calls answered"] == (0, 0)


def test_phone_numbers_are_hidden_everywhere():
    assert main.hide_phones({"a": ["call 01712-345678", "+8801812345678"], "b": 1}) == {
        "a": ["call [phone hidden]", "[phone hidden]"],
        "b": 1,
    }


def test_the_log_skips_broken_lines(tmp_path):
    log = RequestLog(tmp_path / "requests.log")
    good = {
        "ts": "2031-01-01T00:00:00Z",
        "status": 401,
        "duration": 0.01,
        "request": {"remote_ip": "8.8.8.8", "method": "POST", "uri": "/events", "headers": {}},
    }
    for line in ("", "{", "[]", '{"request": 5}', json.dumps({**good, "ts": "never"}), json.dumps(good)):
        log.add(line)
    (only,) = log.since(0)
    assert (only.number, only.action) == (1, "Tried to send an event with a wrong key")
    assert only.place == "United States"


def test_scanners_are_named():
    assert what_they_did("GET", "/.env?x=1", 200) == "Scanned for a weak spot"
    assert what_they_did("GET", "/", 200) == "Opened the portal"
