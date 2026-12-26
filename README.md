# AgentGuard on Fly.io — personal agent with human approval limits

Prepared 26 Dec 2026 for Fly.io Hack-mas 2026 (https://fly.io/hackmas/),
deadline target 1 Jan 2027 15:00 WIB (official wording "before midnight
PST on Friday, January 1" is ambiguous, so submit early).

## What it does
One owner runs several AI agents. This personal agent checks every task
against the owner's delegation policy — a daily spending limit and a
destination allowlist — **before** calling any external connector:

- Inside the limit, allowlisted destination → approved, connector runs.
- Above the remaining limit, or outside the allowlist → held for explicit
  human approval; the connector is never touched.
- Delegation can be revoked instantly; every decision is audit-logged.
- The guard never sees or stores a secret key and refuses
  secret-key-shaped input.

## Run locally
```
python3 agent.py
```

## Status / honest gaps
- Policy layer + agent loop are working locally (adapted from the owner's
  AgentPay Guard, Stellar testnet tx
  4a87a904080f26db5f78a781e5de86c3cba7a11e550bcc78beb95579e828282e).
- The connector call in `agent.py` is a local stand-in. Remaining before
  a valid Hack-mas submission: (1) Fly.io account on the free plan
  (US$1 credit, no card), (2) deploy the agent into a Sprite and wire one
  real Sprites connector, (3) demo recording (screen/terminal text, no
  face/voice), (4) social post tagging @flydotio + submit form.
- Payout method/tax forms for prizes are not stated on the official page
  yet; confirm in the submission form before entering.
