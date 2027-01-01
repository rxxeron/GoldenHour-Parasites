"""Who can get into the portal, and what closes it again."""

import re
import secrets

import httpx
import pytest
from fastapi import FastAPI

from app.portal.api import router
from app.portal.setup import prepare_portal
from app.rules.documents import SCHEMA as DOCUMENTS_SCHEMA

ADMIN = {"email": "admin@goldenhour.test", "password": secrets.token_urlsafe()}
OFFICER = {"email": "officer@bcb.test", "password": secrets.token_urlsafe()}
OPEN_TO_ALL = {"/api/banks", "/api/sign-up", "/api/sign-in", "/api/sign-out"}


@pytest.fixture
async def app(db, monkeypatch) -> FastAPI:
    monkeypatch.setenv("ADMIN_EMAIL", ADMIN["email"])
    monkeypatch.setenv("ADMIN_PASSWORD", ADMIN["password"])
    await db.execute(DOCUMENTS_SCHEMA)
    await prepare_portal(db)
    await db.execute("truncate portal_users, documents restart identity cascade")
    await db.execute("update portal_banks set suspended_at = null")
    await prepare_portal(db)  # Every start runs this again, so it must be safe to repeat
    app = FastAPI()
    app.include_router(router)
    app.state.db = db
    return app


def browser(app: FastAPI, cookies: dict[str, str] | None = None) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://portal.test", cookies=cookies)


async def sign_up(app: FastAPI, **changes) -> httpx.Response:
    return await browser(app).post("/api/sign-up", json={**OFFICER, "bank": "BCB", **changes})


async def sign_in(app: FastAPI, who: dict[str, str]) -> httpx.AsyncClient:
    client = browser(app)
    assert (await client.post("/api/sign-in", json=who)).status_code == 204
    return client


async def approved_officer(app: FastAPI, bank: str = "BCB", email: str | None = None) -> httpx.AsyncClient:
    who = {**OFFICER, "email": email or OFFICER["email"]}
    assert (await sign_up(app, **who, bank=bank)).status_code == 201
    await app.state.db.execute("update portal_users set approved_at = now() where email = $1", who["email"].lower())
    return await sign_in(app, who)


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
    admin = await sign_in(app, ADMIN)
    for path in ("/api/notices", "/api/documents", "/api/cases", "/api/freezes"):
        assert (await admin.get(path)).status_code == 403, path


async def test_officers_can_add_replace_and_remove_only_their_own_notices(app, db):
    bcb = await approved_officer(app, bank="BCB", email="officer@bcb.test")
    neon = await approved_officer(app, bank="NEON", email="officer@neon.test")

    # Blank title or body is refused.
    assert (await bcb.post("/api/notices", json={"title": "   ", "body": "Hours"})).status_code == 422

    # Add a notice for BCB.
    created = await bcb.post("/api/notices", json={"title": "Branch hours", "body": "Open 9 to 5"})
    assert created.status_code == 201
    first = created.json()
    assert first["title"] == "Branch hours"

    # NEON can't replace or remove BCB's notice.
    assert (
        await neon.put(f"/api/notices/{first['notice_key']}", json={"title": "Hijack", "body": "No"})
    ).status_code == 404
    assert (await neon.delete(f"/api/notices/{first['notice_key']}")).status_code == 404

    # Replacing keeps the old row with removed_at set and returns a new row.
    replaced = await bcb.put(f"/api/notices/{first['notice_key']}", json={"title": "Branch hours", "body": "Open 10-4"})
    assert replaced.status_code == 200
    second = replaced.json()
    assert second["notice_key"] != first["notice_key"]
    assert [n["body"] for n in (await bcb.get("/api/notices")).json()] == ["Open 10-4"]

    # Can't replace an already-replaced notice.
    assert (
        await bcb.put(f"/api/notices/{first['notice_key']}", json={"title": "Again", "body": "No"})
    ).status_code == 404

    # Remove marks the current notice removed without deleting history.
    assert (await bcb.delete(f"/api/notices/{second['notice_key']}")).status_code == 204
    assert (await bcb.get("/api/notices")).json() == []
    assert await db.fetchval("select count(*) from notices where bank = 'BCB' and removed_at is not null") == 2


async def test_bank_documents_are_read_only_and_exclude_other_banks(app, db):
    bcb = await approved_officer(app, bank="BCB", email="officer@bcb.test")
    await db.execute(
        """insert into documents (run_key, document_id, issuer, title, issued, effective, replaces, body)
           values
               (null, 'BC-M04', 'BCB',  'BCB Freeze Manual', '2026-02-01', '2026-03-01', 'BC-M03', 'BCB rules'),
               (null, 'CN-01',  'CITY', 'City Authority',    '2026-01-01', '2026-01-01', null,     'City rules'),
               (null, 'NB-M03', 'NEON', 'Neon Manual',       '2026-01-15', '2026-02-01', null,     'Neon rules')"""
    )
    docs = (await bcb.get("/api/documents")).json()
    assert [doc["document_id"] for doc in docs] == ["BC-M04", "CN-01"]
    assert (await bcb.post("/api/documents", json={"title": "Fake"})).status_code == 405


