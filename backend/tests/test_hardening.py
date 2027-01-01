"""Security hardening checks for validation errors and sign-in throttling."""

from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI, HTTPException, Request

from app.main import app
from app.portal import floods


async def test_validation_errors_never_echo_passwords_or_event_inputs(monkeypatch):
    monkeypatch.setattr(app.state, "settings", SimpleNamespace(city_key="test-city-key"), raising=False)
    monkeypatch.setattr(app.state, "db", None, raising=False)
    secret_password = "super-secret-password-" + "x" * 220

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://backend.test") as client:
        for path, body in (
            ("/api/sign-in", {"email": "officer@bcb.test", "password": secret_password}),
            ("/api/sign-up", {"email": "officer@bcb.test", "password": secret_password, "bank": "BCB"}),
        ):
            response = await client.post(path, json=body)
            assert response.status_code == 422
            assert secret_password not in response.text
            for item in response.json()["detail"]:
                assert "input" not in item
                assert "ctx" not in item

        bad_event = await client.post(
            "/events",
            headers={"Authorization": "Bearer test-city-key"},
            json={"run_id": "R-1", "n": "not-a-number", "kind": "MESSAGE", "at": "2027-01-01T00:00:00Z"},
        )
        assert bad_event.status_code == 422
        assert "not-a-number" not in bad_event.text
        for item in bad_event.json()["detail"]:
            assert "input" not in item
            assert "ctx" not in item


def test_email_flood_stops_repeated_guesses_even_across_ips(monkeypatch):
    monkeypatch.setattr(floods, "_email_limit", floods.TryLimit(most=3, window=60))
    for _ in range(3):
        floods.not_an_email_flood("Victim@BCB.test ")
    with pytest.raises(HTTPException) as refused:
        floods.not_an_email_flood("victim@bcb.test")
    assert refused.value.status_code == 429
    assert refused.value.headers["Retry-After"] == "60"
    floods.not_an_email_flood("other@bcb.test")
    floods.clear_email_flood("victim@bcb.test")
    floods.not_an_email_flood("victim@bcb.test")


def test_client_address_uses_rightmost_forwarded_hop_or_peer_host():
    forwarded = Request(
        {"type": "http", "headers": [(b"x-forwarded-for", b"1.2.3.4, 198.51.100.9")], "app": FastAPI()}
    )
    assert floods._client_address(forwarded) == "198.51.100.9"
    direct = Request({"type": "http", "headers": [], "client": ("192.0.2.10", 54321), "app": FastAPI()})
    assert floods._client_address(direct) == "192.0.2.10"
    loopback = Request({"type": "http", "headers": [], "client": ("127.0.0.1", 54321), "app": FastAPI()})
    assert floods._client_address(loopback) is None
