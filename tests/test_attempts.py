"""Real SQLite commits, HTTP handlers and child-process loss. No network."""
from concurrent.futures import ThreadPoolExecutor
import subprocess
import sys
from threading import Barrier

import pytest
from sqlalchemy import select

from backend.database import db, PaymentRow, Session


def authorize(client, internal, cid):
    assert client.post(f"/internal/calls/{cid}/intent", headers=internal,
                       json={"intent": "pay_now"}).status_code == 200


def snapshot(client, operator, cid):
    result = client.get(f"/api/calls/{cid}/attempt", headers=operator)
    assert result.status_code == 200
    return result.json()


def test_overlap_one_settlement_across_calls(client, internal, operator, new_call, verify):
    calls = [new_call(), new_call()]
    for cid in calls:
        verify(cid)
        authorize(client, internal, cid)
    barrier = Barrier(8)

    def send(i):
        barrier.wait(timeout=15)
        return client.post(f"/internal/calls/{calls[i % 2]}/retry", headers=internal).json()["data"]

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(send, range(8)))
    assert [r["status"] for r in results].count("SUCCESS") == 1
    assert sum(r["amount_charged_paise"] for r in results) == 129900
    assert len({r["transaction_id"] for r in results}) == 1
    views = [snapshot(client, operator, cid) for cid in calls]
    assert {v["state"] for v in views} == {"SUCCESS", "SETTLED_ELSEWHERE"}
    assert sum(e["event"] == "retry_payment" for v in views for e in v["timeline"]) == 1
    with Session() as session:
        assert len(session.scalars(select(PaymentRow)).all()) == 1
    other = next(v["call_id"] for v in views if v["state"] == "SETTLED_ELSEWHERE")
    assert client.post(f"/internal/calls/{other}/finalize", headers=internal).json()["data"]["outcome"] == "SETTLED_ELSEWHERE"
    new_call()
    assert db.get_customer("cus_001").status == "recovered"
    assert db.get_customer("cus_001").retry_count == 1


@pytest.mark.parametrize("before_commit", [True, False])
def test_process_loss(client, internal, operator, new_call, verify, before_commit):
    cid = new_call()
    verify(cid)
    authorize(client, internal, cid)
    # Terminate after the SQL flush but before COMMIT, or just after commit
    # without ever returning an acknowledgement to the caller.
    script = """
import os, sys
from sqlalchemy import event
from backend.database import engine
from backend.attempts import retry_for_call
if sys.argv[2] == 'True':
    event.listen(engine, 'commit', lambda connection: os._exit(41))
retry_for_call(sys.argv[1])
os._exit(42)
"""
    result = subprocess.run([sys.executable, "-c", script, cid, str(before_commit)], timeout=25)
    assert result.returncode == (41 if before_commit else 42)
    view = snapshot(client, operator, cid)
    assert view["customer_retry_count"] == int(not before_commit)
    assert view["state"] == ("NO_COMMIT_VISIBLE" if before_commit else "SUCCESS")
    assert [e["event"] for e in view["timeline"]] == ["identity", "INTENT"] + (
        [] if before_commit else ["retry_payment"])
    if not before_commit:
        replay = client.post(f"/internal/calls/{cid}/retry", headers=internal).json()["data"]
        assert replay["status"] == "ALREADY_PAID" and replay["amount_charged_paise"] == 0
        assert replay["transaction_id"] == view["transaction_id"]
        assert snapshot(client, operator, cid) == view


def test_failure_replay_and_fresh_consent(client, internal, operator, new_call, verify):
    cid = new_call("cus_006")
    verify(cid, "cus_006")
    url = f"/internal/calls/{cid}/retry"
    assert client.post(url, headers=internal).json()["detail"]["code"] == "RETRY_INTENT_REQUIRED"
    authorize(client, internal, cid)
    for _ in range(2):
        assert client.post(url, headers=internal).json()["data"]["status"] == "FAILED"
    assert snapshot(client, operator, cid)["customer_retry_count"] == 1
    other = new_call("cus_006")
    verify(other, "cus_006")
    authorize(client, internal, other)
    assert client.post(f"/internal/calls/{other}/retry", headers=internal).json()["data"]["status"] == "SUCCESS"
    assert snapshot(client, operator, other)["customer_retry_count"] == 2


