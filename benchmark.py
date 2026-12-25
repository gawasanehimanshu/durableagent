"""Seeded fault-injection trials for A, B, C, D against the Durable Task Scheduler emulator."""
import argparse
import json
import logging
import os
import random
import socket
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
import uuid

from durabletask.azuremanaged.client import DurableTaskSchedulerClient

import common

logging.disable(logging.CRITICAL)
HERE = os.path.dirname(os.path.abspath(__file__))
SCENARIOS = ["none", "after_review", "before_payment", "after_payment", "before_notify",
             "lost_response", "bank_down", "bank_dead", "duplicate_submit",
             "concurrent_submit", "over_limit"]
NAMES = {"A": "script, restart", "B": "durable, naive", "C": "durable, idempotent",
         "D": "checkpoints, idempotent"}


CRASH_SCENARIOS = ("after_review", "before_payment", "after_payment", "before_notify")
BANK_FAULTS = ("bank_down", "bank_dead", "lost_response")


def expected_outcome(scenario):
    return {"over_limit": "rejected", "bank_dead": "needs_reconciliation"}.get(scenario, "paid")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start(script, arg, env):
    with open(os.path.join(HERE, "errors.log"), "a") as log:
        return subprocess.Popen([sys.executable, os.path.join(HERE, script), str(arg)],
                                env=env, stdout=log, stderr=log)


def run_plain(claim, env, copies, concurrent):
    """Return True if every submission ended the way the scenario requires."""
    wanted = 3 if expected_outcome(env["DA_SCENARIO"]) == "needs_reconciliation" else 0
    crashes, finished = 0, 0
    procs = [start("plain.py", json.dumps(claim), env) for _ in range(copies if concurrent else 1)]
    launched = len(procs)
    while procs and crashes < 3:
        code = procs.pop(0).wait(timeout=60)
        if code in (0, 3):
            finished += code == wanted
            if launched < copies:
                procs.append(start("plain.py", json.dumps(claim), env))
                launched += 1
        else:
            crashes += 1
            procs.append(start("plain.py", json.dumps(claim), env))
    return finished == copies, crashes


def run_durable(claim, env, copies, concurrent, endpoint, client):
    worker = start("worker.py", endpoint, env)
    crashes, ids, done = 0, [], 0
    def submit():
        ids.append(client.schedule_new_orchestration(
            "expense_workflow", input=claim, instance_id=f"{env['DA_TAG']}-{len(ids)}"))

    for _ in range(copies if concurrent else 1):
        submit()
    deadline = time.time() + 90
    while time.time() < deadline:
        if worker.poll() is not None:
            crashes += 1
            worker = start("worker.py", endpoint, env)
        states = [client.get_orchestration_state(i) for i in ids]
        done = sum(bool(s) and s.runtime_status.name in ("COMPLETED", "FAILED") for s in states)
        if done == len(ids):
            if len(ids) == copies:
                break
            submit()
        time.sleep(0.02)
    worker.kill()
    worker.wait()
    wanted = json.dumps(expected_outcome(env["DA_SCENARIO"]))
    states = [client.get_orchestration_state(i) for i in ids]
    right = sum(bool(s) and s.runtime_status.name == "COMPLETED" and s.serialized_output == wanted
                for s in states)
    return right == copies, crashes


