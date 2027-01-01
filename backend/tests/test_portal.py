"""Who can get into the portal, and what closes it again."""

import re
import secrets
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from app.portal.api import router
from app.portal.setup import prepare_portal
from app.rules.documents import SCHEMA as DOCUMENTS_SCHEMA

LLM_SCHEMA = (Path(__file__).parents[1] / "app/llm/schema.sql").read_text(encoding="utf-8")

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


async def theft_across_three_banks(db) -> int:
    """85,000 Tk left Byte City Bank: 50,000 went on to Neon, and 35,000 to Doel, where 10,000 became cash."""
    await db.execute(LLM_SCHEMA)
    run_key = await db.fetchval("insert into runs (city_url, run_id) values ('http://city', 'R-9') returning run_key")
    case_key = await db.fetchval(
        """insert into cases (run_key, case_id, bank, customer_id, kind, unsure, stolen_amount, report_to_bank,
                              opened_at)
           values ($1, 'K-1', 'BCB', 'C-1', 'THEFT', 'Who owns NB-4471', 85000, 'Frozen in NB-4471', now())
           returning case_key""",
        run_key,
    )
    await db.execute(
        """insert into messages (run_key, message_id, case_key, at, bank, customer_id, customer_name, accounts, body)
           values ($1, 'MSG-1', $2, now(), 'BCB', 'C-1', 'Test Victim', '{BC-1029}', 'My money is gone')""",
        run_key,
        case_key,
    )
    await db.execute(
        """insert into steps (run_key, case_key, at, kind, summary, result, reason, documents, evidence) values
           ($1, $2, now(), 'ANSWER', 'Asked for HOW_IT_HAPPENED', 'A man called me', null, '{}', '{ST-4}'),
           ($1, $2, now(), 'DECISION', 'Asked NEON to freeze 50,000 Tk in NB-4471', null,
            'the money came straight on from BC-2207', '{NB-C14}', '{TX-1,NB-4471}'),
           ($1, $2, now(), 'FREEZE', 'Answer', 'REJECTED: EVIDENCE_MISSING', null, '{}', '{}'),
           ($1, $2, now(), 'FREEZE', 'Answer after asking again', 'ACCEPTED', null, '{}', '{}')""",
        run_key,
        case_key,
    )
    await db.execute(
        """insert into movements (case_key, ref, at, amount, from_account, to_account, to_bank) values
           ($1, 'TX-0', '2027-01-01T17:01Z', 85000, 'BC-1029', 'BC-2207', 'BCB'),
           ($1, 'TX-1', '2027-01-01T17:04Z', 50000, 'BC-2207', 'NB-4471', 'NEON'),
           ($1, 'TX-2', '2027-01-01T17:05Z', 35000, 'BC-2207', 'DW-0090', 'DOEL'),
           ($1, 'TX-3', '2027-01-01T17:09Z', 10000, 'DW-0090', 'CASH', 'CASH')""",
        case_key,
    )
    await db.execute(
        """insert into freezes (run_key, freeze_id, case_key, bank, account_id, amount, kind, status, basis, since,
                                renewed_at) values
           ($1, 'F-1', $2, 'NEON', 'NB-4471', 50000, 'TEMPORARY', 'ACTIVE', 'NB-C14', now(), now()),
           ($1, 'F-2', $2, 'DOEL', 'DW-0090', 20000, 'PERMANENT', 'ACTIVE', 'DW-C11', now(), now())""",
        run_key,
        case_key,
    )
    return case_key


async def test_no_bank_sees_another_banks_accounts_or_the_victims_words(app, db):
    case_key = await theft_across_three_banks(db)
    bcb = await approved_officer(app, bank="BCB", email="officer@bcb.test")
    neon = await approved_officer(app, bank="NEON", email="officer@neon.test")

    for path in ("/api/cases", f"/api/cases/{case_key}"):
        home, freezing = (await bcb.get(path)).text, (await neon.get(path)).text
        assert "Test Victim" in home and "Test Victim" not in freezing
        assert "NB-4471" not in home and "DW-0090" not in home
        assert not re.search(r"(BC|DW)-\d{4}", freezing)

    home, freezing = (await bcb.get(f"/api/cases/{case_key}")).text, (await neon.get(f"/api/cases/{case_key}")).text
    assert "A man called me" in home and "My money is gone" in home and "BC-2207" in home
    assert "A man called me" not in freezing and "My money is gone" not in freezing and "NB-4471" in freezing
    assert "NB-C14" in home  # A document id looks like an account id, but isn't one


