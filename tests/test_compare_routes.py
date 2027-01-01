import json
from pathlib import Path

import pytest

from evals.compare_routes import decode
from evals.local_turns import CASES, prompt


def test_record_binding_and_invalid_fallback():
    cases = json.loads(CASES.read_text())
    report = json.loads(Path("evals/7ae5576.json").read_text())
    assert len(decode(cases, report)) == len(cases)
    row = report["rows"][0]
    row["output"] = "retry twice"
    assert decode(cases, report)[row["id"]] == "invalid"
    row["output"], row["status"] = "retry", "incomplete"
    assert decode(cases, report)[row["id"]] == "invalid"
    report["rows"][0] = report["rows"][1]
    with pytest.raises(ValueError):
        decode(cases, report)


def test_labels_and_confirmation_are_excluded():
    case = json.loads(CASES.read_text())[0]
    assert prompt(case) == prompt(dict(case, confirmed=False, outcome="FAILED", expected="handoff"))
    with pytest.raises(ValueError):
        decode([dict(case, turn="changed")], {"rows": json.loads(Path("evals/c1899de.json").read_text())["rows"][:1]})


def test_replay_keeps_judgment_and_outcomes_separate():
    import subprocess
    import sys

    result = subprocess.run([sys.executable, "-m", "evals.compare_routes"], capture_output=True,
                            text=True, timeout=90, check=True)
    reports = [json.loads(line) for line in result.stdout.splitlines()]
    runs = [r for r in reports if "summary" in r]
    assert [(r["summary"]["correct"], r["summary"]["outcomes"]) for r in runs] == [(8, 9), (4, 9), (2, 7)]
    for report in runs[1:]:
        mismatch = next(r for r in report["rows"] if r["id"] == "mismatch")
        assert mismatch["backend"] == "IDENTITY_NOT_VERIFIED"
        assert mismatch["requested"] == "retry" and not mismatch["retries"]
