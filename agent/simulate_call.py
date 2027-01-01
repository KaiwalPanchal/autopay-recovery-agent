"""Walk through one fictional conversation. No phone or payment provider."""
import argparse
import json

from agent.state import AgentCallState
from agent.text_harness import run
from backend.database import db

SCENARIOS = {
    "retry": ("Try my saved card once now.", "pay_now", "retry_payment"),
    "expired": ("My card expired. Can I update it?", "pay_later", "payment_link"),
    "later": ("Can you record a retry in two days?", "pay_later", "schedule_retry"),
    "cancel": ("Please cancel my subscription.", "cancel_subscription", None),
    "decline": ("No, stop.", "decline", None),
}
ALIASES = {"payment_link": "expired", "schedule": "later"}
MESSAGES = {
    "SUCCESS": "The simulated payment settled once.",
    "ALREADY_PAID": "Already settled. No new attempt.",
    "LINK_GENERATED": "The simulator generated a link. No message was sent.",
    "SCHEDULED": "The requested time is recorded. This simulator does not run scheduled payments.",
    "CANCEL_REQUESTED": "Cancellation requested for review. No subscription was changed.",
    "DECLINED": "Understood. I will stop here.",
}


def run_scenario(customer_id, scenario_type):
    customer = db.get_customer(customer_id)
    if not customer:
        print("Unknown fictional customer.")
        return {}
    request, intent, action = SCENARIOS[ALIASES.get(scenario_type, scenario_type)]
    state = AgentCallState(customer_id, customer.name)
    print("OFFLINE SIMULATION | fictional identity challenge answered by script")
    turn = run(customer_id, intent=intent, action=action)
    result = turn["result"] or {}
    code = result.get("status", turn["final"]["outcome"])
    message = MESSAGES.get(code, "No new settlement confirmed. Wait for support to review.")
    for role, line in [("Agent", "What would you like to do?"), ("Customer", request), ("Agent", message)]:
        print(f"{role}: {line}")
        state.add_transcript(role, line)
    outcome = {"SUCCESS": "recovered", "LINK_GENERATED": "payment_link_generated"}.get(code, code.lower())
    record = state.finalize(outcome=outcome, action=action or intent, intent=intent, notes=message,
                            amount_recovered_paise=result.get("amount_charged_paise", 0)).model_dump()
    record.update(call_id=turn["call_id"], follow_up_required=turn["final"]["follow_up_required"],
                  transaction_id=result.get("transaction_id"), scheduled_time=result.get("scheduled_time"))
    print(json.dumps(record, indent=2))
    return record


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--customer", default="cus_001")
    parser.add_argument("--scenario", default="retry", choices=[*SCENARIOS, *ALIASES])
    args = parser.parse_args()
    run_scenario(args.customer, args.scenario)
