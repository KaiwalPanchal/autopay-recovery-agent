"""Exercise call binding, the proposal boundary and ASGI session cleanup without model weights."""
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from agent.local_audio import ORIGIN, route, speech_worker
from backend.database import db


def test_correction_cannot_authorize_retry(new_call):
    cid = new_call()
    assert route(cid, "42 42.") == "verified"
    assert route(cid, "Please retry my payment now.") == "proposed"
    assert db.events(cid)[-1] == ("preview_only", {"proposal": "retry"})
    assert route(cid, "Wait, stop. Do not charge me.") == "stopped"
    assert route(cid, "retry") == "review"
    assert db.get_call(cid).locked
    assert db.get_customer("cus_001").retry_count == 0
    assert ("INTENT", {"intent": "pay_now"}) not in db.events(cid)


def test_unverified_or_uncertain_request_escalates(new_call):
    cid = new_call()
    assert route(cid, "retry") == "review"
    assert db.get_call(cid).locked
    other = new_call()
    assert route(other, "4242") == "verified"
    assert route(other, "maybe retry next week") == "review"
    assert db.get_call(other).locked


def test_sessions_bind_server_side_and_finalize_on_disconnect(tmp_path):
    client = TestClient(speech_worker(None, tmp_path), base_url=ORIGIN)
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(ORIGIN.replace("http:", "ws:") + "/session", headers={"origin": "https://example.invalid"}):
            pytest.fail("foreign origin accepted")
    with client.websocket_connect(ORIGIN.replace("http:", "ws:") + "/session", headers={"origin": ORIGIN}) as first:
        cid = first.receive_json()["call"]
        with client.websocket_connect(ORIGIN.replace("http:", "ws:") + "/session", headers={"origin": ORIGIN}) as second:
            other = second.receive_json()["call"]
            assert other != cid
            second.send_text(cid)
            with pytest.raises(WebSocketDisconnect):
                second.receive_json()
        assert not db.get_call(cid).finalized_at
    for call in (cid, other):
        row = db.get_call(call)
        assert row.locked and row.finalized_at and row.outcome == "HUMAN_HANDOFF_REQUESTED"
        assert row.follow_up_required and row.customer_id == "cus_001"
    assert db.get_customer("cus_001").retry_count == 0
