"""An answer may come only from what this bank says today. Otherwise we say that we can't answer."""

from datetime import date, datetime
from types import SimpleNamespace

import pytest

from app.cases import desk as desk_module
from app.cases import replies
from app.cases.desk import Desk
from app.llm.client import LLMError
from app.llm.costs import CaseRef
from app.portal.setup import prepare_portal
from app.rules import documents
from app.rules.questions import answer_question

NOW = datetime.fromisoformat("2027-01-01T23:10:00+06:00")


class FakeLlm:
    """Chooses the given documents, or every one it is shown, and then gives the answer."""

    def __init__(self, answer: str | None, sources: list[str], choose: list[str] | None = None, down: bool = False):
        self._draft = {"answer": answer, "sources": sources}
        self._choose = choose
        self._down = down
        self.seen: dict[str, str] = {}

    async def ask(self, task, case, shape, instructions, content, **options):
        if self._down:
            raise LLMError("No model is there")
        self.seen[task] = content
        if task == "CHOOSE_DOCUMENTS":
            shown = [line.split(":")[0] for line in content.partition("The documents:\n")[2].splitlines()]
            return shape(document_ids=shown if self._choose is None else self._choose)
        return shape(**self._draft)


@pytest.fixture
async def bank_says(db, monkeypatch):
    """Saves documents and notices. Everything is from BCB and in force unless a test says otherwise."""
    await prepare_portal(db)
    await db.execute(documents.SCHEMA)
    await db.execute("truncate notices, portal_users restart identity cascade")
    officer = await db.fetchval(
        """insert into portal_users (email, password_hash, role, bank) values ('o@bcb.test', 'x', 'OFFICER', 'BCB')
           returning user_key"""
    )

    class Bank:
        async def document(self, id, body, *, issuer="BCB", effective="2026-06-01", replaces=None, run_key=None):
            await db.execute(
                "insert into documents values ($1, $2, $3, $2, $4, $4, $5, $6)",
                run_key,
                id,
                issuer,
                date.fromisoformat(effective),
                replaces,
                body,
            )

        async def notice(self, body, *, bank="BCB") -> int:
            return await db.fetchval(
                "insert into notices (bank, title, body, written_by) values ($1, 'Hours', $2, $3) returning notice_key",
                bank,
                body,
                officer,
            )

    return Bank()


@pytest.fixture
async def run_key(db) -> int:
    return await db.fetchval(
        """insert into runs (city_url, run_id, status, ends_at, seconds_per_minute)
           values ('city', 'R-1', 'RUNNING', now(), 9) returning run_key"""
    )


@pytest.fixture
def ask(db, run_key):
    async def ask(llm: FakeLlm, bank: str = "BCB"):
        question = "What does a new card cost?"
        return await answer_question(db, llm, bank, question, language="ENGLISH", now=NOW, case=CaseRef(run_key))

    return ask


async def test_the_answer_names_its_sources(ask, bank_says):
    await bank_says.document("BC-M13", "A new card costs 1,250 Tk.")
    await bank_says.document("BC-M10", "How to complain.")
    answer = await ask(FakeLlm("It costs 1,250 Tk.", ["BC-M13"]))
    assert (answer.text, answer.sources) == ("It costs 1,250 Tk.", ["BC-M13"])


async def test_only_documents_that_count_today_are_shown(ask, db, run_key, bank_says):
    await bank_says.document("BC-M13", "Now", replaces="BC-M02")
    await bank_says.document("BC-M02", "Replaced")
    await bank_says.document("BC-N30", "Later", effective="2027-01-10")
    await bank_says.document("NB-M12", "Another bank", issuer="NEON")
    await bank_says.document("FC-02", "Not a bank", issuer="Byte City Fraud Control Council")
    await bank_says.document("BC-M04", "The fraud desk's manual")
    await bank_says.document("CN-05", "The city", issuer="CITY")
    await bank_says.document("BC-M08", "Withdrawn tonight")
    await bank_says.document("BC-M18", "New tonight", run_key=run_key)
    await bank_says.document("BC-M05", "The fraud desk's new manual", run_key=run_key)
    await db.execute(
        """insert into rule_changes values ($1, 'BC-M08', 'BC-M18', 'BCB', '[]'),
                                           ($1, 'BC-M04', 'BC-M05', 'BCB', '[]')""",
        run_key,
    )
    llm = FakeLlm(None, [])
    await ask(llm)
    shown = llm.seen["CHOOSE_DOCUMENTS"].partition("The documents:\n")[2].splitlines()
    assert [line.split(":")[0] for line in shown] == ["BC-M13", "BC-M18", "CN-05"]


