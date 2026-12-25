"""Turn the benchmark results into a pass or fail for CI."""
import json
import sys
from collections import Counter

from benchmark import SCENARIOS


def problems_in(rows):
    problems = []
    # Every design must run every scenario, the same number of times, with no repeats.
    cells = Counter((r["mode"], r["scenario"]) for r in rows)
    missing = [(m, s) for m in "ABCD" for s in SCENARIOS if not cells[(m, s)]]
    if missing:
        problems.append(f"{len(missing)} design and scenario pairs did not run, e.g. {missing[0]}")
    if len(set(cells.values())) > 1:
        problems.append("pairs ran different numbers of times")
    if len({(r["mode"], r["scenario"], r["trial"]) for r in rows}) != len(rows):
        problems.append("some trials appear twice")

    for r in rows:
        name = f"design {r['mode']}, {r['scenario']}"
        if not r["fault_fired"]:
            problems.append(f"{name}: the planned fault never happened")
        # C and D are the protected designs.
        if r["mode"] in "CD" and (r["unsafe"] or r["incomplete"] or r["duplicate_notices"]):
            problems.append(f"{name}: unsafe={r['unsafe']} incomplete={r['incomplete']} "
                            f"duplicate_notices={r['duplicate_notices']}")

    # A and B are unprotected on purpose. They must fail where a retry repeats a payment.
    for m in "AB":
        for s in ("after_payment", "lost_response"):
            if not any(r["unsafe"] for r in rows if r["mode"] == m and r["scenario"] == s):
                problems.append(f"design {m} did not pay wrongly in {s}; check the fault")
    return problems


if __name__ == "__main__":
    with open(sys.argv[1] if len(sys.argv) > 1 else "results_emulator.json") as f:
        rows = json.load(f)
    problems = problems_in(rows)
    if problems:
        print("FAILED")
        print("\n".join(problems))
        sys.exit(1)
    print(f"PASSED: {len(rows)} trials checked")
