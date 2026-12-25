"""B and C: worker for the Durable Task Scheduler, in its own process so it can be killed."""
import os
import sys
import time
from datetime import timedelta

from durabletask import task
from durabletask.azuremanaged.worker import DurableTaskSchedulerWorker

import common
import telemetry

RETRY = task.RetryPolicy(first_retry_interval=timedelta(seconds=0.2),
                         backoff_coefficient=2.0, max_number_of_attempts=4)


def check_trial(ctx):
    """The scheduler keeps state between trials. Refuse leftover work."""
    if not ctx.orchestration_id.startswith(os.environ["DA_TAG"] + "-"):
        raise RuntimeError("leftover work from an earlier trial")


def review_activity(ctx, claim):
    check_trial(ctx)
    with telemetry.step("review", ctx, claim):
        return common.review(claim)


def pay_activity(ctx, claim):
    check_trial(ctx)
    with telemetry.step("pay", ctx, claim):
        return common.pay(claim, idempotent=os.environ["DA_MODE"] == "C")


def notify_activity(ctx, claim):
    check_trial(ctx)
    with telemetry.step("notify", ctx, claim):
        common.notify(claim, idempotent=os.environ["DA_MODE"] == "C")


def expense_workflow(ctx, claim):
    decision = yield ctx.call_activity(review_activity, input=claim)
    if not common.authorized(decision, claim):
        return "rejected"
    try:
        yield ctx.call_activity(pay_activity, input=claim, retry_policy=RETRY)
    except task.TaskFailedError:
        return "needs_reconciliation"
    yield ctx.call_activity(notify_activity, input=claim)
    return "paid"


if __name__ == "__main__":
    w = DurableTaskSchedulerWorker(host_address=sys.argv[1], secure_channel=False,
                                   taskhub="default", token_credential=None)
    w.add_orchestrator(expense_workflow)
    for activity in (review_activity, pay_activity, notify_activity):
        w.add_activity(activity)
    w.start()
    while True:
        time.sleep(1)