async def test_cases_are_ordered_with_open_urgent_and_unsure_first(app, db):
    officer = await approved_officer(app)
    run_key = await db.fetchval("insert into runs (city_url, run_id) values ('http://city', 'R-1') returning run_key")
    await db.execute(
        """insert into cases (run_key, case_id, bank, customer_id, kind, urgent, unsure, opened_at, closed_at)
           values
               ($1, 'C-CLOSED', 'BCB', 'U1', 'THEFT', true, 'old doubt',
                '2027-01-01T10:00:00Z', '2027-01-01T10:30:00Z'),
               ($1, 'C-NORMAL', 'BCB', 'U2', 'THEFT', false, null, '2027-01-01T10:05:00Z', null),
               ($1, 'C-UNSURE', 'BCB', 'U3', 'THEFT', false, 'need FIR', '2027-01-01T10:02:00Z', null),
               ($1, 'C-URGENT', 'BCB', 'U4', 'THEFT', true, null, '2027-01-01T10:01:00Z', null)""",
        run_key,
    )
    ids = [case["case_id"] for case in (await officer.get("/api/cases")).json()]
    assert ids == ["C-URGENT", "C-UNSURE", "C-NORMAL", "C-CLOSED"]


async def test_cross_bank_case_hides_home_customer_details_and_blocks_unrelated_banks(app, db):
    bcb = await approved_officer(app, bank="BCB", email="officer@bcb.test")
    neon = await approved_officer(app, bank="NEON", email="officer@neon.test")
    sky = await approved_officer(app, bank="SKY", email="officer@sky.test")

    run_key = await db.fetchval("insert into runs (city_url, run_id) values ('http://city', 'R-2') returning run_key")
    case_key = await db.fetchval(
        """insert into cases (run_key, case_id, bank, customer_id, kind, urgent, unsure, stolen_amount,
                              message_to_caller, report_to_bank, opened_at)
           values ($1, 'C-CROSS', 'BCB', 'CUST-1', 'THEFT', true, 'Waiting on FIR', 35000,
                   'Private reply', 'Home bank report', '2027-01-01T10:10:00Z')
           returning case_key""",
        run_key,
    )
    await db.execute(
        """insert into steps (run_key, case_key, at, kind, summary, result, reason, documents, evidence, unsure)
           values ($1, $2, '2027-01-01T10:11:00Z', 'FREEZE', 'Froze stolen funds', 'ACCEPTED', 'Mule signs',
                   array['NEON-CIR-1'], array['New SIM'], 'Waiting on FIR')""",
        run_key,
        case_key,
    )
    await db.execute(
        """insert into freezes (run_key, freeze_id, case_key, bank, account_id, amount, kind, status, basis,
                                since, renewed_at)
           values
               ($1, 'F-BCB',  $2, 'BCB',  'BCB-1',  10000, 'PERMANENT', 'ACTIVE', 'BCB-DOC-1',
                '2027-01-01T10:11:00Z', '2027-01-01T10:11:00Z'),
               ($1, 'F-NEON', $2, 'NEON', 'NEON-9', 25000, 'TEMPORARY', 'ACTIVE', 'NEON-CIR-1',
                '2027-01-01T10:12:00Z', '2027-01-01T10:12:00Z')""",
        run_key,
        case_key,
    )

    # Home bank sees customer details, steps, and only its own freeze.
    bcb_detail = (await bcb.get(f"/api/cases/{case_key}")).json()
    assert bcb_detail["role"] == "HOME"
    assert bcb_detail["customer_id"] == "CUST-1"
    assert bcb_detail["message_to_caller"] == "Private reply"
    assert bcb_detail["report_to_bank"] == "Home bank report"
    assert [f["freeze_id"] for f in bcb_detail["freezes"]] == ["F-BCB"]
    assert len(bcb_detail["steps"]) == 1
    assert [f["freeze_id"] for f in (await bcb.get("/api/freezes")).json()] == ["F-BCB"]

    # Freeze bank sees the case, its own freeze, and the steps, but no home-bank customer fields.
    neon_list = (await neon.get("/api/cases")).json()
    assert [(c["case_id"], c["role"]) for c in neon_list] == [("C-CROSS", "FREEZE_BANK")]
    neon_detail = (await neon.get(f"/api/cases/{case_key}")).json()
    assert neon_detail["role"] == "FREEZE_BANK"
    assert neon_detail["customer_id"] is None
    assert neon_detail["message_to_caller"] is None
    assert neon_detail["report_to_bank"] is None
    assert [f["freeze_id"] for f in neon_detail["freezes"]] == ["F-NEON"]
    assert neon_detail["steps"][0]["documents"] == ["NEON-CIR-1"]
    assert [f["freeze_id"] for f in (await neon.get("/api/freezes")).json()] == ["F-NEON"]

    # Unrelated bank sees nothing and gets 404.
    assert (await sky.get("/api/cases")).json() == []
    assert (await sky.get("/api/freezes")).json() == []
    assert (await sky.get(f"/api/cases/{case_key}")).status_code == 404


async def test_nobody_can_sign_up_as_an_admin_or_as_approved(app, db):
    assert (await sign_up(app, role="ADMIN", approved_at="2027-01-01")).status_code == 201
    officer = await db.fetchrow("select role, approved_at from portal_users where email = $1", OFFICER["email"])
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
