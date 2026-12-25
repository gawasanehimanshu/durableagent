# Runbook

What to do when something goes wrong. This covers the local emulator setup only.

## A claim ended as `needs_reconciliation`

The payment step failed 4 times. Do not assume the money did not move.

1. Find the claim's key: `<tenant>:<claim id>:reimburse`.
2. Ask the bank: `sqlite3 <bank db> "SELECT receipt FROM idem WHERE key='<key>'"`.
3. A receipt means it was paid. Record the notice by hand.
4. No receipt does not prove it was not paid. A request may still be in flight, so wait and ask again. Also check the `payments` table for the claim id.
5. Only for setups that send a key (C, D, approval): submit the same claim again with the same details. The key protects against paying twice.
6. Setups A and B send no key, so never resubmit without checking `payments` by hand.

## A claim is stuck at `waiting_for_approval`

This is normal until the deadline. Send an `approval` event to the workflow id, or let it time out.

## The worker stopped

Start it again with `python worker.py localhost:8080` (or `approval.py`). It needs the same `DA_*` variables as before. The scheduler hands unfinished steps back to it.

## The emulator stopped

`docker start dts-emulator`. Do not count on the emulator keeping workflows across a restart. Check the bank before submitting claims again.

## Finding what happened

`traces.jsonl` has one line per finished activity attempt, so a retried step can appear more than once. Search it for the claim id. A missing step either never ran or was cut off by a crash. The bank ledger is the source of truth for money.
