"""Approval-delay tests. They need the Durable Task Scheduler emulator running."""
import json
import os
import socket
import subprocess
import sys
import time
import uuid

import pytest
from durabletask.azuremanaged.client import DurableTaskSchedulerClient

import bank

HERE = os.path.dirname(os.path.abspath(__file__))
ENDPOINT = os.environ.get("DTS_ENDPOINT", "localhost:8080")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Run:
    def __init__(self, tmp_path):
        port = free_port()
        self.bank_db = str(tmp_path / "bank")
        self.trace = str(tmp_path / "traces.jsonl")
        self.env = dict(os.environ, DA_DB=str(tmp_path / "side"), DA_BANK_DB=self.bank_db,
                        DA_MODE="C", DA_SCENARIO="none", DA_TRACE=self.trace,
                        DA_BANK_URL=f"http://127.0.0.1:{port}/pay")
        self.bank = self.start("bank.py", port)
        self.worker = None
        self.start_worker()
        self.client = DurableTaskSchedulerClient(
            host_address=ENDPOINT, secure_channel=False, taskhub="default",
            token_credential=None)
        time.sleep(1)

    def start(self, script, arg):
        return subprocess.Popen([sys.executable, os.path.join(HERE, script), str(arg)],
                                env=self.env)

    def start_worker(self):
        self.worker = self.start("approval.py", ENDPOINT)

    def kill_worker(self):
        self.worker.kill()
        self.worker.wait()

    def submit(self, timeout=60):
        claim = {"tenant": "t1", "id": f"claim-{uuid.uuid4().hex[:8]}", "payee": "emp-1",
                 "amount": 50.0, "approval_timeout": timeout}
        return self.client.schedule_new_orchestration("approval_workflow", input=claim)

    def wait_until_waiting(self, iid):
        deadline = time.time() + 30
        while time.time() < deadline:
            state = self.client.get_orchestration_state(iid)
            if state and "waiting_for_approval" in (state.serialized_custom_status or ""):
                return
            time.sleep(0.05)
        pytest.fail("workflow never started waiting for approval")

    def approve(self, iid, approved=True, approver="manager-1"):
        self.client.raise_orchestration_event(
            iid, "approval", data={"approved": approved, "approver": approver})

    def result(self, iid):
        state = self.client.wait_for_orchestration_completion(iid, timeout=60)
        return json.loads(state.serialized_output)

    def payments(self):
        conn = bank.connect(self.bank_db)
        return conn.execute("SELECT COUNT(*) FROM payments").fetchone()[0]

    def close(self):
        self.kill_worker()
        self.bank.kill()
        self.bank.wait()


@pytest.fixture
def run(tmp_path):
    r = Run(tmp_path)
    yield r
    r.close()


def test_nothing_is_paid_while_waiting_then_paid_once(run):
    iid = run.submit()
    run.wait_until_waiting(iid)
    time.sleep(3)
    assert run.payments() == 0
    run.approve(iid)
    assert run.result(iid) == "paid"
    assert run.payments() == 1


def test_approval_sent_while_the_worker_is_down_is_not_lost(run):
    iid = run.submit()
    run.wait_until_waiting(iid)
    run.kill_worker()
    run.approve(iid)
    time.sleep(1)
    assert run.payments() == 0
    run.start_worker()
    assert run.result(iid) == "paid"
    assert run.payments() == 1


def test_approval_sent_twice_pays_once(run):
    iid = run.submit()
    run.wait_until_waiting(iid)
    run.approve(iid)
    run.approve(iid)
    assert run.result(iid) == "paid"
    assert run.payments() == 1


def test_rejection_pays_nothing(run):
    iid = run.submit()
    run.wait_until_waiting(iid)
    run.approve(iid, approved=False)
    assert run.result(iid) == "rejected_by_approver"
    assert run.payments() == 0


def test_payee_cannot_approve_own_claim(run):
    iid = run.submit()
    run.wait_until_waiting(iid)
    run.approve(iid, approver="emp-1")
    assert run.result(iid) == "invalid_approver"
    assert run.payments() == 0


def test_no_answer_times_out_without_paying(run):
    iid = run.submit(timeout=3)
    assert run.result(iid) == "approval_timed_out"
    assert run.payments() == 0


def test_each_step_is_traced(run):
    iid = run.submit()
    run.wait_until_waiting(iid)
    run.approve(iid)
    assert run.result(iid) == "paid"
    with open(run.trace) as f:
        spans = [json.loads(line) for line in f]
    assert [s["name"] for s in spans] == ["review", "pay", "notify"]
    assert all(s["attributes"]["workflow.instance_id"] == iid for s in spans)
