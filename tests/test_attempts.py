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
