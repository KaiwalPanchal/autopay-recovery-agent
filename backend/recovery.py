"""Call guards, identity verification and deterministic outcome derivation.

Everything that authorizes an action lives here, not in the LLM. Locks are
one-way: once a call is locked (wrong person, cancel/decline, identity
lock-out) nothing in this module unlocks it.
"""
import hmac
from .database import db, now

MAX_IDENTITY_ATTEMPTS = 3
LOCKING_INTENTS = {'cancel_subscription', 'decline', 'request_human', 'dispute_amount'}
PAYMENT_ACTIONS = {'payment_details', 'retry_payment', 'generate_payment_link', 'schedule_retry'}
# Customer record to leave behind per outcome. Outcomes not listed leave the status alone
# (RECOVERED / PAYMENT_LINK_SENT / SCHEDULED were already written by the payment service).
_OUTCOME_STATUS = {
    'CANCEL_REQUESTED': ('cancel_requested', 'CANCEL_REQUESTED'),
    'DECLINED': ('declined', 'DECLINED'),
    'UNREACHABLE': ('unreachable', 'UNREACHABLE'),
}
_BACK_TO_QUEUE = {'WRONG_PERSON', 'IDENTITY_FAILED', 'HUMAN_HANDOFF_REQUESTED', 'FAILED'}