async def test_a_document_from_another_run_is_not_shown(ask, db, bank_says):
    other = await db.fetchval("insert into runs (city_url, run_id) values ('city', 'R-2') returning run_key")
    await bank_says.document("BC-M18", "New in the other run", run_key=other)
    assert await ask(FakeLlm("Yes", ["BC-M18"])) is None


async def test_notices_are_read_fresh_for_every_answer(ask, db, bank_says):
    key = await bank_says.notice("Cards are free this week.")
    await bank_says.notice("Doel only", bank="DOEL")
    llm = FakeLlm("They are free this week.", [f"notice {key}"])
    assert (await ask(llm)).sources == [f"notice {key}"]
    assert "Doel only" not in llm.seen["ANSWER_QUESTION"]
    await db.execute("update notices set removed_at = now() where notice_key = $1", key)
    assert await ask(llm) is None


@pytest.mark.parametrize(
    ("text", "sources", "is_sent"),
    [
        ("It costs 1,250 Tk.", ["BC-M13"], True),
        ("এর দাম ১,২৫০ টাকা।", ["BC-M13"], True),
        ("It costs 1250 Tk.", ["BC-M13"], True),
        ("It costs 1,500 Tk.", ["BC-M13"], False),
        ("এর দাম ১,৫০০ টাকা।", ["BC-M13"], False),
        ("It costs 1,250 Tk.", [], False),
        ("It costs 1,250 Tk.", ["BC-M99"], False),
        (None, ["BC-M13"], False),
    ],
)
async def test_an_answer_without_support_is_not_sent(ask, bank_says, text, sources, is_sent):
    await bank_says.document("BC-M13", "A new card costs 1,250 Tk.")
    assert bool(await ask(FakeLlm(text, sources))) is is_sent


async def test_a_made_up_document_is_ignored(ask, bank_says):
    await bank_says.document("BC-M13", "A new card costs 1,250 Tk.")
    llm = FakeLlm("It costs 1,250 Tk.", ["BC-M13"], choose=["BC-M77", "BC-M13", "BC-M13"])
    assert await ask(llm)
    assert llm.seen["ANSWER_QUESTION"].count("<text ") == 1


async def test_without_a_model_there_is_no_answer(ask, bank_says):
    await bank_says.document("BC-M13", "A new card costs 1,250 Tk.")
    assert await ask(FakeLlm("Yes", ["BC-M13"], down=True)) is None


@pytest.mark.parametrize("answer", ["Ekta notun card er dam 1,250 taka.", None])
async def test_the_caller_gets_the_answer_and_officers_see_its_source(db, run_key, bank_says, monkeypatch, answer):
    await bank_says.document("BC-M13", "A new card costs 1,250 Tk.")
    sent = []

    async def reply(run_id, message_id, text):
        sent.append(text)

    async def account(run_id, account_id):
        return {}

    async def understand(llm, message, frozen, case):
        return SimpleNamespace(
            wants="ASK_QUESTION", language="BANGLISH", question="What is the price?", model_dump=lambda mode: {}
        )

    monkeypatch.setattr(desk_module, "understand", understand)
    city = SimpleNamespace(reply=reply, account=account)
    clock = SimpleNamespace(now=lambda run_key: NOW, knows=lambda run_key: True)
    desk = Desk(SimpleNamespace(db=db, llm=FakeLlm(answer, ["BC-M13"]), city=city, clock=clock))
    message = {
        "id": "MSG-1",
        "at": NOW.isoformat(),
        "bank": "BCB",
        "customer": {"id": "C-1", "name": "Rahima", "accounts": []},
        "text": "card er dam koto?",
        "transfer_ref": None,
        "attachments": [],
    }
    await desk.on_message(SimpleNamespace(run_key=run_key, payload=message))
    assert sent == [answer or replies.CANT_ANSWER_YET["BANGLISH"]]
    step = await db.fetchrow("select result, documents from steps where message_id = 'MSG-1'")
    assert tuple(step) == (sent[0], ["BC-M13"] if answer else [])
