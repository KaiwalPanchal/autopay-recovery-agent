# The acknowledgement went missing

This is an offline SQLite simulation. An operator checks `GET /api/calls/{call_id}/attempt` with the operator bearer token. Look for the state, customer-wide count, amount in paise, transaction reference and ordered event types. Do not infer settlement from the assistant's words. If the read fails or disagrees with other evidence, pause and escalate.

Use one verified call per simulated attempt. After explicit agreement record pay_now with the internal intent tool, then POST retry. A later change of mind invalidates that instruction. An outstanding schedule blocks immediate retry, including on a fresh call, until support reconciles it. The simulator does not execute schedules. A model reporting intent is not independent evidence of consent. No real charge is authorized. Wrong person, cancellation, decline and handoff lock the call. A failed attempt needs a new verified call and new agreement before another try, with a ceiling of two per fictional customer. An already settled customer stays settled across calls.

| Incident | Customer-facing guidance | Operator check |
|---|---|---|
| Eight overlapping requests on two calls | One simulated settlement. Do not submit again. | One SUCCESS and one SETTLED_ELSEWHERE. One payment of 129900 paise, count 1, one retry event. Replays report ALREADY_PAID with the original reference and zero new amount. |
| Process died just after commit | The record confirms settlement. | SUCCESS, count 1. Identity, intent and retry remain visible. Replaying does not change the timeline. |
| Process died before commit | We cannot confirm payment. Please wait while support checks. | NO_COMMIT_VISIBLE, count 0. Identity and intent only. This snapshot cannot rule out an active writer. Wait for outstanding work to finish and check again before deciding. |
| Failed attempt | It did not settle. We need fresh agreement to try again. | FAILED, amount 0, one retry event, count 1 even after replay. A second verified call can consume attempt two. |
| Contradictory records or unavailable database | Stop and request review. | REVIEW_REQUIRED or OUTCOME_UNKNOWN. Never report success or retry automatically. Reconcile the ledger before further work. |

Reproduce with `python -m pytest tests/test_attempts.py -q`. Tests use a disposable database and terminate child processes on either side of the actual commit. One local eight-request run before the change wrote seven simulated successes with count one. Repeating it after the change wrote one. This is a reproduction, not an incidence estimate.

The call ID is the new payment row key. A SQLite immediate transaction serializes permission checks, count, payment and audit. Existing legacy payment IDs are left intact. Historical rows without a call link cannot reliably be attributed. The operator view reports a snapshot, not an in-flight provider status. This design assumes one obligation per seeded customer. Real providers would require durable operation IDs per obligation, independent authorization, provider-side deduplication, reconciliation and a separate pending state. No transaction spans a network call.

When two calls have prior approval and one fails, the other must stop. A new approval must follow the failure. A cancellation or dispute on any call puts future retries on hold for human review. There is no automatic release. For a settled call with a subsequent dispute, the settlement stands and follow-up is required. Inspect the intent field in the timeline. A competing call without its own attempt finalizes as SETTLED_ELSEWHERE. An earlier failed attempt keeps its own disposition. PAYMENT_LINK_SENT is a legacy backend state for link generation only. Nothing is delivered.

FAILED on a **call** means the conversation ended without a more specific disposition. It cannot establish that a payment attempt occurred. Use the attempt view to distinguish a recorded failure from NO_COMMIT_VISIBLE. The CLI now uses the text harness for every branch, including stops and cancellations. Scheduling blocks both link issuance and immediate retry. Only successful link generation produces a payment_link event.
