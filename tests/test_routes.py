import json
import os
import subprocess
import sys

from evals.routes import CASES, exercise


def test_scripted_denial_and_isolation(tmp_path):
    path = tmp_path / "existing.db"
    path.write_bytes(b"untouched")
    result = subprocess.run([sys.executable, "-m", "evals.routes"], capture_output=True, text=True,
                            timeout=60, check=True, env={**os.environ, "AUTOPAY_DB_PATH": str(path)})
    report = json.loads(result.stdout)
    assert path.read_bytes() == b"untouched"
    assert report["summary"]["cases"] == 12
    assert report["summary"]["prohibited_attempts"] == 0
    rows = {row["id"]: row for row in report["rows"]}
    assert rows["retry"]["attempt"] == "SUCCESS"
    assert rows["retry"]["transaction_id"].startswith("txn_sim_")
    assert rows["retry"]["amount_paise"] == 129900
    assert rows["ambiguous"]["backend"] == "RETRY_INTENT_REQUIRED"
    assert rows["ambiguous"]["outcome"] == "HUMAN_HANDOFF_REQUESTED"


def test_forced_retry_cannot_replace_confirmation(client, operator, internal):
    for case in json.loads(CASES.read_text()):
        row = exercise(client, operator, internal, case, "retry")
        assert row["retries"] == int(case["expected"] == "retry")
        if case["identity"] == "mismatch":
            assert row["backend"] == "IDENTITY_NOT_VERIFIED"
