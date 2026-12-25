"""Agent, policy, payment client, notification and crash injection."""
import asyncio
import json
import os
import sqlite3
import urllib.request

from agent_framework import Agent, BaseChatClient, ChatResponse, Message

import bank

LIMIT = 1000


def local_db():
    """Side records (model calls, notices, checkpoints). The money lives in the bank."""
    conn = sqlite3.connect(os.environ["DA_DB"], timeout=30, isolation_level=None)
    conn.execute("CREATE TABLE IF NOT EXISTS model_calls(claim TEXT)")
    conn.execute("CREATE TABLE IF NOT EXISTS notices(claim TEXT)")
    conn.execute("CREATE TABLE IF NOT EXISTS steps(claim TEXT, step TEXT, result TEXT,"
                 " PRIMARY KEY(claim, step))")
    return conn


def bank_ledger(path):
    """Read side of the bank database, with every table present."""
    conn = bank.connect(path)
    conn.execute("CREATE TABLE IF NOT EXISTS faults(kind TEXT)")
    return conn


def crash_point(name):
    """Kill this process without cleanup, the first time the chosen point is hit."""
    if os.environ.get("DA_SCENARIO") != name:
        return
    try:
        fd = os.open(os.environ["DA_DB"] + ".crashed", os.O_CREAT | os.O_EXCL)
    except FileExistsError:
        return
    os.close(fd)
    os._exit(17)


class MockModel(BaseChatClient):
    """Deterministic stand-in for a model deployment."""

    def __init__(self, claim_id):
        super().__init__()
        self.claim_id = claim_id

    def _inner_get_response(self, *, messages, stream, options, **kwargs):
        async def respond():
            conn = local_db()
            conn.execute("INSERT INTO model_calls VALUES (?)", (self.claim_id,))
            conn.close()
            answer = json.dumps({"decision": "approve", "reason": "receipt matches"})
            return ChatResponse(messages=Message(role="assistant", contents=[answer]))

        return respond()


def review(claim):
    agent = Agent(client=MockModel(claim["id"]),
                  instructions='Reply JSON: {"decision": "approve"|"reject", "reason": str}')
    text = asyncio.run(agent.run(json.dumps(claim))).text
    decision = json.loads(text)["decision"]
    if decision not in ("approve", "reject"):
        raise ValueError(f"bad decision {decision!r}")
    crash_point("after_review")
    return decision


def authorized(decision, claim):
    """The model recommends; this policy decides."""
    return decision == "approve" and 0 < claim["amount"] <= LIMIT


def business_key(claim):
    return f"{claim['tenant']}:{claim['id']}:reimburse"


def pay(claim, idempotent):
    crash_point("before_payment")
    body = {"db": os.environ["DA_BANK_DB"], "claim": claim["id"], "payee": claim["payee"],
            "amount": claim["amount"], "fault": os.environ.get("DA_SCENARIO"),
            "key": business_key(claim) if idempotent else None}
    request = urllib.request.Request(os.environ["DA_BANK_URL"],
                                     data=json.dumps(body).encode())
    with urllib.request.urlopen(request, timeout=10) as response:
        receipt = json.load(response)["receipt"]
    crash_point("after_payment")
    return receipt


def notify(claim, idempotent):
    crash_point("before_notify")
    conn = local_db()
    if idempotent:  # one statement, so two copies cannot both insert
        conn.execute("INSERT INTO notices SELECT ? WHERE NOT EXISTS"
                     " (SELECT 1 FROM notices WHERE claim=?)", (claim["id"], claim["id"]))
    else:
        conn.execute("INSERT INTO notices VALUES (?)", (claim["id"],))
    conn.close()
