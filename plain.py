"""A: plain script, restarted from scratch. D: hand-written checkpoints + idempotency."""
import json
import os
import sys
import time

import common


def step(claim, name, fn, checkpoint):
    if not checkpoint:
        return fn()
    conn = common.local_db()
    row = conn.execute("SELECT result FROM steps WHERE claim=? AND step=?",
                       (claim["id"], name)).fetchone()
    if row is None:
        result = fn()
        conn.execute("INSERT OR IGNORE INTO steps VALUES (?,?,?)",
                     (claim["id"], name, json.dumps(result)))
    else:
        result = json.loads(row[0])
    conn.close()
    return result


def with_retry(fn, attempts=4):
    for n in range(attempts):
        try:
            return fn()
        except Exception:
            if n == attempts - 1:
                raise
            time.sleep(0.1 * 2 ** n)


def main():
    claim = json.loads(sys.argv[1])
    d = os.environ["DA_MODE"] == "D"
    decision = step(claim, "review", lambda: common.review(claim), d)
    if not common.authorized(decision, claim):
        return
    try:
        step(claim, "pay", lambda: with_retry(lambda: common.pay(claim, d)), d)
    except Exception:
        sys.exit(3)  # needs a human to reconcile
    step(claim, "notify", lambda: common.notify(claim, d), d)


if __name__ == "__main__":
    main()
