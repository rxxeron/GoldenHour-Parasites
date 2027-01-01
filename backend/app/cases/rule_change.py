"""A bank changed a rule during the run: the freezes made under the old one must be confirmed again."""

from app.cases.casefile import CaseFile, Tools
from app.cases.proof import Proof
from app.cases.search import saved_theft
from app.engine.store import RunningRun
from app.rules.model import Evidence, FreezeRule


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
    rule = next((rule for rule in rules if document in rule.sources), None)
    if rule is None:
        doubt = f"{document} names no way to freeze money, so {freeze_id} can't be confirmed"
        await case.note("CONFIRM", f"Could not confirm {freeze_id}", documents=[document], unsure=doubt)
        await tools.db.execute(
            "update freezes set status = 'REVIEW_REJECTED' where run_key = $1 and freeze_id = $2",
            run.run_key,
            freeze_id,
        )
        tools.signals.fire(run.run_key)
        return
    evidence = await _evidence(case, rule, row["account_id"], row["amount"], temporary=row["kind"] == "TEMPORARY")
    request = {"type": "CONFIRM_FREEZE", "freeze_id": freeze_id, "basis": rule.document, "evidence": evidence}
    result = await case.act(f"confirm {freeze_id} under {document}", request)
    accepted = result["status"] == "ACCEPTED"
    await case.note(
        "CONFIRM",
        f"Confirmed {freeze_id} under the new rule",
        result="ACCEPTED" if accepted else f"REJECTED: {result.get('reason', result['status'])}",
        documents=[document],
        evidence=evidence,
    )
    await tools.db.execute(
        "update freezes set status = $3, basis = $4, kind = coalesce($5, kind) where run_key = $1 and freeze_id = $2",
        run.run_key,
        freeze_id,
        "ACTIVE" if accepted else "REVIEW_REJECTED",
        rule.document,
        result.get("kind"),
    )
    tools.signals.fire(run.run_key)  # A case may be waiting for this before it closes


async def _evidence(case: CaseFile, rule: FreezeRule, account_id: str, amount: int, *, temporary: bool) -> list[str]:
    """Everything the new rule asks for that we can get."""
    needed = rule.evidence_for(amount)
    if temporary:
        needed |= rule.evidence_to_confirm(amount)
    refs = await case.tools.db.fetch(
        "select ref from movements where case_key = $1 and to_account = $2 order by at", case.key, account_id
    )
    evidence = [*(row["ref"] for row in refs), account_id]
    proof = Proof(case, await saved_theft(case))
    if Evidence.STATEMENT in needed and (statement := await proof.statement()):
        evidence.append(statement)
    if Evidence.POLICE_REPORT in needed and (report := await proof.police_report()):
        evidence.append(report)
    if Evidence.APPROVAL in needed:
        request = {"type": "ESCALATE", "account_id": account_id, "amount": amount, "evidence": list(evidence)}
        approval = await case.act(f"approve {amount} in {account_id}", request)
        if approval["status"] == "APPROVED":
            evidence.append(approval["evidence_id"])
    return evidence
