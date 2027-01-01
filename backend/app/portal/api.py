"""The routes that the front end calls."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from pydantic import AfterValidator, BaseModel, Field

from app.engine.city import CityError
from app.portal import accounts, banks, cases, corrections, documents, money_map, network, notices, overview
from app.portal import admin as admin_metrics
from app.portal.access import COOKIE, ActiveOfficer, Database, SignedIn, admin
from app.portal.evidence import Evidence, EvidenceRoom, OnlyForTheHomeBank
from app.portal.floods import not_a_flood, refund_sign_in, reject_spray_probe, start_sign_in
from app.portal.privacy import Privacy


def _plain_email(email: str) -> str:
    return email.strip().lower()


Email = Annotated[
    str,
    Field(max_length=200, pattern=r"^\s*[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+\s*$"),
    AfterValidator(_plain_email),
]


class SignIn(BaseModel):
    email: Email
    password: str = Field(max_length=200)


class SignUp(BaseModel):
    email: Email
    password: str = Field(min_length=10, max_length=200)
    bank: str


Key = Annotated[int, Path(ge=1, le=2**63 - 1)]


def _plain_text(text: str) -> str:
    cleaned = text.replace("\x00", "").strip()
    if not cleaned:
        raise ValueError("must not be blank")
    return cleaned


class NoticeForm(BaseModel):
    title: Annotated[str, Field(max_length=200), AfterValidator(_plain_text)]
    body: Annotated[str, Field(max_length=4000), AfterValidator(_plain_text)]


class CorrectionForm(BaseModel):
    why: Annotated[str, Field(max_length=2000), AfterValidator(_plain_text)]
    should_be: corrections.ShouldBe | None = None


router = APIRouter(prefix="/api")
admin_router = APIRouter(prefix="/admin", dependencies=[Depends(admin)])


@router.get("/banks")
async def list_bank_names(db: Database, response: Response) -> dict[str, str]:
    """For the sign-up form, so it needs no sign-in."""
    response.headers["Cache-Control"] = f"public, max-age={int(banks.BANK_NAMES_TTL)}"
    return await banks.bank_names(db)


@router.post("/sign-up", status_code=201, dependencies=[Depends(not_a_flood)])
async def sign_up(form: SignUp, db: Database) -> None:
    if form.bank not in await banks.bank_names(db):
        raise HTTPException(422, "There is no such bank.")
    if not await accounts.add_officer(db, form.email, form.password, form.bank):
        raise HTTPException(409, "This email already has an account.")


@router.post("/sign-in", status_code=204)
async def sign_in(form: SignIn, db: Database, request: Request, response: Response) -> None:
    under_spray = start_sign_in(request, form.email)
    token = await accounts.open_session(db, form.email, form.password, allow_unknown=not under_spray)
    if token is accounts.UNKNOWN_USER:
        reject_spray_probe(form.email)
    if not isinstance(token, str):
        raise HTTPException(401, "The email or password is wrong.")
    refund_sign_in(request, form.email, under_spray=under_spray)
    response.set_cookie(
        COOKIE,
        token,
        max_age=int(accounts.SESSION_LENGTH.total_seconds()),
        httponly=True,
        samesite="strict",
        # Online, a proxy handles https and tells us so in this header.
        secure=request.headers.get("x-forwarded-proto", request.url.scheme) == "https",
    )


@router.post("/sign-out", status_code=204)
async def sign_out(db: Database, request: Request, response: Response) -> None:
    if token := request.cookies.get(COOKIE):
        await accounts.close_session(db, token)
    response.delete_cookie(COOKIE)


@router.get("/me")
async def who_am_i(user: SignedIn) -> accounts.User:
    """Works before approval too, so the page can say what the officer is waiting for."""
    return user


@router.get("/notices")
async def list_notices(officer: ActiveOfficer, db: Database) -> list[notices.Notice]:
    return await notices.current_notices(db, officer.bank)


@router.post("/notices", status_code=201)
async def add_notice(form: NoticeForm, officer: ActiveOfficer, db: Database) -> notices.Notice:
    return await notices.add_notice(db, officer.bank, officer.user_key, form.title, form.body)


@router.put("/notices/{notice_key}")
async def replace_notice(notice_key: Key, form: NoticeForm, officer: ActiveOfficer, db: Database) -> notices.Notice:
    updated = await notices.replace_notice(db, officer.bank, officer.user_key, notice_key, form.title, form.body)
    if updated is None:
        raise HTTPException(404, "There is no such notice.")
    return updated


@router.delete("/notices/{notice_key}", status_code=204)
async def remove_notice(notice_key: Key, officer: ActiveOfficer, db: Database) -> None:
    if not await notices.remove_notice(db, officer.bank, notice_key):
        raise HTTPException(404, "There is no such notice.")


@router.get("/documents")
async def list_documents(officer: ActiveOfficer, db: Database) -> list[documents.BankDocument]:
    return await documents.list_documents(db, officer.bank)


@router.get("/cases")
async def list_cases(officer: ActiveOfficer, db: Database) -> list[cases.CaseSummary]:
    return await cases.list_cases(db, officer.bank)


@router.get("/cases/{case_key}")
async def get_case(case_key: Key, officer: ActiveOfficer, db: Database) -> cases.CaseDetail:
    detail = await cases.get_case(db, officer.bank, case_key)
    if detail is None:
        raise HTTPException(404, "There is no such case.")
    return detail


EvidenceId = Annotated[str, Path(pattern=r"^[A-Z]{1,3}-[0-9]{1,12}$")]


def evidence_room(request: Request) -> EvidenceRoom:
    return request.app.state.evidence


Room = Annotated[EvidenceRoom, Depends(evidence_room)]


@router.get("/cases/{case_key}/evidence/{evidence_id}")
async def open_evidence(case_key: Key, evidence_id: EvidenceId, officer: ActiveOfficer, room: Room) -> Evidence:
    return await _open_evidence(room, case_key, evidence_id, officer.bank)


@router.get("/cases/{case_key}/files/{file_id}")
async def open_file(case_key: Key, file_id: EvidenceId, officer: ActiveOfficer, room: Room) -> Response:
    return await _open_file(room, case_key, file_id, officer.bank)


@admin_router.get("/cases/{case_key}/evidence/{evidence_id}")
async def open_evidence_as_admin(case_key: Key, evidence_id: EvidenceId, room: Room) -> Evidence:
    return await _open_evidence(room, case_key, evidence_id, None)


@admin_router.get("/cases/{case_key}/files/{file_id}")
async def open_file_as_admin(case_key: Key, file_id: EvidenceId, room: Room) -> Response:
    return await _open_file(room, case_key, file_id, None)


async def _open_evidence(room: EvidenceRoom, case_key: int, evidence_id: str, bank: str | None) -> Evidence:
    with _evidence_problems():
        found = await room.open(case_key, evidence_id, bank)
    if found is None:
        raise HTTPException(404, "We have no copy of this evidence.")
    return found


async def _open_file(room: EvidenceRoom, case_key: int, file_id: str, bank: str | None) -> Response:
    with _evidence_problems():
        body = await room.file(case_key, file_id, bank)
    if body is None or not body.startswith(b"%PDF"):  # Never show anything else that a caller sent
        raise HTTPException(404, "We have no copy of this file.")
    headers = {"Content-Disposition": f'inline; filename="{file_id}.pdf"', "Cache-Control": "private, no-store"}
    return Response(body, media_type="application/pdf", headers=headers)


@contextmanager
def _evidence_problems() -> Iterator[None]:
    try:
        yield
    except OnlyForTheHomeBank as error:
        raise HTTPException(403, "Only the customer's own bank can see what they wrote or sent.") from error
    except (CityError, httpx.HTTPError) as error:
        raise HTTPException(503, "The bank's records can't be reached right now. Try again in a moment.") from error


@router.get("/freezes")
async def list_freezes(officer: ActiveOfficer, db: Database) -> list[cases.Freeze]:
    return await cases.list_freezes(db, officer.bank)


@router.get("/network")
async def get_bank_network(officer: ActiveOfficer, db: Database) -> list[network.RunNetwork]:
    return await network.network_by_run(db, only_bank=officer.bank)


@router.get("/linked-cases")
async def list_linked_cases(officer: ActiveOfficer, db: Database) -> list[money_map.LinkedCluster]:
    clusters = await money_map.list_linked_clusters(db, officer.bank)
    privacy = await Privacy.of(db, officer.bank)
    return [privacy.cluster(cluster) for cluster in clusters]


@router.get("/corrections")
async def list_corrections(officer: ActiveOfficer, db: Database) -> list[corrections.CorrectionSummary]:
    written = await corrections.list_corrections(db, officer.bank)
    privacy = await Privacy.of(db, officer.bank)
    return [replace(item, step_summary=privacy.hide_accounts(item.step_summary)) for item in written]


@router.post("/cases/{case_key}/steps/{step_key}/corrections", status_code=201)
async def add_correction(
    case_key: Key, step_key: Key, form: CorrectionForm, officer: ActiveOfficer, db: Database
) -> corrections.StepCorrection:
    try:
        saved = await corrections.add_correction(
            db,
            bank=officer.bank,
            user_key=officer.user_key,
            case_key=case_key,
            step_key=step_key,
            why=form.why,
            should_be=form.should_be,
        )
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    if saved is None:
        raise HTTPException(404, "There is no such step.")
    return saved


@admin_router.get("/officers")
async def list_officers(db: Database) -> list[accounts.Officer]:
    return await accounts.list_officers(db)


@admin_router.post("/officers/{user_key}/approve", status_code=204)
async def approve_officer(user_key: Key, db: Database) -> None:
    if not await accounts.approve_officer(db, user_key):
        raise HTTPException(404, "There is no such officer.")


@admin_router.post("/officers/{user_key}/decline", status_code=204)
async def decline_officer(user_key: Key, db: Database) -> None:
    if not await accounts.decline_officer(db, user_key):
        raise HTTPException(404, "Nobody with this sign-up is waiting for approval.")


@admin_router.get("/banks")
async def list_banks(db: Database) -> list[banks.Bank]:
    return await banks.list_banks(db)


@admin_router.post("/banks/{bank}/suspend", status_code=204)
async def suspend_bank(bank: str, db: Database) -> None:
    if not await banks.set_suspended(db, bank, True):
        raise HTTPException(404, "There is no such bank.")


@admin_router.post("/banks/{bank}/restore", status_code=204)
async def restore_bank(bank: str, db: Database) -> None:
    if not await banks.set_suspended(db, bank, False):
        raise HTTPException(404, "There is no such bank.")


@admin_router.get("/activity")
async def get_activity(
    db: Database,
    run_key: Annotated[int | None, Query(ge=1, le=2**63 - 1)] = None,
) -> admin_metrics.AdminActivity:
    return await admin_metrics.get_activity(db, run_key=run_key)


@admin_router.get("/failures")
async def get_failures(db: Database) -> admin_metrics.AdminFailures:
    return await admin_metrics.get_failures(db)


@admin_router.get("/costs")
async def get_costs(db: Database) -> admin_metrics.AdminCosts:
    return await admin_metrics.get_costs(db)


@admin_router.get("/money")
async def list_money(db: Database) -> list[overview.BankMoney]:
    return await overview.money_by_bank(db)


@admin_router.get("/refusals")
async def list_refusals(db: Database) -> list[overview.Refusal]:
    return await overview.refusals(db)


@admin_router.get("/documents")
async def list_admin_documents(db: Database) -> list[documents.BankDocument]:
    return await documents.list_all_documents(db)


@admin_router.get("/network")
async def get_admin_network(db: Database) -> list[network.RunNetwork]:
    return await network.network_by_run(db)


router.include_router(admin_router)  # Last, because it copies the routes that exist by now
