"""Offline scripted calls using the same identity, intent and attempt ledger as HTTP."""
from datetime import datetime, timedelta, timezone

from backend.database import db
from backend.attempts import Refused, retry_for_call
from backend.payments import payment_service
from backend.recovery import recovery_machine


def run(customer_id, identity="verified", intent=None, action=None):
    cid = db.create_call(customer_id, "text")
    if identity == "wrong_person":
        recovery_machine.mark_wrong_person(cid)
    elif identity == "verified":
        # The fictional scenario supplies the answer. Only the backend grants verification.
        recovery_machine.verify_identity(cid, db.get_customer(customer_id).card_last4)
    call = db.get_call(cid)
    if intent and (intent != "pay_now" or call.identity_verified):
        recovery_machine.record_intent(cid, intent)

    result = None
    if action == "retry_payment" and intent == "pay_now":
        try:
            result = retry_for_call(cid).model_dump()
        except Refused as exc:
            result = {"status": str(exc)}
    elif action in ("payment_link", "schedule_retry"):
        guard = "generate_payment_link" if action == "payment_link" else action
        reason = recovery_machine.guard(db.get_call(cid), guard)
        if reason:
            result = {"status": reason}
        elif action == "payment_link":
            result = payment_service.generate_payment_link(customer_id).model_dump()
        else:
            when = datetime.now(timezone.utc) + timedelta(days=2)
            result = payment_service.schedule_retry(customer_id, when.isoformat()).model_dump()
        if result["status"] in ("LINK_GENERATED", "SCHEDULED"):
            db.add_event(cid, action, result)

    return {"call_id": cid, "result": result, "final": recovery_machine.finalize(cid)}