def test_inconsistent_legacy_record_needs_review(client, operator, internal, new_call, verify):
    cid = new_call()
    verify(cid)
    authorize(client, internal, cid)
    db.update_customer("cus_001", status="recovered")
    assert snapshot(client, operator, cid)["state"] == "REVIEW_REQUIRED"
    assert client.get(f"/api/calls/{cid}/attempt", headers=internal).status_code != 200
    assert client.post(f"/internal/calls/{cid}/retry", headers=internal).json()["detail"]["code"] == "REVIEW_REQUIRED"


def test_orphan_legacy_failure_blocks_every_call(client, internal, operator, new_call, verify):
    cid = new_call("cus_006")
    db.add_payment("cus_006", 0, "FAILED")
    db.add_event(cid, "retry_payment", {"customer_id": "cus_006", "status": "FAILED",
                                        "amount_charged_paise": 0})
    db.update_customer("cus_006", retry_count=1)
    for current in [cid, new_call("cus_006")]:
        verify(current, "cus_006")
        authorize(client, internal, current)
        assert snapshot(client, operator, current)["state"] == "REVIEW_REQUIRED"
        assert client.post(f"/internal/calls/{current}/retry", headers=internal).json()["detail"]["code"] == "REVIEW_REQUIRED"
    assert db.get_customer("cus_006").retry_count == 1


def test_missing_intent_and_settled_followups():
    from agent.text_harness import run
    from backend.payments import payment_service

    assert run("cus_001", action="retry_payment")["result"] is None
    assert db.get_customer("cus_001").retry_count == 0
    run("cus_001", action="retry_payment", intent="pay_now")
    assert payment_service.schedule_retry("cus_001", "tomorrow").status == "ALREADY_PAID"
    assert payment_service.generate_payment_link("cus_001").status == "ALREADY_PAID"


def test_script_replay_and_refusal():
    from agent.simulate_call import run_scenario

    assert run_scenario("cus_001", "retry")["amount_recovered_paise"] == 129900
    assert run_scenario("cus_001", "retry")["amount_recovered_paise"] == 0
    for mode in ("expired", "schedule"):
        assert run_scenario("cus_001", mode)["outcome"] == "already_paid"
    assert run_scenario("cus_002", "retry")["outcome"] == "not_retryable"
    assert run_scenario("cus_003", "retry")["outcome"] == "bank_declined"


def test_schedule_blocks_immediate_retry(client, internal, new_call, verify):
    from datetime import datetime, timedelta, timezone
    cid = new_call()
    verify(cid)
    authorize(client, internal, cid)
    url = f"/internal/calls/{cid}"
    when = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    assert client.post(url + "/schedule", headers=internal, json={"scheduled_time": when}).is_success
    assert client.post(url + "/retry", headers=internal).json()["detail"]["code"] == "SCHEDULE_PENDING"
    assert db.get_customer("cus_001").retry_count == 0


def test_earlier_failure_survives_later_recovery():
    from agent.text_harness import run
    from backend.recovery import recovery_machine

    first = run("cus_006", intent="pay_now", action="retry_payment")
    second = run("cus_006", intent="pay_now", action="retry_payment")
    assert first["final"]["outcome"] == "FAILED"
    assert second["final"]["outcome"] == "RECOVERED"
    assert recovery_machine.finalize(first["call_id"]) == first["final"]


def test_overlapping_approvals_do_not_cover_next_attempt(client, internal, new_call, verify):
    calls = [new_call("cus_006") for _ in range(2)]
    for cid in calls:
        verify(cid, "cus_006")
        authorize(client, internal, cid)
    barrier = Barrier(8)

    def send(i):
        barrier.wait(timeout=15)
        return client.post(f"/internal/calls/{calls[i % 2]}/retry", headers=internal).json()

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(send, range(8)))
    assert sum(r.get("data", {}).get("status") == "FAILED" for r in results) == 4
    assert sum(r.get("detail", {}).get("code") == "RETRY_INTENT_REQUIRED" for r in results) == 4
    assert db.get_customer("cus_006").retry_count == 1


