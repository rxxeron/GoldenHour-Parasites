"""A bank changed a rule during the run: the freezes made under the old one must be confirmed again."""

from app.cases.casefile import CaseFile, Tools
from app.engine.store import RunningRun
from app.rules.model import Evidence


async def confirm_again(tools: Tools, run: RunningRun, freeze_id: str, document: str) -> None:
    row = await tools.db.fetchrow(
        """select f.*, c.case_id from freezes f join cases c using (case_key)
           where f.run_key = $1 and f.freeze_id = $2""",
        run.run_key,
        freeze_id,
    )
    if row is None:
        return  # Not one of ours
    case = CaseFile(tools, run, row["case_key"], row["case_id"])
    await case.note("RULE_CHANGE", f"{document} put {freeze_id} under review", documents=[document])
    rules = await tools.rules.freeze_rules(run.run_key, row["bank"], case.now)
    rule = next(rule for rule in rules if rule.document == document)
    refs = await tools.db.fetch(
        "select ref from movements where case_key = $1 and to_account = $2 order by at", case.key, row["account_id"]
    )
    evidence = [*(ref["ref"] for ref in refs), row["account_id"]]
    if Evidence.STATEMENT in rule.evidence_for(row["amount"]):
        message_id = (await case.callers())[0].message_id
        for info in ("HOW_IT_HAPPENED", "AMOUNT_AND_TIME"):
            if answer := await case.ask(info, message_id):
                evidence.append(answer.evidence_id)
                break
    request = {"type": "CONFIRM_FREEZE", "freeze_id": freeze_id, "basis": document, "evidence": evidence}
    result = await case.act(f"confirm {freeze_id} under {document}", request)
    accepted = result["status"] == "ACCEPTED"
    await case.note(
        "CONFIRM",
        f"Confirmed {freeze_id} under the new rule",
        result="ACCEPTED" if accepted else f"REJECTED: {result['reason']}",
        documents=[document],
        evidence=evidence,
    )
    await tools.db.execute(
        "update freezes set status = $3, basis = $4 where run_key = $1 and freeze_id = $2",
        run.run_key,
        freeze_id,
        "ACTIVE" if accepted else "UNDER_REVIEW",
        document,
    )
    tools.signals.fire(run.run_key)  # A case may be waiting for this before it closes
