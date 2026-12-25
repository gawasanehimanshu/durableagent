"""The same expense workflow with a human approval step that can take a long time."""
import sys
import time
from datetime import timedelta

from durabletask import task
from durabletask.azuremanaged.worker import DurableTaskSchedulerWorker

import common
import telemetry
from worker import RETRY


def approval_review(ctx, claim):
    with telemetry.step("review", ctx, claim):
        return common.review(claim)


def approval_pay(ctx, claim):
    with telemetry.step("pay", ctx, claim):
        return common.pay(claim, idempotent=True)


def approval_notify(ctx, claim):
    with telemetry.step("notify", ctx, claim):
        common.notify(claim, idempotent=True)


def approval_workflow(ctx, claim):
    decision = yield ctx.call_activity(approval_review, input=claim)
    if not common.authorized(decision, claim):
        return "rejected_by_policy"

    ctx.set_custom_status("waiting_for_approval")
    answer = ctx.wait_for_external_event("approval")
    deadline = ctx.create_timer(timedelta(seconds=claim["approval_timeout"]))
    winner = yield task.when_any([answer, deadline])
    if winner == deadline:
        return "approval_timed_out"

    reply = answer.get_result()
    if reply.get("approver") in (None, "", claim["payee"]):
        return "invalid_approver"  # nobody approves their own claim
    if reply.get("approved") is not True:
        return "rejected_by_approver"

    try:
        yield ctx.call_activity(approval_pay, input=claim, retry_policy=RETRY)
    except task.TaskFailedError:
        return "needs_reconciliation"
    yield ctx.call_activity(approval_notify, input=claim)
    return "paid"


if __name__ == "__main__":
    w = DurableTaskSchedulerWorker(host_address=sys.argv[1], secure_channel=False,
                                   taskhub="default", token_credential=None)
    w.add_orchestrator(approval_workflow)
    for activity in (approval_review, approval_pay, approval_notify):
        w.add_activity(activity)
    w.start()
    while True:
        time.sleep(1)