def test_cancel_elsewhere_and_post_commit_dispute(client, internal, operator, new_call, verify):
    first, second = new_call(), new_call()
    for cid in (first, second):
        verify(cid)
    authorize(client, internal, first)
    assert client.post(f"/internal/calls/{second}/intent", headers=internal,
                       json={"intent": "cancel_subscription"}).is_success
    assert client.post(f"/internal/calls/{first}/retry", headers=internal).json()["detail"]["code"] == "REVIEW_REQUIRED"
    assert db.get_customer("cus_001").retry_count == 0

    cid = new_call("cus_006")
    verify(cid, "cus_006")
    authorize(client, internal, cid)
    assert client.post(f"/internal/calls/{cid}/retry", headers=internal).json()["data"]["status"] == "FAILED"
    cid = new_call("cus_006")
    verify(cid, "cus_006")
    authorize(client, internal, cid)
    url = f"/internal/calls/{cid}"
    assert client.post(url + "/retry", headers=internal).json()["data"]["status"] == "SUCCESS"
    assert client.post(url + "/intent", headers=internal, json={"intent": "dispute_amount"}).is_success
    result = client.post(url + "/finalize", headers=internal).json()["data"]
    assert result["outcome"] == "RECOVERED" and result["follow_up_required"]
    assert snapshot(client, operator, cid)["timeline"][-1]["intent"] == "dispute_amount"


def test_cli_future_schedule_survives_second_call(new_call, client, internal):
    from datetime import datetime, timezone
    from agent.simulate_call import run_scenario

    assert run_scenario("cus_001", "later")["outcome"] == "scheduled"
    assert datetime.fromisoformat(db.get_customer("cus_001").scheduled_at) > datetime.now(timezone.utc)
    client.post(f"/internal/calls/{new_call()}/finalize", headers=internal)
    assert db.get_stats().scheduled_count == 1
    assert run_scenario("cus_002", "expired")["outcome"] == "payment_link_generated"


@pytest.mark.parametrize("scenario", ["cancel", "decline", "later", "expired"])
def test_script_supersedes_http_approval(scenario, client, internal, new_call, verify):
    from agent.simulate_call import run_scenario

    cid = new_call()
    verify(cid)
    authorize(client, internal, cid)
    scripted = run_scenario("cus_001", scenario)
    assert db.get_call(scripted["call_id"]).finalized_at
    assert client.post(f"/internal/calls/{cid}/retry", headers=internal).status_code == 403
    assert db.get_customer("cus_001").retry_count == 0


def test_link_refused_during_schedule(client, internal, new_call, verify):
    from agent.text_harness import run

    run("cus_001", action="schedule_retry")
    cid = new_call()
    verify(cid)
    response = client.post(f"/internal/calls/{cid}/payment-link", headers=internal)
    assert response.json()["detail"]["code"] == "SCHEDULE_PENDING"
    refused = run("cus_001", action="payment_link")
    assert refused["result"]["status"] == "SCHEDULE_PENDING"
    assert refused["final"]["outcome"] != "PAYMENT_LINK_SENT"
    assert not db.get_customer("cus_001").recovery_link


def test_dispute_requires_followup_after_decline(client, internal, new_call, verify):
    from agent.text_harness import run

    run("cus_001", intent="pay_now", action="retry_payment")
    cid = new_call()
    verify(cid)
    for intent in ("decline", "dispute_amount"):
        assert client.post(f"/internal/calls/{cid}/intent", headers=internal, json={"intent": intent}).is_success
    final = client.post(f"/internal/calls/{cid}/finalize", headers=internal).json()["data"]
    assert final["outcome"] == "HUMAN_HANDOFF_REQUESTED" and final["follow_up_required"]
