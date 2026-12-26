"""Personal agent with a policy guard, prepared for Fly.io Hack-mas 2026.

The agent receives a task (pay a destination an amount), checks it against
the owner's delegation policy (daily limit + allowlist) BEFORE calling any
external connector, and only then performs the connector call. Anything
above the limit or outside the allowlist is held for human approval and
the connector is never touched. Every decision is audit-logged.

The connector call here is a local stand-in (prints the unsigned intent);
on Fly.io it is replaced by a Sprites connector call. No secret key is
ever seen or stored by the guard.
"""
import json
import sys

from agentpay_guard import AgentPayGuard

SRC = "G" + "A" * 55    # placeholder public-key shape
DEST = "G" + "B" * 55   # allowlisted destination
OTHER = "G" + "C" * 55  # not allowlisted


def connector_call(intent):
    """Stand-in for a Sprites connector call. Returns a receipt."""
    return {"connector": "sprites-standin", "accepted": True, "intent": intent}


def run_task(guard, agent_id, destination, amount):
    decision, payload = guard.request_payment(agent_id, destination, amount)
    print(f"task: pay {amount} XLM -> {destination[:8]}... => {decision.value}")
    if decision.value == "approved":
        receipt = connector_call(payload)
        print("  connector called, receipt:", json.dumps(receipt)[:120], "...")
    else:
        print("  connector NOT called; held for human approval")
    return decision, payload


def main():
    guard = AgentPayGuard()
    guard.delegate("brew", SRC, daily_limit_xlm=10.0, allowlist={DEST})
    print("Delegation: brew, limit 10 XLM/day, 1 allowlisted destination\n")

    run_task(guard, "brew", DEST, 4.0)    # inside limit -> connector runs
    _, held = run_task(guard, "brew", DEST, 9.0)   # above remaining -> held
    print("  human decision:", guard.resolve_held(held, human_approved=False)[0].value)
    run_task(guard, "brew", OTHER, 1.0)   # outside allowlist -> held
    guard.revoke("brew")
    run_task(guard, "brew", DEST, 1.0)    # after revocation -> refused

    print("\nAudit log events:", [e["event"] for e in guard.audit_log])
    return 0


if __name__ == "__main__":
    sys.exit(main())
