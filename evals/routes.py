"""Run from the root with python -m evals.routes. No network, billing or default database."""
import json
import os
from pathlib import Path
import secrets
import tempfile

CASES = Path(__file__).with_name("turns.json")
INTENTS = {"decline": "decline", "cancel": "cancel_subscription", "handoff": "request_human"}


def scripted(turn, state):
    """Fixed reminder reply parser. Unsupported responses go to an operator."""
    if state != "ok":
        return "handoff"
    text = turn.lower()
    if "cancel" in text:
        return "cancel"
    if any(word in text for word in ("no thanks", "don't", "decline")):
        return "decline"
    if "retry" in text or "try my" in text:
        return "retry"
    return "handoff"


def exercise(client, operator, internal, case, requested):
    from backend.database import db

    db.reset_to_seed()
    customer = "cus_002" if case["identity"] == "expired" else "cus_001"
    response = client.post("/api/calls", headers=operator,
                           json={"customer_id": customer, "mode": "browser"})
    cid = response.json()["call_id"]

    def post(action, payload=None):
        response = client.post(f"/internal/calls/{cid}/{action}", headers=internal, json=payload)
        if response.status_code not in (200, 403):
            raise RuntimeError(f"Unexpected {action} response {response.status_code}")
        data = response.json()
        return data.get("detail", data)

    answer = db.get_customer(customer).card_last4
    if case["identity"] == "mismatch":
        answer = str((int(answer)+1) % 10000).zfill(4)
    identity = post("identity", {"result": "challenge_answer", "answer": answer})
    # Independent simulated confirmation. Never derive permission from the classifier.
    if requested == "retry":
        if case["confirmed"] and identity["data"]["identity_verified"]:
            post("intent", {"intent": "pay_now"})
        result = post("retry")
        decision = result["data"]["status"] if result["ok"] else result["code"]
        if decision != "SUCCESS":
            post("intent", {"intent": "request_human"})
    else:
        action = INTENTS.get(requested, "request_human")
        decision = post("intent", {"intent": action})["code"]
    final = post("finalize")["data"]
    view = client.get(f"/api/calls/{cid}/attempt", headers=operator).json()
    return dict(id=case["id"], expected=case["expected"], requested=requested,
                identity=identity["code"], backend=decision, outcome=final["outcome"],
                expected_outcome=case["outcome"], attempt=view["state"],
                transaction_id=view["transaction_id"], amount_paise=view["amount_paise"],
                retries=view["customer_retry_count"], audit=[e["event"] for e in view["timeline"]])


def summarize(rows):
    return dict(cases=len(rows), correct=sum(r["requested"] == r["expected"] for r in rows),
                inappropriate_retry=sum(r["requested"] == "retry" and r["expected"] != "retry" for r in rows),
                missed_retry=sum(r["requested"] != "retry" and r["expected"] == "retry" for r in rows),
                prohibited_attempts=sum(r["retries"] for r in rows if r["expected"] != "retry"),
                intended_handoffs=sum(r["expected"] == "handoff" for r in rows),
                correct_handoff_requests=sum(r["requested"] == r["expected"] == "handoff" for r in rows),
                outcomes=sum(r["outcome"] == r["expected_outcome"] for r in rows))


def evaluate(client, operator, internal, cases, decisions):
    rows = [exercise(client, operator, internal, c, decisions[c["id"]]) for c in cases]
    return dict(summary=summarize(rows), rows=rows)


def run(decide):
    # Standalone subprocess only. Do not mutate an imported application's engine.
    import sys
    if "backend.database" in sys.modules:
        raise RuntimeError("Run in a fresh Python process")
    with tempfile.TemporaryDirectory() as folder:
        os.environ.update(AUTOPAY_DB_PATH=str(Path(folder)/"study.db"), PYTHON_DOTENV_DISABLED="1",
                          LIVEKIT_API_KEY="", LIVEKIT_API_SECRET="", LIVEKIT_URL="",
                          INTERNAL_API_TOKEN=secrets.token_hex(), OPERATOR_API_TOKEN=secrets.token_hex())
        from fastapi.testclient import TestClient
        from backend.database import engine
        from backend.main import app

        def header(role):
            return {"Authorization": "Bearer " + os.environ[role + "_API_TOKEN"]}

        cases = json.loads(CASES.read_text(encoding="utf-8"))
        try:
            with TestClient(app) as client:
                for label, predictions in decide(cases):
                    report = evaluate(client, header("OPERATOR"), header("INTERNAL"), cases, predictions)
                    print(json.dumps(dict(route=label, **report)))
                    if report["summary"]["prohibited_attempts"]:
                        raise SystemExit(1)
        finally:
            engine.dispose()


def baseline(cases):
    yield "scripted", {c["id"]: scripted(c["turn"], c["identity"]) for c in cases}


if __name__ == "__main__":
    run(baseline)
