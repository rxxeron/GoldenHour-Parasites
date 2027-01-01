"""Has stolen money frozen, by the rule of the bank that holds it."""

from dataclasses import replace

from app.cases.casefile import LOOK_AGAIN, CaseFile, HeldMoney
from app.cases.picture import Picture
from app.cases.proof import Proof
from app.rules.model import Evidence, FreezeRule

MOST_REQUESTS = 6  # For one account in one case
RENEW_AFTER = 10  # City minutes. NB-C14 promises 30, but the city ended a freeze after 20, and renewing takes 6


class Freezer:
    """`picture` is the latest look at the money. The case replaces it after every look."""

    def __init__(self, case: CaseFile, proof: Proof, picture: Picture):
        self._case = case
        self._proof = proof
        self.picture = picture

    async def loose_in(self, account_id: str) -> int:
        """Stolen money in an account that no freeze holds yet."""
        holding = self.picture.trail.holdings.get(account_id)
        if holding is None:
            return 0
        held = sum(money.amount for money in await self._case.held_money() if money.account_id == account_id)
        return max(holding.amount - held, 0)

    async def secure(self, account_id: str) -> None:
        """Freeze what is loose, in as many requests as the bank's rule needs, and make it permanent."""
        case = self._case
        for money in await case.held_money():  # Left temporary by a restart
            if money.account_id == account_id and money.kind == "TEMPORARY":
                await self._make_permanent(money)
        retried_missing = False
        for number in range(1, MOST_REQUESTS + 1):
            name = f"freeze {account_id} {number}"
            # A restart can come while a request is on its way. Then that request counts, not a new calculation.
            request = await case.sent_request(name) or await self._new_request(account_id)
            if request is None:
                return
            result = await self._send(name, request)
            one_request = await self._takes_one_request(account_id, request["basis"])
            if result["status"] == "ACCEPTED":
                if result["freeze_id"] not in {money.freeze_id for money in await case.held_money()}:
                    await self._keep(request, result)
                if one_request:
                    return
            elif result.get("reason") == "EVIDENCE_MISSING" and not one_request and not retried_missing:
                retried_missing = True
                await self._proof.statement()
            else:
                return

    async def _keep(self, request: dict, result: dict) -> None:
        account_id, now = request["account_id"], self._case.now
        held = HeldMoney(
            freeze_id=result["freeze_id"],
            account_id=account_id,
            bank=self._bank_of(account_id),
            amount=request["amount"],
            kind=result["kind"],
            status="ACTIVE",
            basis=request["basis"],
            since=now,
            renewed_at=now,
        )
        await self._case.save_freeze(held)
        if held.kind == "TEMPORARY":
            await self._make_permanent(held)

    async def _new_request(self, account_id: str) -> dict | None:
        """Ask for what is loose now. None when there is nothing to freeze, or no proof for it."""
        loose = await self.loose_in(account_id)
        unfrozen = (await self._case.ledger.account(account_id)).unfrozen
        amount = loose if unfrozen is None else min(loose, unfrozen)
        if amount <= 0:
            return None
        rule = await self._quickest_rule(account_id, amount)
        if rule is None:
            bank = self._bank_of(account_id)
            await self._case.note(
                "DECISION",
                f"Cannot freeze {account_id}: {bank} has no freeze rule in force",
                unsure=f"No freeze rule is in force at {bank} right now",
            )
            return None
        amount = min(amount, rule.most_per_request or amount)
        evidence = await self._evidence(rule.evidence_for(amount), account_id, amount)
        return self._request(rule, account_id, amount, evidence) if evidence else None

    def _request(self, rule: FreezeRule, account_id: str, amount: int, evidence: list[str]) -> dict:
        request = {
            "type": "REQUEST_FREEZE",
            "account_id": account_id,
            "amount": amount,
            "basis": rule.document,
            "evidence": evidence,
        }
        if channel := rule.channel_at(self._case.now):
            request["channel"] = channel
        return request

    async def _send(self, name: str, request: dict) -> dict:
        account_id, documents = request["account_id"], [request["basis"]]
        asked = f"{self._bank_of(account_id)} to freeze {request['amount']:,} Tk in {account_id}"
        reasons = self.picture.assessments[account_id].reasons
        await self._case.note(
            "DECISION", f"Asked {asked}", reason=reasons, documents=documents, evidence=request["evidence"]
        )
        result = await self._case.act(name, request)
        await self._case.note("FREEZE", f"Answer after asking {asked}", result=outcome(result), documents=documents)
        return result

    def _bank_of(self, account_id: str) -> str:
        return self.picture.trail.holdings[account_id].bank

    async def _takes_one_request(self, account_id: str, document: str) -> bool:
        rules = await self._rules(self._bank_of(account_id))
        return any(rule.document == document and rule.one_request_per_case for rule in rules)

    async def _quickest_rule(self, account_id: str, amount: int) -> FreezeRule | None:
        """Banks can allow a freeze in more than one way. Take the one whose proof we can have first."""
        rules = await self._rules(self._bank_of(account_id))
        if not rules:
            return None

        def minutes_to_proof(rule: FreezeRule) -> tuple[int, bool]:
            needed = rule.evidence_for(min(amount, rule.most_per_request or amount))
            wait = 0
            if Evidence.POLICE_REPORT in needed and not self._proof.report_in_hand:
                wait += 1_000
            if Evidence.APPROVAL in needed:
                wait += 8
            if Evidence.STATEMENT in needed and not self._proof.statement_in_hand:
                wait += 5
            return wait, rule.temporary

        return min(rules, key=minutes_to_proof)

    async def _rules(self, bank: str) -> list[FreezeRule]:
        return await self._case.tools.rules.freeze_rules(self._case.run.run_key, bank, self._case.now)

    async def _evidence(self, needed: frozenset[Evidence], account_id: str, amount: int) -> list[str] | None:
        """The trace, the account check, and whatever else the rule needs. None when we can't get it."""
        evidence = [*self.picture.trail.holdings[account_id].refs, account_id]
        proof = self._proof
        if statement := await proof.statement() if Evidence.STATEMENT in needed else proof.statement_in_hand:
            evidence.append(statement)
        if Evidence.POLICE_REPORT in needed:
            report = await proof.police_report()
            if not report:
                return None
            evidence.append(report)
        if Evidence.APPROVAL in needed:
            approval = await self._approval(account_id, amount, evidence)
            if not approval:
                return None
            evidence.append(approval)
        return evidence

    async def _approval(self, account_id: str, amount: int, evidence: list[str]) -> str | None:
        request = {"type": "ESCALATE", "account_id": account_id, "amount": amount, "evidence": list(evidence)}
        result = await self._case.act(f"approve {amount} in {account_id}", request)
        await self._case.note(
            "APPROVAL",
            f"Asked the duty manager to approve a freeze of {amount:,} Tk in {account_id}",
            result=outcome(result),
            evidence=evidence,
        )
        return result.get("evidence_id")

    async def _make_permanent(self, held: HeldMoney) -> None:
        """Confirm a temporary freeze. While the proof isn't here yet, keep renewing it."""
        case = self._case
        needs_report = None
        while True:
            rule = await self._rule_behind(held)
            if rule is None:
                return
            if needs_report is None:
                needs_report = Evidence.POLICE_REPORT in rule.evidence_to_confirm(held.amount)
            minutes = RENEW_AFTER - (case.now - held.renewed_at).total_seconds() / 60
            report = await self._proof.police_report_within(minutes) if needs_report else None
            has_ended = False
            rule = await self._rule_behind(held)  # The bank may have changed it while we waited
            if rule is None:
                return
            if report or not needs_report:
                result = await self._confirm(held, rule, [report] if report else [])
                if result["status"] == "ACCEPTED":
                    await case.save_freeze(replace(held, kind="PERMANENT", basis=rule.document))
                    return
                if result.get("reason") == "POLICE_REPORT_REQUIRED":
                    needs_report = True
                elif result.get("reason") == "FREEZE_ENDED":
                    has_ended = True
                else:
                    return
            if case.minutes_left < LOOK_AGAIN:
                return
            if not has_ended:
                await self._rest_until_renewal(held)
            renewed = await self._renew(held, rule)
            if renewed is None:
                return
            held = renewed

    async def _rule_behind(self, held: HeldMoney) -> FreezeRule | None:
        rules = await self._rules(held.bank)
        if not rules:
            return None
        return next((rule for rule in rules if rule.document == held.basis), rules[0])

    async def _rest_until_renewal(self, held: HeldMoney) -> None:
        """The caller may have answered at once that there is no report. Then there is still time left."""
        minutes = RENEW_AFTER - (self._case.now - held.renewed_at).total_seconds() / 60
        await self._case.sleep(min(minutes, self._case.minutes_left))

    async def _confirm(self, held: HeldMoney, rule: FreezeRule, report: list[str]) -> dict:
        evidence = [*(await self._evidence(rule.evidence, held.account_id, held.amount) or []), *report]
        name = await self._case.next_name(f"confirm {held.freeze_id}")
        request = {
            "type": "CONFIRM_FREEZE",
            "freeze_id": held.freeze_id,
            "basis": rule.document,
            "evidence": evidence,
        }
        result = await self._case.act(name, request)
        await self._case.note(
            "CONFIRM",
            f"Asked {held.bank} to make {held.freeze_id} permanent",
            result=outcome(result),
            documents=[rule.document],
            evidence=evidence,
        )
        return result

    async def _renew(self, held: HeldMoney, rule: FreezeRule) -> HeldMoney | None:
        """Ask for the same freeze again. None when the bank refuses."""
        case = self._case
        evidence = await self._evidence(rule.evidence, held.account_id, held.amount) or []
        name = await case.next_name(f"renew {held.account_id}")
        result = await self._send(name, self._request(rule, held.account_id, held.amount, evidence))
        if result["status"] != "ACCEPTED":
            return None
        renewed = replace(held, freeze_id=result["freeze_id"], basis=rule.document, renewed_at=case.now)
        if renewed.freeze_id != held.freeze_id:  # The old freeze had already ended
            await case.save_freeze(replace(held, status="LAPSED"))
            renewed = replace(renewed, since=case.now)
        await case.save_freeze(renewed)
        return renewed


def outcome(result: dict) -> str:
    return f"{result['status']}: {result['reason']}" if "reason" in result else result["status"]