class RecoveryStateMachine:
    def transition(self, cid, new_state, notes=None):
        """Customer-level state change. Used by the simulate_call CLI; the live HTTP path
        records state through the payment service and finalize() instead."""
        c = db.get_customer(cid)
        if not c:
            return False, 'Customer not found.'
        allowed = {'PAYMENT_FAILED': {'CONTACTING'}, 'CONTACTING': {'CUSTOMER_VERIFIED', 'UNREACHABLE'},
                   'CUSTOMER_VERIFIED': {'PAY_NOW', 'PAY_LATER', 'CANCEL', 'DECLINED'},
                   'PAY_NOW': {'RECOVERED', 'PAYMENT_LINK_SENT', 'FAILED', 'DECLINED'},
                   'PAY_LATER': {'SCHEDULED', 'PAYMENT_LINK_SENT', 'DECLINED'}, 'CANCEL': {'CANCEL_REQUESTED'}}
        if new_state != c.current_state and new_state not in allowed.get(c.current_state, set()):
            return False, f"Invalid transition: cannot move from '{c.current_state}' to '{new_state}'."
        status = {'RECOVERED': 'recovered', 'PAYMENT_LINK_SENT': 'payment_link_sent', 'SCHEDULED': 'scheduled',
                  'CANCEL_REQUESTED': 'cancel_requested', 'DECLINED': 'declined',
                  'UNREACHABLE': 'unreachable'}.get(new_state, 'in_progress' if new_state not in {'PAYMENT_FAILED', 'FAILED'} else 'payment_failed')
        db.update_customer(cid, current_state=new_state, status=status, notes=notes)
        return True, f'Customer transitioned to {new_state}.'

    def guard(self, call, action, customer=None):
        if call.locked:
            return 'CALL_LOCKED'
        if call.finalized_at:
            return 'CALL_FINALIZED'
        if action in PAYMENT_ACTIONS and not call.identity_verified:
            return 'IDENTITY_NOT_VERIFIED'
        c = customer if customer is not None else db.get_customer(call.customer_id)
        if c is None:
            return 'CUSTOMER_NOT_FOUND'
        if c.status == 'recovered' and action in ('generate_payment_link', 'schedule_retry'):
            return 'ALREADY_PAID'
        if action == 'retry_payment' and c.simulated_outcome in {'CARD_EXPIRED', 'NEEDS_PAYMENT_METHOD'}:
            return 'NOT_RETRYABLE'
        if action == 'retry_payment' and c.retry_count >= 2:
            return 'RETRY_LIMIT_REACHED'
        return None

    # ---- identity -------------------------------------------------------------------
    def mark_wrong_person(self, cid):
        db.update_call(cid, answered=True, locked=True)
        db.add_event(cid, 'wrong_person', {'result': 'wrong_person'})

    def verify_identity(self, cid, answer):
        """Check the customer's answer (last 4 of the card on file) against seed data.

        Returns (code, data). Attempts are counted atomically *before* comparing, so
        concurrent guesses cannot exceed MAX_IDENTITY_ATTEMPTS comparisons. The answer
        itself is never written to the event log.
        """
        call = db.get_call(cid)
        if call.identity_verified:
            return 'OK', {'identity_verified': True}
        attempt = db.claim_identity_attempt(cid)
        if attempt is None or attempt > MAX_IDENTITY_ATTEMPTS:
            return 'CALL_LOCKED', {'identity_verified': False}
        customer = db.get_customer(call.customer_id)
        expected = (customer.card_last4 or '') if customer else ''
        matched = bool(expected) and hmac.compare_digest(answer.encode(), expected.encode())
        db.update_call(cid, answered=True)
        if matched:
            db.update_call(cid, identity_verified=True)
            db.add_event(cid, 'identity', {'result': 'challenge_answer', 'matched': True, 'attempt': attempt})
            return 'OK', {'identity_verified': True}
        remaining = MAX_IDENTITY_ATTEMPTS - attempt
        db.add_event(cid, 'identity', {'result': 'challenge_answer', 'matched': False, 'attempt': attempt})
        if remaining <= 0:
            db.update_call(cid, locked=True)
            db.add_event(cid, 'identity_lockout', {'attempts': attempt})
            return 'IDENTITY_LOCKED', {'identity_verified': False, 'attempts_remaining': 0}
        return 'IDENTITY_MISMATCH', {'identity_verified': False, 'attempts_remaining': remaining}

    def record_intent(self, cid, intent):
        import json
        import uuid
        from sqlalchemy import text
        from .database import Session, CallRow, EventRow

        with Session.begin() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            call = session.get(CallRow, cid)
            if call.finalized_at:
                return False
            if intent in LOCKING_INTENTS:
                call.locked = True
            session.add(EventRow(id='evt_' + uuid.uuid4().hex, call_id=cid, event_type='INTENT',
                                 payload=json.dumps({'intent': intent}), created_at=now()))
            return True

    # ---- outcome --------------------------------------------------------------------
    def finalize(self, call_id):
        from sqlalchemy import text
        from .database import Session, CallRow, CustomerRow
        from .attempts import _consistent, _history, _payments
        import json

        with Session.begin() as session:
            session.execute(text("BEGIN IMMEDIATE"))
            call = session.get(CallRow, call_id)
            if not call:
                return None
            events = _history(session, call_id)
            types = [event.event_type for event in events]
            intents = [json.loads(e.payload).get('intent') for e in events if e.event_type == 'INTENT']
            c = session.get(CustomerRow, call.customer_id)
            rows = _payments(session, call.customer_id)
            if call.finalized_at:
                return {'outcome': call.outcome, 'follow_up_required': call.follow_up_required,
                        'customer_id': call.customer_id, 'sensitive_data_flagged': 'SENSITIVE_DATA_FLAG' in types}
            if not _consistent(session, c, rows):
                out, follow = 'REVIEW_REQUIRED', True
            elif any(row.id == call_id and row.status == 'SUCCESS' for row in rows):
                out, follow = 'RECOVERED', any(i in LOCKING_INTENTS for i in intents)
            elif 'cancel_subscription' in intents:
                out, follow = 'CANCEL_REQUESTED', True
            elif 'decline' in intents:
                out, follow = 'DECLINED', False
            elif 'wrong_person' in types:
                out, follow = 'WRONG_PERSON', True
            elif 'identity_lockout' in types:
                out, follow = 'IDENTITY_FAILED', True
            elif any(i in {'request_human', 'dispute_amount'} for i in intents):
                out, follow = 'HUMAN_HANDOFF_REQUESTED', True
            elif c.status == 'recovered' and 'retry_payment' not in types:
                out, follow = 'SETTLED_ELSEWHERE', False
            elif 'payment_link' in types:
                out, follow = 'PAYMENT_LINK_SENT', True
            elif 'schedule_retry' in types:
                out, follow = 'SCHEDULED', True
            elif not call.answered or 'voicemail' in types:
                out, follow = 'UNREACHABLE', True
            else:
                out, follow = 'FAILED', True
            if c.status != 'recovered' and not c.scheduled_at:
                if out in _OUTCOME_STATUS:
                    c.status, c.current_state = _OUTCOME_STATUS[out]
                elif out in _BACK_TO_QUEUE and c.status == 'in_progress':
                    c.status, c.current_state = 'payment_failed', 'PAYMENT_FAILED'
            call.outcome, call.follow_up_required, call.finalized_at = out, follow, now()
            return {'outcome': out, 'follow_up_required': follow, 'customer_id': call.customer_id,
                    'sensitive_data_flagged': 'SENSITIVE_DATA_FLAG' in types}


recovery_machine = RecoveryStateMachine()