async def test_the_money_map_shows_every_stop_and_what_was_frozen(app, db):
    case_key = await theft_across_three_banks(db)
    officer = await approved_officer(app)
    case = (await officer.get(f"/api/cases/{case_key}")).json()
    assert case["money"] == {"stolen": 85000, "frozen": 20000, "for_now": 50000, "cash": 10000, "loose": 5000}
    assert [(s["bank"], s["account_id"], s["received"], s["frozen"], s["for_now"]) for s in case["trail"]["stops"]] == [
        ("BCB", "BC-1029", 0, 0, 0),
        ("BCB", "BC-2207", 85000, 0, 0),
        ("NEON", None, 50000, 0, 50000),
        ("DOEL", None, 35000, 20000, 0),
        ("CASH", None, 10000, 0, 0),
    ]
    assert [(f["source"], f["target"]) for f in case["trail"]["flows"]] == [(0, 1), (1, 2), (1, 3), (3, 4)]


async def test_cases_are_linked_by_a_criminal_account_but_not_by_cash_or_an_honest_one(app, db):
    case_key = await theft_across_three_banks(db)
    officer = await approved_officer(app)
    run_key = await db.fetchval("select run_key from cases where case_key = $1", case_key)
    for case_id, bank, account in (
        ("K-2", "BCB", "DW-0090"),
        ("K-3", "SKY", "DW-0090"),
        ("K-4", "BCB", "CASH"),
        ("K-5", "BCB", "NB-4471"),
    ):
        other = await db.fetchval(
            """insert into cases (run_key, case_id, bank, customer_id, kind, opened_at)
               values ($1, $2, $3, 'C-2', 'THEFT', now()) returning case_key""",
            run_key,
            case_id,
            bank,
        )
        await db.execute(
            """insert into movements (case_key, ref, at, amount, from_account, to_account, to_bank)
               values ($1, 'TX-9', now(), 100, 'BC-1', $2, 'X')""",
            other,
            account,
        )
    await db.execute(
        """insert into steps (run_key, case_key, at, kind, summary, result, evidence)
           values ($1, $2, now(), 'ASSESS', 'Checked', 'HONEST (score -2)', '{NB-4471}')""",
        run_key,
        case_key,
    )
    case = (await officer.get(f"/api/cases/{case_key}")).json()
    assert [linked["case_id"] for linked in case["linked"]] == ["K-2"]
    assert case["linked_elsewhere"] == 1


async def test_only_a_bank_in_the_case_can_correct_a_step(app, db):
    case_key = await theft_across_three_banks(db)
    step_key = await db.fetchval("select step_key from steps where case_key = $1 and kind = 'DECISION'", case_key)
    bcb = await approved_officer(app, bank="BCB", email="officer@bcb.test")
    sky = await approved_officer(app, bank="SKY", email="officer@sky.test")
    path = f"/api/steps/{step_key}/corrections"
    assert (await sky.post(path, json={"why": "No"})).status_code == 404
    assert (await bcb.post(path, json={"why": "  "})).status_code == 422
    assert (await bcb.post(path, json={"why": "This is a shop"})).status_code == 201
    steps = (await bcb.get(f"/api/cases/{case_key}")).json()["steps"]
    assert [c["why"] for step in steps for c in step["corrections"]] == ["This is a shop"]


async def test_the_admin_sees_activity_failures_and_costs(app, db):
    case_key = await theft_across_three_banks(db)
    await db.execute(
        """insert into llm_calls (run_key, case_key, task, model, input_tokens, cached_tokens, output_tokens, cost_usd,
                                  took_ms)
           select run_key, case_key, 'READ_MESSAGE', 'm', 1, 0, 1, 0.002, 5 from cases where case_key = $1""",
        case_key,
    )
    admin = await sign_in(app, ADMIN)
    activity = {row["bank"]: row for row in (await admin.get("/api/admin/activity")).json()}
    assert len(activity) == 5
    assert (activity["BCB"]["stolen"], activity["BCB"]["frozen"], activity["BCB"]["open_cases"]) == (85000, 20000, 1)
    [failure] = (await admin.get("/api/admin/failures")).json()
    assert (failure["kind"], failure["detail"], failure["solved"]) == ("REFUSED", "REJECTED: EVIDENCE_MISSING", True)
    costs = (await admin.get("/api/admin/costs")).json()
    assert costs["total_usd"] == costs["cases"][0]["usd"] == 0.002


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
