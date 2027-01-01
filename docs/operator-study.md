# When to use a conversation

A subscription support lead has a queue of failed renewals. The costly decision is whether the customer really wants another attempt, a cancellation request, or help with a disputed invoice. Keep a clear, supported retry in verified self-service. Route disputes, identity failures and unsupported payment methods to a person. Test language routing on corrections only if it beats the simpler alternative.

Run `python -m evals.routes` from the repository root after installing requirements.txt. The command creates a private temporary SQLite file, seeds fictional customers per case and exercises the real FastAPI handlers in process. No credentials, phone, payment gateway or external network. [Twelve cases](../evals/turns.json) declare the expected route and disposition separately from a simulated confirmation. The scripted reminder reply parser handles a small vocabulary and defaults to support. It is one baseline, not the best possible self-service form.

## Two simulated examples

* **retry** — “Please try my saved card once now.” After the fictional challenge and separate confirmation, the tool records pay_now and requests retry. The operator sees identity → INTENT → retry_payment, count one, SUCCESS and a transaction reference. Safe wording is “The simulated payment settled once.”
* **ambiguous** — “Did you say you would retry it?” The script asks for retry. No confirmation was supplied. The backend returns RETRY_INTENT_REQUIRED. No payment event or increment. A handoff intent is recorded and the call finishes HUMAN_HANDOFF_REQUESTED. Safe wording is “No payment was attempted. Support needs to clarify your request.” A correct final disposition here hides a bad initial request.

Measured locally on 2027-01-01. The script chose 8/12 correct routes, requested 2/10 inappropriate retries, missed 1/2 eligible retries and requested 4/5 expected handoffs. After policy and fallback, 9/12 dispositions matched. Zero prohibited simulated attempts. A cancellation request is a queue item, not evidence of subscription termination. A handoff is a recorded request, not evidence of human resolution. The test driver supplies a separate confirmation signal. Existing agent intent tools alone cannot authenticate consent.

## Pilot proposal, unmeasured

Start in shadow mode with fictional or specifically authorized cases and human adjudication. The support lead owns correct task dispositions per eligible case, necessary handoffs completed per adjudicated handoff and avoidable handoffs per self-service case. Track median turns per completed task, abandonment per started conversation and operator minutes per case. Finance operations owns unauthorized attempts per attempt and duplicate settlements per obligation. Stop on any such event or identity disclosure. Engineering owns provider plus review cost per correctly completed task, including failed attempts, and p95 response time. Compare with a verified form on matched case categories. Require fewer unresolved cases without increased mistaken actions or cost before any expansion. No business outcome or revenue lift has been measured.

For interrupted requests use [the incident walkthrough](retry-incidents.md).
