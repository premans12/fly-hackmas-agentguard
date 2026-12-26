"""AgentPay Guard: a spending-policy layer for AI agents on Stellar.

Each agent is delegated a Stellar account (public key only -- this code
never sees or stores a secret key), a daily XLM limit, and an allowlist
of destination public keys. A payment inside the limit to an allowlisted
destination is approved and returned as an *unsigned* Stellar testnet
payment intent (JSON describing the payment operation) for the account
owner's own signer to sign and submit via Horizon. Anything above the
remaining limit, or to a destination outside the allowlist, is held for
explicit human approval. Every decision lands in an audit log, and a
delegation can be revoked instantly.

Honest status: policy layer + unsigned intent builder. Nothing here
signs or submits a transaction, and no real funds move.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from enum import Enum

STROOPS_PER_XLM = 10_000_000
TESTNET_PASSPHRASE = "Test SDF Network ; September 2015"
_PUBLIC_KEY_RE = re.compile(r"^G[A-Z2-7]{55}$")


def is_stellar_public_key(value: str) -> bool:
    """Shape check for a Stellar account public key (G + 55 base32 chars).

    This validates format only, not the StrKey checksum.
    """
    return isinstance(value, str) and bool(_PUBLIC_KEY_RE.match(value))


def xlm_to_stroops(xlm: float) -> int:
    if xlm <= 0:
        raise ValueError("amount must be positive")
    stroops = round(xlm * STROOPS_PER_XLM)
    if stroops <= 0:
        raise ValueError("amount below one stroop")
    return stroops


class Decision(Enum):
    APPROVED = "approved"
    HELD_FOR_HUMAN = "held_for_human"
    REJECTED = "rejected"


@dataclass
class Delegation:
    agent_id: str
    source_public_key: str
    daily_limit_stroops: int
    allowlist: set[str]
    spent_today_stroops: int = 0
    revoked: bool = False
    day: str = field(default_factory=lambda: time.strftime("%Y-%m-%d"))


@dataclass
class HeldAction:
    action_id: int
    agent_id: str
    destination: str
    amount_stroops: int
    reason: str


class AgentPayGuard:
    def __init__(self) -> None:
        self._delegations: dict[str, Delegation] = {}
        self._held: dict[int, HeldAction] = {}
        self._next_action_id = 1
        self.audit_log: list[dict] = []

    def _log(self, event: str, **details) -> None:
        self.audit_log.append({"ts": time.time(), "event": event, **details})

    def delegate(self, agent_id: str, source_public_key: str,
                 daily_limit_xlm: float, allowlist: set[str]) -> Delegation:
        if not is_stellar_public_key(source_public_key):
            raise ValueError("source must be a Stellar public key (G...)")
        bad = [a for a in allowlist if not is_stellar_public_key(a)]
        if bad:
            raise ValueError(f"allowlist entries must be public keys: {bad}")
        if daily_limit_xlm < 0:
            raise ValueError("daily limit cannot be negative")
        delegation = Delegation(
            agent_id, source_public_key,
            round(daily_limit_xlm * STROOPS_PER_XLM), set(allowlist))
        self._delegations[agent_id] = delegation
        self._log("delegate", agent_id=agent_id,
                  source=source_public_key,
                  daily_limit_stroops=delegation.daily_limit_stroops,
                  allowlist=sorted(allowlist))
        return delegation

    def revoke(self, agent_id: str) -> None:
        self._delegations[agent_id].revoked = True
        self._log("revoke", agent_id=agent_id)

    def _intent(self, delegation: Delegation, destination: str,
                amount_stroops: int, action_ref: str) -> dict:
        """Unsigned Stellar testnet payment intent for the owner's signer."""
        return {
            "network_passphrase": TESTNET_PASSPHRASE,
            "source_account": delegation.source_public_key,
            "operations": [{
                "type": "payment",
                "destination": destination,
                "asset": "native",
                "amount_stroops": amount_stroops,
                "amount_xlm": amount_stroops / STROOPS_PER_XLM,
            }],
            "memo": {"type": "text", "value": f"agentpay:{action_ref}"[:28]},
            "signed": False,
            "note": "Unsigned intent. Owner signs and submits via Horizon "
                    "testnet; AgentPay Guard never holds a secret key.",
        }

    def request_payment(self, agent_id: str, destination: str,
                        amount_xlm: float) -> tuple[Decision, dict | int | None]:
        """Return (decision, unsigned intent | held action id | None)."""
        delegation = self._delegations.get(agent_id)
        if delegation is None or delegation.revoked:
            self._log("reject", agent_id=agent_id, destination=destination,
                      reason="no active delegation")
            return Decision.REJECTED, None
        today = time.strftime("%Y-%m-%d")
        if delegation.day != today:
            delegation.day = today
            delegation.spent_today_stroops = 0
        if not is_stellar_public_key(destination):
            self._log("reject", agent_id=agent_id, destination=destination,
                      reason="destination is not a Stellar public key")
            return Decision.REJECTED, None
        try:
            amount_stroops = xlm_to_stroops(amount_xlm)
        except ValueError as exc:
            self._log("reject", agent_id=agent_id, destination=destination,
                      reason=str(exc))
            return Decision.REJECTED, None
        if destination not in delegation.allowlist:
            return self._hold(agent_id, destination, amount_stroops,
                              "destination not in allowlist")
        if (delegation.spent_today_stroops + amount_stroops
                > delegation.daily_limit_stroops):
            return self._hold(agent_id, destination, amount_stroops,
                              "above daily limit")
        delegation.spent_today_stroops += amount_stroops
        self._log("approve", agent_id=agent_id, destination=destination,
                  amount_stroops=amount_stroops,
                  spent_today_stroops=delegation.spent_today_stroops)
        return Decision.APPROVED, self._intent(
            delegation, destination, amount_stroops, agent_id)

    def _hold(self, agent_id: str, destination: str, amount_stroops: int,
              reason: str) -> tuple[Decision, int]:
        action_id = self._next_action_id
        self._next_action_id += 1
        self._held[action_id] = HeldAction(
            action_id, agent_id, destination, amount_stroops, reason)
        self._log("hold", action_id=action_id, agent_id=agent_id,
                  destination=destination, amount_stroops=amount_stroops,
                  reason=reason)
        return Decision.HELD_FOR_HUMAN, action_id

    def resolve_held(self, action_id: int,
                     human_approved: bool) -> tuple[Decision, dict | None]:
        """Human approves (returns unsigned intent) or rejects a held
        payment. Approval counts against the agent's daily spend."""
        action = self._held.pop(action_id)
        if not human_approved:
            self._log("human_reject", action_id=action_id,
                      agent_id=action.agent_id,
                      amount_stroops=action.amount_stroops)
            return Decision.REJECTED, None
        delegation = self._delegations[action.agent_id]
        if delegation.revoked:
            self._log("reject", action_id=action_id,
                      agent_id=action.agent_id,
                      reason="delegation revoked before approval")
            return Decision.REJECTED, None
        delegation.spent_today_stroops += action.amount_stroops
        self._log("human_approve", action_id=action_id,
                  agent_id=action.agent_id, destination=action.destination,
                  amount_stroops=action.amount_stroops)
        return Decision.APPROVED, self._intent(
            delegation, action.destination, action.amount_stroops,
            f"{action.agent_id}:{action_id}")

    def pending(self) -> list[HeldAction]:
        return list(self._held.values())
