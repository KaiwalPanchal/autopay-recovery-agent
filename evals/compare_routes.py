"""Replay recorded decisions locally without loading either model."""
import argparse
import hashlib
import json
import math
from pathlib import Path
from statistics import median

from .local_turns import prompt
from .routes import baseline, run


def decode(cases, record):
    expected = {c["id"]: hashlib.sha256(prompt(c).encode()).hexdigest() for c in cases}
    rows = record["rows"]
    if len(rows) != len(expected) or {r["id"] for r in rows} != expected.keys():
        raise ValueError("Missing or duplicate turn")
    decisions = {}
    for row in rows:
        if row["prompt_sha256"] != expected[row["id"]]:
            raise ValueError("Prompt mismatch")
        output = row["output"]
        decisions[row["id"]] = (output if row["status"] == "ok" and
                                output in ("retry", "handoff", "cancel", "decline") else "invalid")
    return decisions


def compare(cases, files):
    yield from baseline(cases)
    for path in files:
        report = json.loads(path.read_text(encoding="utf-8"))
        decisions = decode(cases, report)
        rows = report["rows"]
        times = sorted(r["seconds"] for r in rows)
        print(json.dumps(dict(snapshot=report["snapshot"], invalid=list(decisions.values()).count("invalid"),
                              p50_s=median(times), p95_s=times[math.ceil(.95*len(times))-1],
                              input_tokens=sum(r["input_tokens"] for r in rows) if all("input_tokens" in r for r in rows) else None,
                              output_tokens=sum(r["output_tokens"] for r in rows) if all("output_tokens" in r for r in rows) else None)))
        yield report["snapshot"], decisions


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("files", type=Path, nargs="*")
    args = parser.parse_args()
    files = args.files or [Path(__file__).with_name(name + ".json") for name in ("7ae5576", "c1899de")]
    run(lambda cases: compare(cases, files))
