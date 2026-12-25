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

## What this shows

- The scheduler resumed every crashed workflow. Recovery alone did not prevent double payments, because a step that already moved money can run again.
- Payment safety came from duplicate protection at the bank.
- Hand-written checkpoints (D) were as safe as the durable workflow (C) on this small, linear workflow, and faster. Longer workflows with human approval and timeouts are not tested yet.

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

- Human approval with delays, duplicate events and timeouts
- A small run with a real model
- Azure deployment with Application Insights
