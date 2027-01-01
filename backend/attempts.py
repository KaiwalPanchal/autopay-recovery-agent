"""One simulated retry per verified call. No external I/O inside the write lock."""
import json
import uuid

from sqlalchemy import select, text

from .database import CallRow, CustomerRow, EventRow, PaymentRow, Session
from .models import RetryPaymentResponse
from .recovery import recovery_machine


class Refused(Exception):
    pass


def _history(session, cid):
    return list(session.scalars(select(EventRow).where(EventRow.call_id == cid)
                                .order_by(EventRow.created_at, text("rowid"))))


def _payments(session, customer_id):
    return list(session.scalars(select(PaymentRow).where(PaymentRow.customer_id == customer_id)
                                .order_by(PaymentRow.created_at)))


def _consistent(session, customer, rows):
    audit = session.scalars(select(EventRow).join(CallRow).where(
        CallRow.customer_id == customer.customer_id, EventRow.event_type == "retry_payment"))
    by_call = {row.id: row for row in rows}
    for event in audit:
        row = by_call.pop(event.call_id, None)
        try:
            data = json.loads(event.payload)
        except ValueError:
            return False
        if (not row or not isinstance(data, dict) or row.status != data.get("status")
                or row.transaction_id != data.get("transaction_id")
                or row.amount_paise != data.get("amount_charged_paise")
                or customer.customer_id != data.get("customer_id")):
            return False
    if by_call:
        return False
    settled = [r for r in rows if r.status == "SUCCESS"]
    return (len(rows) == customer.retry_count and len(settled) <= 1
            and bool(settled) == (customer.status == "recovered")
            and all(r.transaction_id and r.amount_paise == customer.amount_paise for r in settled))


def retry_for_call(cid):
    with Session.begin() as session:
        # SQLite has no row-level FOR UPDATE. Serialize before reading permissions.
        session.execute(text("BEGIN IMMEDIATE"))
        call = session.get(CallRow, cid)
        if not call:
            raise Refused("CALL_NOT_FOUND")
        customer = session.get(CustomerRow, call.customer_id)
        reason = recovery_machine.guard(call, "retry_payment", customer)
        if reason and reason != "RETRY_LIMIT_REACHED":
            raise Refused(reason)
        rows = _payments(session, call.customer_id)
        if not _consistent(session, customer, rows):
            raise Refused(reason or "REVIEW_REQUIRED")
        prior = next((r for r in rows if r.id == cid), None)
        settled = next((r for r in rows if r.status == "SUCCESS"), None)
        if prior or settled:
            row = prior or settled
            return RetryPaymentResponse(
                customer_id=call.customer_id, currency=customer.currency,
                status="ALREADY_PAID" if row.status == "SUCCESS" else row.status,
                amount_charged_paise=0, transaction_id=row.transaction_id,
                timestamp=row.created_at, message="Existing simulated result. No new attempt.")
        if reason:
            raise Refused(reason)
        if customer.scheduled_at:
            raise Refused("SCHEDULE_PENDING")
        # SQLite insertion order under the same writer lock. A failure or
        # correction supersedes prior approvals even on a different call.
        decisions = session.scalars(select(EventRow).join(CallRow).where(
            CallRow.customer_id == call.customer_id,
            EventRow.event_type.in_(("INTENT", "payment_link", "schedule_retry", "retry_payment"))
        ).order_by(text("call_events.rowid")))
        approved = False
        for event in decisions:
            decision = json.loads(event.payload).get("intent") if event.event_type == "INTENT" else None
            if decision in ("cancel_subscription", "dispute_amount"):
                raise Refused("REVIEW_REQUIRED")
            if decision != "pay_now":
                approved = False
            elif event.call_id == cid:
                approved = True
        if not approved:
            raise Refused("RETRY_INTENT_REQUIRED")

        customer.retry_count += 1
        outcome = customer.simulated_outcome
        success = outcome == "SUCCESS_ON_RETRY" or (
            outcome == "FAIL_THEN_SUCCEED" and customer.retry_count >= 2)
        if success:
            customer.status, customer.current_state = "recovered", "RECOVERED"
        result = RetryPaymentResponse(
            customer_id=customer.customer_id, currency=customer.currency,
            status="SUCCESS" if success else "BANK_DECLINED" if outcome == "BANK_DECLINED" else "FAILED",
            amount_charged_paise=customer.amount_paise if success else 0,
            transaction_id="txn_sim_" + uuid.uuid4().hex if success else None,
            message="Simulated payment settled." if success else "Attempt failed. Do not repeat automatically.")
        session.add(PaymentRow(id=cid, customer_id=call.customer_id, status=result.status,
                               amount_paise=result.amount_charged_paise,
                               transaction_id=result.transaction_id, created_at=result.timestamp))
        session.add(EventRow(id="evt_" + uuid.uuid4().hex, call_id=cid, event_type="retry_payment",
                             payload=result.model_dump_json(), created_at=result.timestamp))
        return result


def inspect_attempt(cid):
    with Session.begin() as session:
        session.execute(text("BEGIN"))
        call = session.get(CallRow, cid)
        if not call:
            return None
        c = session.get(CustomerRow, call.customer_id)
        rows = _payments(session, call.customer_id)
        events = _history(session, cid)
        payment = next((r for r in rows if r.id == cid), None)
        consistent = _consistent(session, c, rows)
        state = ("REVIEW_REQUIRED" if not consistent else payment.status if payment else
                 "SETTLED_ELSEWHERE" if c.status == "recovered" else "NO_COMMIT_VISIBLE")
        return dict(call_id=cid, state=state, customer_retry_count=c.retry_count,
                    transaction_id=payment.transaction_id if payment else None,
                    amount_paise=payment.amount_paise if payment else None,
                    timeline=[dict(event=e.event_type, at=e.created_at,
                                   intent=json.loads(e.payload).get("intent") if e.event_type == "INTENT" else None)
                              for e in events])
