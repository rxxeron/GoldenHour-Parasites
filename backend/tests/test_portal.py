"""Who can get into the portal, and what closes it again."""

import re
import secrets

import httpx
import pytest
from fastapi import FastAPI

from app.portal.api import router
from app.portal.setup import prepare_portal

ADMIN = {"email": "admin@goldenhour.test", "password": secrets.token_urlsafe()}
OFFICER = {"email": "officer@bcb.test", "password": secrets.token_urlsafe()}
OPEN_TO_ALL = {"/api/banks", "/api/sign-up", "/api/sign-in", "/api/sign-out"}


@pytest.fixture
async def app(db, monkeypatch) -> FastAPI:
    monkeypatch.setenv("ADMIN_EMAIL", ADMIN["email"])
    monkeypatch.setenv("ADMIN_PASSWORD", ADMIN["password"])
    await prepare_portal(db)
    await db.execute("truncate portal_users restart identity cascade")
    await db.execute("update portal_banks set suspended_at = null")
    await prepare_portal(db)  # Every start runs this again, so it must be safe to repeat
    app = FastAPI()
    app.include_router(router)
    app.state.db = db
    return app


def browser(app: FastAPI, cookies: dict[str, str] | None = None) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://portal.test", cookies=cookies
    )


async def sign_up(app: FastAPI, **changes) -> httpx.Response:
    return await browser(app).post("/api/sign-up", json={**OFFICER, "bank": "BCB", **changes})


async def sign_in(app: FastAPI, who: dict[str, str]) -> httpx.AsyncClient:
    client = browser(app)
    assert (await client.post("/api/sign-in", json=who)).status_code == 204
    return client


async def approved_officer(app: FastAPI) -> httpx.AsyncClient:
    assert (await sign_up(app)).status_code == 201
    await app.state.db.execute("update portal_users set approved_at = now()")
    return await sign_in(app, OFFICER)


def routes(app: FastAPI, prefix: str) -> list[tuple[str, str]]:
    """Every route there is now, so nobody has to remember to add a new one here."""
    return [
        (method.upper(), re.sub(r"{\w+}", "1", path))
        for path, methods in app.openapi()["paths"].items()
        if path.startswith(prefix)
        for method in methods
    ]


async def bank_status(admin: httpx.AsyncClient) -> str:
    return {bank["bank"]: bank["status"] for bank in (await admin.get("/api/admin/banks")).json()}["BCB"]


async def test_an_officer_sees_nothing_until_approved_or_while_suspended(app):
    admin = await sign_in(app, ADMIN)
    assert await bank_status(admin) == "NO_OFFICER"

    assert (await sign_up(app)).status_code == 201
    officer = await sign_in(app, OFFICER)
    assert (await officer.get("/api/me")).json()["approved"] is False
    assert (await officer.get("/api/notices")).status_code == 403
    assert await bank_status(admin) == "WAITING"

    [waiting] = (await admin.get("/api/admin/officers")).json()
    assert (await admin.post(f"/api/admin/officers/{waiting['user_key']}/approve")).status_code == 204
    assert (await officer.get("/api/notices")).status_code == 200
    assert await bank_status(admin) == "APPROVED"

    assert (await admin.post("/api/admin/banks/BCB/suspend")).status_code == 204
    assert (await officer.get("/api/notices")).status_code == 403
    assert await bank_status(admin) == "SUSPENDED"

    assert (await admin.post("/api/admin/banks/BCB/restore")).status_code == 204
    assert (await officer.get("/api/notices")).status_code == 200


async def test_a_second_officer_of_an_approved_bank_still_needs_approval(app):
    await approved_officer(app)
    second = {**OFFICER, "email": "second@bcb.test"}
    assert (await sign_up(app, **second)).status_code == 201
    assert (await (await sign_in(app, second)).get("/api/notices")).status_code == 403


async def test_an_officer_gets_only_the_current_notices_of_their_own_bank(app, db):
    officer = await approved_officer(app)
    await db.execute(
        """insert into notices (bank, title, body, written_by, removed_at)
           select bank, title, '', user_key, removed_at from portal_users,
                  (values ('Ours', null), ('Old', now())) as ours (title, removed_at) where bank = 'BCB'
           union all
           select 'NEON', 'Theirs', '', user_key, null from portal_users where bank = 'BCB'"""
    )
    assert [notice["title"] for notice in (await officer.get("/api/notices")).json()] == ["Ours"]


async def test_every_route_but_the_open_ones_needs_a_sign_in(app):
    closed = [(method, path) for method, path in routes(app, "/api") if path not in OPEN_TO_ALL]
    assert closed
    for method, path in closed:
        assert (await browser(app).request(method, path)).status_code == 401, path


async def test_an_officer_reaches_no_admin_route(app):
    officer = await approved_officer(app)
    admin_routes = routes(app, "/api/admin")
    assert admin_routes
    for method, path in admin_routes:
        assert (await officer.request(method, path)).status_code == 403, path


async def test_an_admin_is_not_an_officer(app):
    assert (await (await sign_in(app, ADMIN)).get("/api/notices")).status_code == 403


async def test_nobody_can_sign_up_as_an_admin_or_as_approved(app, db):
    assert (await sign_up(app, role="ADMIN", approved_at="2027-01-01")).status_code == 201
    officer = await db.fetchrow(
        "select role, approved_at from portal_users where email = $1", OFFICER["email"]
    )
    assert dict(officer) == {"role": "OFFICER", "approved_at": None}


async def test_bad_sign_ups_are_refused(app):
    assert (await sign_up(app, bank="NOBANK")).status_code == 422
    assert (await sign_up(app, email="not an email")).status_code == 422
    assert (await sign_up(app, password="short")).status_code == 422
    assert (await sign_up(app)).status_code == 201
    assert (await sign_up(app, email=" Officer@BCB.test ")).status_code == 409


async def test_a_wrong_password_and_an_unknown_email_get_the_same_answer(app):
    wrong = await browser(app).post("/api/sign-in", json={**ADMIN, "password": secrets.token_urlsafe()})
    unknown = await browser(app).post("/api/sign-in", json={**ADMIN, "email": "nobody@goldenhour.test"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


async def test_a_session_ends_on_the_server_too(app, db):
    admin = await sign_in(app, ADMIN)
    copied = browser(app, cookies=dict(admin.cookies))
    assert (await copied.get("/api/me")).status_code == 200
    await admin.post("/api/sign-out")
    assert (await copied.get("/api/me")).status_code == 401

    expired = await sign_in(app, ADMIN)
    await db.execute("update portal_sessions set expires_at = now()")
    assert (await expired.get("/api/me")).status_code == 401


async def test_the_cookie_is_hidden_from_scripts_and_https_only_online(app):
    local = await browser(app).post("/api/sign-in", json=ADMIN)
    online = await browser(app).post("/api/sign-in", json=ADMIN, headers={"X-Forwarded-Proto": "https"})
    assert "HttpOnly" in local.headers["set-cookie"] and "Secure" not in local.headers["set-cookie"]
    assert "HttpOnly" in online.headers["set-cookie"] and "Secure" in online.headers["set-cookie"]
