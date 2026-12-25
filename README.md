# DurableAgent

Fault testing for an AI expense agent that moves money. The question: when the process crashes or a reply is lost, does anyone get paid twice?

Built with Microsoft Agent Framework and the Durable Task Python SDK, tested against Microsoft's Durable Task Scheduler emulator.

Status: work in progress.

## Workflow

1. An agent reviews an expense claim and recommends approve or reject.
2. A fixed policy decides. The model cannot authorize a payment over the limit.
3. A separate bank service (HTTP and SQLite) makes the payment.
4. A notification is recorded.

The model is a deterministic mock, so results measure the infrastructure, not model quality. The bank is simulated.

## Four setups compared

| Setup | Progress saved by | Duplicate protection at the bank |
|---|---|---|
| A | nothing, restart from the beginning | no |
| B | Durable Task Scheduler | no |
| C | Durable Task Scheduler | yes |
| D | hand-written SQLite checkpoints | yes |

Duplicate protection means an idempotency key built from the business operation (tenant, claim, action). The bank stores the key, a fingerprint of the request and the receipt in one transaction. A repeat gets the original receipt. The same key with a different amount or payee is rejected.

## Results

11 scenarios, 5 repeats each, 55 trials per setup. A trial is unsafe if the bank ledger shows an extra or wrong payment, or a notice without a payment. Correctness is judged from the ledger, not from what the workflow reports.

| Scenario | A | B | C | D |
|---|---|---|---|---|
| no fault | 0 | 0 | 0 | 0 |
| crash after model reply | 0 | 0 | 0 | 0 |
| crash before payment | 0 | 0 | 0 | 0 |
| crash after payment | 5 | 5 | 0 | 0 |
| crash before notification | 5 | 0 | 0 | 0 |
| payment made, reply lost | 5 | 5 | 0 | 0 |
| bank unavailable briefly | 0 | 0 | 0 | 0 |
| bank unavailable always | 0 | 0 | 0 | 0 |
| same claim submitted twice | 5 | 5 | 0 | 0 |
| same claim submitted concurrently | 5 | 5 | 0 | 0 |
| claim over the limit | 0 | 0 | 0 | 0 |
| **Unsafe trials, of 55** | **25** | **20** | **0** | **0** |

Raw data: `results_emulator.json`.

These numbers came from an earlier, weaker checker. It did not compare the claim id, count duplicate notices or check the final outcome of each run. A rerun with the current checker is pending.

## Human approval

`approval.py` adds a step where a person must approve before money moves. `test_approval.py` checks that:

- nothing is paid while the workflow waits
- an approval sent while the worker is down is not lost
- approving twice pays once
- a rejection, or no answer before the deadline, pays nothing
- the payee cannot approve their own claim

The approval itself is not authenticated. Anyone who can reach the scheduler can send one under any name. A real deployment needs a signed-in approver.

## Tests on every change

GitHub Actions (`.github/workflows/ci.yml`) starts the emulator, runs the bank tests, one trial of every scenario and the approval tests. `check_results.py` fails the build if any design and scenario pair is missing, a planned fault never happens, A or B stop failing where they should, or C or D pays wrongly, repeats a notice or ends in the wrong state. `test_checker.py` tests the checker itself.

## Tracing

The durable workers write one OpenTelemetry span per finished activity attempt to `traces.jsonl`, with step name, duration, claim id and workflow id. A step killed by a crash leaves no span. Traces are not sent anywhere yet. See `RUNBOOK.md`.

## What this shows

- The scheduler resumed every crashed workflow. Recovery alone did not prevent double payments, because a step that already moved money can run again.
- Payment safety came from duplicate protection at the bank.
- Hand-written checkpoints (D) were as safe as the durable workflow (C) on this small, linear workflow, with a lower median time in this local run. The A to D comparison does not include the approval step.

## Limits

- The emulator is not Azure. Nothing here has been deployed.
- Repeats gave identical outcomes, so this is 11 test cases, not 55 independent samples.
- No claim of exactly-once execution.
- Timings are dominated by process startup and are not a performance benchmark.

## Run it

Needs Python 3.10 or later and Docker.

```bash
docker run -d --name dts-emulator -p 127.0.0.1:8080:8080 -p 127.0.0.1:8082:8082 mcr.microsoft.com/dts/dts-emulator:latest
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m pytest -q
python benchmark.py --trials 5
```

`DurableAgent_phase1_v1.ipynb` is the earlier Colab version. It used a stand-in for redelivery and is kept for history. The results above come from the emulator.

## Next

- Signed-in approvers
- A small run with a real model
- Azure deployment with Application Insights
