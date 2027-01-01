"""Who can get into the portal, and what closes it again."""

import re
import secrets

import httpx
import pytest
from fastapi import FastAPI

from app.llm.client import SCHEMA as LLM_SCHEMA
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
    await db.execute(LLM_SCHEMA)
    await prepare_portal(db)
    await db.execute("truncate portal_users, documents, llm_calls restart identity cascade")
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


async def test_an_admin_can_decline_a_sign_up_but_not_an_approved_officer(app):
    await sign_up(app)
    stranger = await sign_in(app, OFFICER)
    admin = await sign_in(app, ADMIN)
    (waiting,) = (await admin.get("/api/admin/officers")).json()
    decline = f"/api/admin/officers/{waiting['user_key']}/decline"
    assert (await stranger.post(decline)).status_code == 403
    assert (await admin.post(decline)).status_code == 204
    assert (await admin.get("/api/admin/officers")).json() == []
    assert (await stranger.get("/api/me")).status_code == 401
    assert (await admin.post(decline)).status_code == 404

    await approved_officer(app)  # The same address may sign up again
    (officer,) = (await admin.get("/api/admin/officers")).json()
    assert (await admin.post(f"/api/admin/officers/{officer['user_key']}/decline")).status_code == 404
    assert len((await admin.get("/api/admin/officers")).json()) == 1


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
    officer_paths = (
        "/api/notices",
        "/api/documents",
        "/api/cases",
        "/api/freezes",
        "/api/linked-cases",
        "/api/corrections",
    )
    for path in officer_paths:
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
           values
               ($1, $2, '2027-01-01T10:11:00Z', 'FREEZE', 'Froze stolen funds', 'ACCEPTED', 'Mule signs',
                array['NEON-CIR-1'], array['New SIM'], 'Waiting on FIR'),
               ($1, $2, '2027-01-01T10:20:00Z', 'CLOSE', 'Closed as RECOVERED', 'Private reply', 'Home bank report',
                '{}', '{}', null)""",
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
    assert len(bcb_detail["steps"]) == 2
    assert bcb_detail["steps"][1]["reason"] == "Home bank report"
    assert [f["freeze_id"] for f in (await bcb.get("/api/freezes")).json()] == ["F-BCB"]

    # Freeze bank sees the case, its own freeze, and the steps, but no home-bank customer fields or close report.
    neon_list = (await neon.get("/api/cases")).json()
    assert [(c["case_id"], c["role"]) for c in neon_list] == [("C-CROSS", "FREEZE_BANK")]
    neon_detail = (await neon.get(f"/api/cases/{case_key}")).json()
    assert neon_detail["role"] == "FREEZE_BANK"
    assert neon_detail["customer_id"] is None
    assert neon_detail["message_to_caller"] is None
    assert neon_detail["report_to_bank"] is None
    assert [f["freeze_id"] for f in neon_detail["freezes"]] == ["F-NEON"]
    assert neon_detail["steps"][0]["documents"] == ["NEON-CIR-1"]
    assert neon_detail["steps"][1]["result"] is None
    assert neon_detail["steps"][1]["reason"] is None
    assert [f["freeze_id"] for f in (await neon.get("/api/freezes")).json()] == ["F-NEON"]

    # Unrelated bank sees nothing and gets 404.
    assert (await sky.get("/api/cases")).json() == []
    assert (await sky.get("/api/freezes")).json() == []
    assert (await sky.get(f"/api/cases/{case_key}")).status_code == 404


async def test_linked_cases_connect_shared_criminal_accounts_but_never_cash_or_honest(app, db):
    bcb = await approved_officer(app, bank="BCB", email="officer@bcb.test")
    neon = await approved_officer(app, bank="NEON", email="officer@neon.test")
    sky = await approved_officer(app, bank="SKY", email="officer@sky.test")

    run1 = await db.fetchval("insert into runs (city_url, run_id) values ('http://city', 'R-1') returning run_key")
    run2 = await db.fetchval("insert into runs (city_url, run_id) values ('http://city', 'R-1') returning run_key")

    async def make_case(run_key: int, case_id: str, bank: str) -> int:
        return await db.fetchval(
            """insert into cases (run_key, case_id, bank, customer_id, kind, stolen_amount, opened_at)
               values ($1, $2, $3, 'U', 'THEFT', 20000, '2027-01-01T10:00:00Z') returning case_key""",
            run_key,
            case_id,
            bank,
        )

    c1 = await make_case(run1, "C-1", "BCB")
    c2 = await make_case(run1, "C-2", "BCB")
    c_honest = await make_case(run1, "C-HONEST", "BCB")
    c_cash = await make_case(run1, "C-CASH", "BCB")
    c_other_bank = await make_case(run1, "C-SKY", "SKY")
    c_other_run = await make_case(run2, "C-RUN2", "BCB")

    # C-1, C-2 and C-SKY all send money to criminal mule MULE-9 at NEON.
    # C-1 and C-HONEST share honest account SHOP-1 (must NOT link).
    # C-1 and C-CASH both end at CASH (must NOT link).
    # C-RUN2 uses MULE-9 in a different run (must NOT link).
    await db.execute(
        """insert into movements (case_key, ref, at, amount, from_account, to_account, to_bank)
           values
               ($1, 'T1', '2027-01-01T10:01:00Z', 20000, 'V-1',   'MULE-9', 'NEON'),
               ($1, 'T2', '2027-01-01T10:02:00Z', 5000,  'MULE-9','CASH',   'NEON'),
               ($1, 'T3', '2027-01-01T10:02:00Z', 2000,  'V-1',   'SHOP-1', 'BCB'),
               ($2, 'T4', '2027-01-01T10:03:00Z', 15000, 'V-2',   'MULE-9', 'NEON'),
               ($3, 'T5', '2027-01-01T10:04:00Z', 2000,  'V-3',   'SHOP-1', 'BCB'),
               ($4, 'T6', '2027-01-01T10:05:00Z', 10000, 'V-4',   'CASH',   'BCB'),
               ($5, 'T7', '2027-01-01T10:06:00Z', 18000, 'V-SKY', 'MULE-9', 'NEON'),
               ($6, 'T8', '2027-01-01T10:01:00Z', 20000, 'V-R2',  'MULE-9', 'NEON')""",
        c1,
        c2,
        c_honest,
        c_cash,
        c_other_bank,
        c_other_run,
    )
    await db.execute(
        """insert into steps (run_key, case_key, at, kind, summary, result, evidence)
           values
               ($1, $3, '2027-01-01T10:02:00Z', 'ASSESS', 'MULE-9', 'CRIMINAL (score 4)', array['T1', 'MULE-9']),
               ($1, $3, '2027-01-01T10:02:00Z', 'ASSESS', 'SHOP-1', 'HONEST (score -2)',  array['T3', 'SHOP-1']),
               ($1, $4, '2027-01-01T10:04:00Z', 'ASSESS', 'MULE-9', 'CRIMINAL (score 3)', array['T4', 'MULE-9']),
               ($1, $5, '2027-01-01T10:05:00Z', 'ASSESS', 'SHOP-1', 'HONEST (score -1)',  array['T5', 'SHOP-1']),
               ($1, $6, '2027-01-01T10:07:00Z', 'ASSESS', 'MULE-9', 'UNSURE (score 2)',   array['T7', 'MULE-9']),
               ($2, $7, '2027-01-01T10:02:00Z', 'ASSESS', 'MULE-9', 'CRIMINAL (score 4)', array['T8', 'MULE-9'])""",
        run1,
        run2,
        c1,
        c2,
        c_honest,
        c_other_bank,
        c_other_run,
    )
    # Add a freeze at NEON on C-1 so NEON can open C-1 and see its masked money map.
    await db.execute(
        """insert into freezes (run_key, freeze_id, case_key, bank, account_id, amount, kind, status, basis,
                                since, renewed_at)
           values ($1, 'F-MULE', $2, 'NEON', 'MULE-9', 15000, 'PERMANENT', 'ACTIVE', 'NB-M03',
                   '2027-01-01T10:03:00Z', '2027-01-01T10:03:00Z')""",
        run1,
        c1,
    )

    detail = (await bcb.get(f"/api/cases/{c1}")).json()
    # Full money map for home bank with verdicts attached.
    assert [(s["bank"], s["account_id"], s["verdict"]) for s in detail["trail"]["stops"]] == [
        ("BCB", "V-1", None),
        ("NEON", None, "CRIMINAL"),
        ("CASH", None, None),
        ("BCB", "SHOP-1", "HONEST"),
    ]
    # Linked cases: C-2 (openable) and C-SKY (not openable by BCB). Never C-HONEST, C-CASH, or C-RUN2.
    linked = {item["case_id"]: item for item in detail["linked_cases"]}
    assert set(linked) == {"C-2", "C-SKY"}
    assert linked["C-2"]["can_open"] is True
    assert linked["C-SKY"]["can_open"] is False
    assert linked["C-2"]["shared_accounts"] == ["MULE-9"]

    # Freeze bank NEON sees masked victim source on C-1's money map and only hops touching NEON.
    neon_detail = (await neon.get(f"/api/cases/{c1}")).json()
    assert [(s["bank"], s["account_id"]) for s in neon_detail["trail"]["stops"]] == [
        ("BCB", None),
        ("NEON", "MULE-9"),
        ("CASH", None),
    ]

    # Linked clusters endpoint returns the MULE-9 cluster for BCB, NEON, and SKY.
    clusters = (await bcb.get("/api/linked-cases")).json()
    assert len(clusters) == 1
    assert clusters[0]["account_id"] == "MULE-9"
    assert {c["case_id"] for c in clusters[0]["cases"]} == {"C-1", "C-2", "C-SKY"}
    # SKY cannot open BCB's cases even though it sees the cluster.
    sky_clusters = (await sky.get("/api/linked-cases")).json()
    assert {c["case_id"]: c["can_open"] for c in sky_clusters[0]["cases"]} == {
        "C-1": False,
        "C-2": False,
        "C-SKY": True,
    }


async def test_officer_corrections_are_scoped_by_bank_and_case_step(app, db):
    bcb = await approved_officer(app, bank="BCB", email="officer@bcb.test")
    neon = await approved_officer(app, bank="NEON", email="officer@neon.test")
    sky = await approved_officer(app, bank="SKY", email="officer@sky.test")

    run_key = await db.fetchval("insert into runs (city_url, run_id) values ('http://city', 'R-3') returning run_key")
    c1 = await db.fetchval(
        """insert into cases (run_key, case_id, bank, customer_id, kind, opened_at)
           values ($1, 'C-1', 'BCB', 'U1', 'THEFT', '2027-01-01T10:00:00Z') returning case_key""",
        run_key,
    )
    c2 = await db.fetchval(
        """insert into cases (run_key, case_id, bank, customer_id, kind, opened_at)
           values ($1, 'C-2', 'BCB', 'U2', 'THEFT', '2027-01-01T10:01:00Z') returning case_key""",
        run_key,
    )
    s1 = await db.fetchval(
        """insert into steps (run_key, case_key, at, kind, summary)
           values ($1, $2, '2027-01-01T10:01:00Z', 'ASSESS', 'Judged ACC-1 criminal') returning step_key""",
        run_key,
        c1,
    )
    await db.execute(
        """insert into freezes (run_key, freeze_id, case_key, bank, account_id, amount, kind, status, basis,
                                since, renewed_at)
           values ($1, 'F-1', $2, 'NEON', 'ACC-1', 10000, 'TEMPORARY', 'ACTIVE', 'NB-C14',
                   '2027-01-01T10:02:00Z', '2027-01-01T10:02:00Z')""",
        run_key,
        c1,
    )

    # Blank reason is refused; mismatched case/step or unrelated bank gets 404.
    assert (await bcb.post(f"/api/cases/{c1}/steps/{s1}/corrections", json={"why": "   "})).status_code == 422
    assert (await bcb.post(f"/api/cases/{c2}/steps/{s1}/corrections", json={"why": "Wrong case"})).status_code == 404
    assert (await sky.post(f"/api/cases/{c1}/steps/{s1}/corrections", json={"why": "Unrelated"})).status_code == 404

    # Both BCB (home) and NEON (freeze bank) can record corrections, but each sees only its own.
    r_bcb = await bcb.post(f"/api/cases/{c1}/steps/{s1}/corrections", json={"why": "Customer is a known merchant"})
    assert r_bcb.status_code == 201
    r_neon = await neon.post(f"/api/cases/{c1}/steps/{s1}/corrections", json={"why": "Branch verified owner"})
    assert r_neon.status_code == 201

    bcb_steps = (await bcb.get(f"/api/cases/{c1}")).json()["steps"]
    assert [c["why"] for c in bcb_steps[0]["corrections"]] == ["Customer is a known merchant"]
    assert [c["why"] for c in (await bcb.get("/api/corrections")).json()] == ["Customer is a known merchant"]

    neon_steps = (await neon.get(f"/api/cases/{c1}")).json()["steps"]
    assert [c["why"] for c in neon_steps[0]["corrections"]] == ["Branch verified owner"]
    assert [c["why"] for c in (await neon.get("/api/corrections")).json()] == ["Branch verified owner"]
    assert (await sky.get("/api/corrections")).json() == []


async def theft_across_three_banks(db) -> int:
    """85,000 Tk left Byte City Bank: 50,000 went on to Neon, and 35,000 to Doel, where 10,000 became cash."""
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


async def test_the_admin_sees_the_money_of_each_run_and_refused_requests(app, db):
    await theft_across_three_banks(db)
    admin = await sign_in(app, ADMIN)
    money = {row["bank"]: row for row in (await admin.get("/api/admin/money")).json()}
    assert len(money) == 5
    assert (money["BCB"]["stolen"], money["BCB"]["frozen"], money["BCB"]["open_cases"]) == (85000, 20000, 1)
    [refusal] = (await admin.get("/api/admin/refusals")).json()
    assert (refusal["result"], refusal["solved"]) == ("REJECTED: EVIDENCE_MISSING", True)


async def test_admin_sees_cross_bank_activity_failures_and_llm_costs(app, db):
    admin = await sign_in(app, ADMIN)
    run_key = await db.fetchval("insert into runs (city_url, run_id) values ('http://city', 'R-9') returning run_key")
    c_bcb = await db.fetchval(
        """insert into cases (run_key, case_id, bank, customer_id, kind, urgent, outcome, opened_at)
           values ($1, 'C-BCB', 'BCB', 'U1', 'THEFT', true, null, '2027-01-01T10:00:00Z') returning case_key""",
        run_key,
    )
    c_neon = await db.fetchval(
        """insert into cases (run_key, case_id, bank, customer_id, kind, outcome, opened_at, closed_at)
           values ($1, 'C-NEON', 'NEON', 'U2', 'THEFT', 'RECOVERED',
                   '2027-01-01T09:00:00Z', '2027-01-01T09:30:00Z') returning case_key""",
        run_key,
    )
    await db.execute(
        """insert into freezes (run_key, freeze_id, case_key, bank, account_id, amount, kind, status, basis,
                                since, renewed_at)
           values ($1, 'F-1', $2, 'NEON', 'ACC-9', 40000, 'PERMANENT', 'ACTIVE', 'NB-M03',
                   '2027-01-01T10:05:00Z', '2027-01-01T10:05:00Z')""",
        run_key,
        c_bcb,
    )
    await db.execute(
        """insert into steps (run_key, case_key, at, kind, summary, result)
           values ($1, $2, '2027-01-01T10:05:00Z', 'FREEZE', 'Froze 40,000 Tk', 'ACCEPTED')""",
        run_key,
        c_bcb,
    )
    await db.execute(
        """insert into events (run_key, n, kind, at, payload, attempts, error)
           values ($1, 7, 'MESSAGE', '2027-01-01T10:06:00Z', '{}'::jsonb, 2, 'Timeout calling city')""",
        run_key,
    )
    await db.execute(
        """insert into llm_calls (run_key, case_key, task, model, input_tokens, cached_tokens, output_tokens,
                                  cost_usd, took_ms, error)
           values
               ($1, $2,   'READ_MESSAGE', 'gemini-4-neon', 1000, 200, 300, 0.007500, 420, null),
               ($1, $2,   'DECISION',     'gemini-4-neon', 500,  0,   100, 0.003000, 250, 'TIMEOUT'),
               ($1, $3,   'READ_MESSAGE', 'gemini-helium', 800,  0,   200, 0.002700, 310, null),
               ($1, null, 'READ_PDF',     'gemini-helium', 400,  0,   100, 0.001350, 500, null)""",
        run_key,
        c_bcb,
        c_neon,
    )

    activity = (await admin.get("/api/admin/activity")).json()
    by_bank = {b["bank"]: b for b in activity["banks"]}
    assert by_bank["BCB"]["open_cases"] == 1
    assert by_bank["BCB"]["urgent_cases"] == 1
    assert by_bank["NEON"]["closed_cases"] == 1
    assert by_bank["NEON"]["active_freezes"] == 1
    assert by_bank["NEON"]["active_frozen_amount"] == 40000
    assert activity["recent_steps"][0]["summary"] == "Froze 40,000 Tk"

    failures = (await admin.get("/api/admin/failures")).json()
    assert len(failures["events"]) == 1
    assert failures["events"][0]["error"] == "Timeout calling city"
    assert len(failures["llm_errors"]) == 1
    assert failures["llm_errors"][0]["error"] == "TIMEOUT"

    costs = (await admin.get("/api/admin/costs")).json()
    assert costs["total_calls"] == 4
    assert costs["unassigned_calls"] == 1
    assert costs["total_cost_usd"] == pytest.approx(0.01455)
    assert costs["unassigned_cost_usd"] == pytest.approx(0.00135)
    assert [(c["case_id"], round(c["cost_usd"], 6)) for c in costs["by_case"]] == [
        ("C-BCB", 0.0105),
        ("C-NEON", 0.0027),
    ]
    assert [m["model"] for m in costs["by_model"]] == ["gemini-4-neon", "gemini-helium"]


async def test_a_bank_sees_where_its_own_correction_counted(app, db):
    case_key = await theft_across_three_banks(db)
    bcb = await approved_officer(app, bank="BCB", email="officer@bcb.test")
    neon = await approved_officer(app, bank="NEON", email="officer@neon.test")
    add = """insert into steps (run_key, case_key, at, kind, summary, pattern, correction_key)
             select run_key, case_key, now(), 'ASSESS', $2, '{TYPE_PERSONAL,NEW_PAYER}', $3 from cases
             where case_key = $1 returning step_key"""
    first = await db.fetchval(add, case_key, "First check", None)
    path = f"/api/cases/{case_key}/steps/{first}/corrections"
    assert (await bcb.post(path, json={"why": "A shop", "should_be": "MAYBE"})).status_code == 422
    saved = (await bcb.post(path, json={"why": "A shop", "should_be": "HONEST"})).json()
    assert saved["should_be"] == "HONEST"
    await db.fetchval(add, case_key, "Later check", saved["correction_key"])

    async def checks(officer) -> list[dict]:
        steps = (await officer.get(f"/api/cases/{case_key}")).json()["steps"]
        return [step for step in steps if step["kind"] == "ASSESS"]

    assert all(step["can_teach"] for step in await checks(bcb))
    assert [(step["learned_from"] or {}).get("why") for step in await checks(bcb)] == [None, "A shop"]
    assert [step["learned_from"] for step in await checks(neon)] == [None, None]
    [listed] = (await bcb.get("/api/corrections")).json()
    assert listed["used_in"] == [case_key]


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


async def test_network_shows_bank_connections_and_scopes_corridors_by_bank(app, db):
    admin = await sign_in(app, ADMIN)
    bcb = await approved_officer(app, bank="BCB", email="officer@bcb.test")
    sky = await approved_officer(app, bank="SKY", email="officer@sky.test")

    run_key = await db.fetchval(
        "insert into runs (city_url, run_id, status) values ('http://city', 'R-NET', 'RUNNING') returning run_key"
    )
    await db.execute(
        """insert into events (run_key, n, kind, at, payload, handled_at)
           values
               ($1, 1, 'BANK_JOINED', '2027-01-01T10:00:00Z', '{"bank": "BCB", "token": "t1"}', now()),
               ($1, 2, 'BANK_JOINED', '2027-01-01T10:00:00Z', '{"bank": "NEON", "token": "t2"}', now()),
               ($1, 3, 'BANK_JOINED', '2027-01-01T10:00:00Z', '{"bank": "DOEL", "token": "t3"}', null)""",
        run_key,
    )
    c1 = await db.fetchval(
        """insert into cases (run_key, case_id, bank, customer_id, kind, stolen_amount, opened_at)
           values ($1, 'K-1', 'BCB', 'U1', 'THEFT', 35000, '2027-01-01T10:01:00Z') returning case_key""",
        run_key,
    )
    c2 = await db.fetchval(
        """insert into cases (run_key, case_id, bank, customer_id, kind, stolen_amount, opened_at)
           values ($1, 'K-2', 'NEON', 'U2', 'THEFT', 20000, '2027-01-01T10:02:00Z') returning case_key""",
        run_key,
    )
    await db.execute(
        """insert into freezes (run_key, freeze_id, case_key, bank, account_id, amount, kind, status, basis,
                                since, renewed_at)
           values
               ($1, 'F-1', $2, 'NEON', 'NB-1', 35000, 'PERMANENT', 'ACTIVE', 'NB-M03',
                '2027-01-01T10:03:00Z', '2027-01-01T10:03:00Z'),
               ($1, 'F-2', $3, 'DOEL', 'DW-1', 20000, 'PERMANENT', 'ACTIVE', 'DW-C11',
                '2027-01-01T10:04:00Z', '2027-01-01T10:04:00Z')""",
        run_key,
        c1,
        c2,
    )

    [admin_run] = (await admin.get("/api/admin/network")).json()
    by_bank = {b["bank"]: b for b in admin_run["banks"]}
    assert by_bank["BCB"]["connected"] is True
    assert by_bank["NEON"]["connected"] is True
    assert by_bank["DOEL"]["connected"] is False and by_bank["DOEL"]["joining"] is True
    assert by_bank["SKY"]["connected"] is False and by_bank["SKY"]["joining"] is False
    assert {(link["from_bank"], link["to_bank"]) for link in admin_run["links"]} == {("BCB", "NEON"), ("NEON", "DOEL")}

    # BCB sees only the corridor involving BCB; SKY sees no corridors involving other banks.
    [bcb_run] = (await bcb.get("/api/network")).json()
    assert [(link["from_bank"], link["to_bank"], link["frozen_amount"]) for link in bcb_run["links"]] == [
        ("BCB", "NEON", 35000)
    ]
    [sky_run] = (await sky.get("/api/network")).json()
    assert sky_run["links"] == []


async def test_case_files_ai_calls_and_admin_documents(app, db):
    admin = await sign_in(app, ADMIN)
    bcb = await approved_officer(app, bank="BCB", email="officer@bcb.test")
    neon = await approved_officer(app, bank="NEON", email="officer@neon.test")

    await db.execute(
        """insert into documents (run_key, document_id, issuer, title, issued, effective, replaces, body)
           values
               (null, 'BC-M04', 'BCB', 'BCB Manual', '2026-02-01', '2026-03-01', null, 'BCB body'),
               (null, 'NB-M03', 'NEON', 'Neon Manual', '2026-02-01', '2026-03-01', null, 'Neon body')"""
    )
    assert {d["document_id"] for d in (await admin.get("/api/admin/documents")).json()} == {"BC-M04", "NB-M03"}

    run_key = await db.fetchval("insert into runs (city_url, run_id) values ('http://city', 'R-DOC') returning run_key")
    case_key = await db.fetchval(
        """insert into cases (run_key, case_id, bank, customer_id, kind, stolen_amount, opened_at)
           values ($1, 'K-9', 'BCB', 'U1', 'THEFT', 50000, '2027-01-01T10:00:00Z') returning case_key""",
        run_key,
    )
    await db.execute(
        """insert into messages (
               run_key, message_id, case_key, at, bank, customer_id, customer_name, accounts, body, files
           )
           values ($1, 'M-1', $2, '2027-01-01T10:00:00Z', 'BCB', 'U1', 'Rahima', array['BC-1'], 'Help',
                   '[{"id": "F-1", "name": "receipt.pdf", "content_type": "application/pdf"}]'::jsonb)""",
        run_key,
        case_key,
    )
    await db.execute(
        """insert into freezes (run_key, freeze_id, case_key, bank, account_id, amount, kind, status, basis,
                                since, renewed_at)
           values ($1, 'F-9', $2, 'NEON', 'NB-9', 50000, 'PERMANENT', 'ACTIVE', 'NB-M03',
                   '2027-01-01T10:02:00Z', '2027-01-01T10:02:00Z')""",
        run_key,
        case_key,
    )
    await db.execute(
        """insert into llm_calls (
               run_key, case_key, task, model, input_tokens, cached_tokens, output_tokens, cost_usd, took_ms
           )
           values ($1, $2, 'READ_MESSAGE', 'gemini-3.5-flash-lite', 100, 0, 50, 0.0005, 900)""",
        run_key,
        case_key,
    )

    bcb_detail = (await bcb.get(f"/api/cases/{case_key}")).json()
    assert [f["name"] for f in bcb_detail["files"]] == ["receipt.pdf"]
    assert [c["task"] for c in bcb_detail["ai_calls"]] == ["READ_MESSAGE"]

    # Freeze bank sees AI calls for auditability, but never the home customer's uploaded files.
    neon_detail = (await neon.get(f"/api/cases/{case_key}")).json()
    assert neon_detail["files"] == []
    assert [c["task"] for c in neon_detail["ai_calls"]] == ["READ_MESSAGE"]

    activity = (await admin.get("/api/admin/activity")).json()
    assert [c["task"] for c in activity["recent_ai_calls"]] == ["READ_MESSAGE"]
    assert [c["case_id"] for c in activity["recent_cases"]] == ["K-9"]
    assert [f["name"] for f in activity["recent_cases"][0]["files"]] == ["receipt.pdf"]

    # Repeated R-1 runs stay isolated when queried by run_key.
    old_r1 = await db.fetchval("insert into runs (city_url, run_id) values ('http://city', 'R-1') returning run_key")
    new_r1 = await db.fetchval("insert into runs (city_url, run_id) values ('http://city', 'R-1') returning run_key")
    await db.execute(
        """insert into steps (run_key, at, kind, summary)
           values ($1, '2027-01-01T10:00:00Z', 'REPLY', 'Old R-1 step'),
                  ($2, '2027-01-01T11:00:00Z', 'REPLY', 'New R-1 step')""",
        old_r1,
        new_r1,
    )
    scoped = (await admin.get(f"/api/admin/activity?run_key={new_r1}")).json()
    assert [s["summary"] for s in scoped["recent_steps"]] == ["New R-1 step"]
    assert scoped["recent_steps"][0]["run_key"] == new_r1