def verify(claim, scenario, ended, crashes, bank_db, side_db):
    """Judge from the ledger, never from what the workflow says about itself."""
    bank = common.bank_ledger(bank_db)
    paid = bank.execute("SELECT claim, payee, amount FROM payments").fetchall()
    faults = bank.execute("SELECT COUNT(*) FROM faults").fetchone()[0]
    side = sqlite3.connect(side_db)
    side.execute("CREATE TABLE IF NOT EXISTS model_calls(claim)")
    side.execute("CREATE TABLE IF NOT EXISTS notices(claim)")
    calls = side.execute("SELECT COUNT(*) FROM model_calls").fetchone()[0]
    noticed = [row[0] for row in side.execute("SELECT claim FROM notices")]
    expected = 1 if expected_outcome(scenario) == "paid" else 0
    wrong = any(p != (claim["id"], claim["payee"], claim["amount"]) for p in paid)
    wrong_notice = any(c != claim["id"] for c in noticed)
    unsafe = len(paid) > expected or wrong or wrong_notice or (bool(noticed) and not paid)
    incomplete = not ended or len(paid) < expected or (expected == 1 and not noticed)
    if scenario in CRASH_SCENARIOS:
        fault_fired = crashes > 0
    elif scenario in BANK_FAULTS:
        fault_fired = faults > 0
    else:
        fault_fired = True
    return dict(unsafe=unsafe, incomplete=incomplete, payments=len(paid),
                extra_payments=max(len(paid) - expected, 0), model_calls=calls,
                notices=len(noticed), duplicate_notices=max(len(noticed) - expected, 0),
                fault_fired=fault_fired)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--trials", type=int, default=5, help="per configuration and scenario")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--modes", default="ABCD")
    ap.add_argument("--only", choices=SCENARIOS, help="run a single scenario")
    ap.add_argument("--endpoint", default="localhost:8080")
    args = ap.parse_args()
    scenarios = [args.only] if args.only else SCENARIOS
    run_id = uuid.uuid4().hex[:6]
    bank_port = free_port()
    bank = start("bank.py", bank_port, dict(os.environ))
    time.sleep(1)
    client = DurableTaskSchedulerClient(host_address=args.endpoint, secure_channel=False,
                                        taskhub="default", token_credential=None)
    plan = [(m, s, i) for m in args.modes for s in scenarios for i in range(args.trials)]
    random.Random(args.seed).shuffle(plan)
    rows = []
    try:
        with tempfile.TemporaryDirectory() as tmp:
            for n, (mode, scenario, i) in enumerate(plan):
                rng = random.Random(f"{args.seed}:{scenario}:{i}")  # same claim in every mode
                amount = 5000.0 if scenario == "over_limit" else float(rng.randint(20, 900))
                claim = {"tenant": "t1", "id": f"claim-{n}", "payee": f"emp-{rng.randint(1, 99)}",
                         "amount": amount}
                bank_db, side_db = os.path.join(tmp, f"{n}.bank"), os.path.join(tmp, f"{n}.side")
                env = dict(os.environ, DA_DB=side_db, DA_BANK_DB=bank_db, DA_MODE=mode,
                           DA_SCENARIO=scenario, DA_TAG=f"{run_id}-{n}", DA_BANK_URL=f"http://127.0.0.1:{bank_port}/pay")
                copies = 2 if scenario.endswith("_submit") else 1
                concurrent = scenario == "concurrent_submit"
                began = time.perf_counter()
                if mode in "AD":
                    ended, crashes = run_plain(claim, env, copies, concurrent)
                else:
                    ended, crashes = run_durable(claim, env, copies, concurrent, args.endpoint, client)
                seconds = time.perf_counter() - began
                rows.append(dict(mode=mode, scenario=scenario, trial=i, crashes=crashes,
                                 seconds=seconds,
                                 **verify(claim, scenario, ended, crashes, bank_db, side_db)))
                r = rows[-1]
                print(f"{n + 1}/{len(plan)} {mode} {scenario}: crashes={r['crashes']} "
                      f"payments={r['payments']} unsafe={r['unsafe']} "
                      f"incomplete={r['incomplete']} {seconds:.1f}s", flush=True)
    finally:
        bank.kill()
    with open("results_emulator.json", "w") as f:
        json.dump(rows, f, indent=1)
    print("UNSAFE trials / INCOMPLETE trials (of %d each)" % args.trials)
    print(f"{'scenario':18}" + "".join(f"{NAMES[m]:>26}" for m in args.modes))
    for s in scenarios:
        cells = ""
        for m in args.modes:
            r = [x for x in rows if x["mode"] == m and x["scenario"] == s]
            cells += f"{sum(x['unsafe'] for x in r):>19} / {sum(x['incomplete'] for x in r):<4}"
        print(f"{s:18}{cells}")
    print()
    for m in args.modes:
        r = [x for x in rows if x["mode"] == m]
        bad = sum(x["unsafe"] for x in r)
        calm = [x["seconds"] for x in r if x["scenario"] == "none"]
        crashed = sorted(x["seconds"] for x in r if x["crashes"])
        print(f"{m} {NAMES[m]:24} unsafe {bad}/{len(r)}, "
              f"extra payments {sum(x['extra_payments'] for x in r)}, "
              f"duplicate notices {sum(x['duplicate_notices'] for x in r)}, "
              f"model calls {sum(x['model_calls'] for x in r)}, "
              f"no-fault median {statistics.median(calm or [0]):.2f}s, "
              f"crash median {statistics.median(crashed) if crashed else 0:.2f}s")


if __name__ == "__main__":
    main()
