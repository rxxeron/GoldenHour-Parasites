"""The team's page is private, tells the truth about rates, and survives what strangers send."""

import base64
import gzip
import json
import secrets

import pytest
from fastapi.testclient import TestClient

import main
from requests_log import CITY, HEALTH, PORTAL, SIGN_IN, SUSPICIOUS, RequestLog, what_they_did
from runs import checks, whose_city

PASSWORD = secrets.token_urlsafe()
ALL = [CITY, HEALTH, PORTAL, SIGN_IN, SUSPICIOUS]


def line(path: str = "/events", status: int = 200, seconds: float = 0.1, second: int = 0, address="8.8.8.8") -> bytes:
    request = {"remote_ip": address, "method": "POST", "uri": path, "headers": {}}
    at = f"2031-01-01T00:{second // 60:02}:{second % 60:02}Z"
    return json.dumps({"ts": at, "status": status, "duration": seconds, "request": request}).encode()


@pytest.fixture
def log(tmp_path) -> RequestLog:
    return RequestLog(tmp_path / "requests.log", tmp_path / "team.db")


def key(password: str) -> dict[str, str]:
    return {"Authorization": "Basic " + base64.b64encode(f"team:{password}".encode()).decode()}


@pytest.mark.parametrize("path", ["/", "/page.js", "/data", "/log", "/cases/1", "/runs/1/snapshot"])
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


def test_the_name_to_sign_in_with_can_be_changed(monkeypatch):
    monkeypatch.setenv("TEAM_PASSWORD", PASSWORD)
    monkeypatch.setenv("TEAM_USER", "us@team.test")
    right = {"Authorization": "Basic " + base64.b64encode(f"us@team.test:{PASSWORD}".encode()).decode()}
    assert TestClient(main.app).get("/", headers=right).status_code == 200
    assert TestClient(main.app).get("/", headers=key(PASSWORD)).status_code == 401


def test_rates_count_slow_answers_and_ignore_wrong_keys(log):
    counts = dict.fromkeys(
        ("events", "events_handled", "freezes_asked", "freezes_accepted", "cases", "cases_closed"), 0
    )
    stranger = line(status=422, address="9.9.9.9")
    log.add([line(), line(seconds=6), line(status=502), line(status=401), stranger])
    rates = {rate["name"]: (rate["good"], rate["total"]) for rate in main.success_rates(log.summary(0), counts, [])}
    assert rates["City events answered in 5 seconds"] == (1, 3)
    assert rates["Requests without a server error"] == (4, 5)
    assert rates["AI calls answered"] == (0, 0)


def test_phone_numbers_are_hidden_everywhere():
    assert main.hide_phones({"a": ["call 01712-345678", "+8801812345678"], "b": 1}) == {
        "a": ["call [phone hidden]", "[phone hidden]"],
        "b": 1,
    }


def test_the_log_skips_broken_lines(log):
    never = json.dumps({**json.loads(line()), "ts": "never"}).encode()
    log.add([b"", b"{", b"[]", b'{"request": 5}', never, line(status=401)])
    (only,) = log.page(0, 1e12, ALL, "", False, 10)
    assert (only["action"], only["category"]) == ("Tried to send an event with a wrong key", SUSPICIOUS)
    assert only["place"] == "United States"


def test_every_request_is_kept_once(tmp_path):
    """More than the 20,000 that the page used to remember, and the same after a restart."""
    many = [line("/", second=n % 3600, seconds=n / 1e6) for n in range(25_000)]
    for _ in range(2):
        log = RequestLog(tmp_path / "requests.log", tmp_path / "team.db")
        log.add(many)
        assert log.summary(0)["total"] == 25_000


def test_old_packed_logs_are_read_too(log, tmp_path):
    with gzip.open(tmp_path / "requests-2031-01-01T00-00-00.000-size.log.gz", "wb") as old:
        old.write(line("/health") + b"\n" + line("/api/sign-in", 401) + b"\n")
    log._read_old_files()
    log._read_old_files()
    assert log.summary(0)["categories"] == {HEALTH: 1, SIGN_IN: 1}


def test_the_log_can_be_searched_and_narrowed(log):
    log.add([line(second=1), line(status=422, second=2), line("/api/me", 403, second=3), line("/.env", 404, second=4)])
    paths = lambda *choice: [one["path"] for one in log.page(0, 1e12, *choice, 10)]  # noqa: E731
    assert paths(ALL, "", False) == ["/.env", "/api/me", "/events", "/events"]
    assert paths([CITY], "", False) == ["/events", "/events"]
    assert paths(ALL, "API/me", False) == ["/api/me"]
    assert paths(ALL, "", True) == ["/events"]  # Only the event that we refused is our problem


def test_pages_of_the_log_lose_nothing():
    lines = [{"at": at} for at in (1, 2, 3, 3, 4)]
    first, older = main.newest(lines, 2)
    assert ([one["at"] for one in first], older) == ([4], 3)
    rest, end = main.newest([one for one in lines if one["at"] <= older], 4)
    assert ([one["at"] for one in rest], end) == ([3, 3, 2, 1], None)


def test_requests_get_a_category():
    assert what_they_did("GET", "/.env?x=1", 200) == (SUSPICIOUS, "Scanned for a weak spot")
    assert what_they_did("GET", "/", 200) == (PORTAL, "Opened the portal")
    assert what_they_did("POST", "/events", 422) == (CITY, "Sent an event that we didn't accept")


def test_a_run_passes_only_what_it_did_completely():
    names = ("events", "messages", "cases", "decisions", "freezes")
    run = dict.fromkeys(names, 3) | {
        "events_handled": 3, "messages_answered": 2, "cases_closed": 3, "cases_explained": 3, "cases_ended": 3,
        "decisions_explained": 3, "freezes_asked": 0, "freezes_accepted": 0, "freezes_settled": 3,
    }  # fmt: skip
    found = checks(run, {"good": 3, "total": 3})
    assert [one["expected"] for one in found if one["good"] < one["total"]] == [
        "Every customer message gets a case or a reply"
    ]


@pytest.mark.parametrize(
    ("url", "whose"),
    [
        ("http://172.18.0.1:12028", "Our test city"),
        ("http://localhost:12027", "Our test city"),
        ("https://city.example.com", "Evaluator"),
        ("http://8.8.8.8", "Evaluator"),
    ],
)
def test_the_judges_runs_are_named(url, whose):
    assert whose_city(url) == whose
