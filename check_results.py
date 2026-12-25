"""Turn the benchmark results into a pass or fail for CI."""
import json
import sys

rows = json.load(open(sys.argv[1] if len(sys.argv) > 1 else "results_emulator.json"))
problems = []

# C and D are the protected designs: no wrong payment, no unfinished claim.
for mode in "CD":
    runs = [r for r in rows if r["mode"] == mode]
    if not runs:
        problems.append(f"design {mode} did not run")
    for r in runs:
        if r["unsafe"] or r["incomplete"]:
            problems.append(f"design {mode}, {r['scenario']}: "
                            f"unsafe={r['unsafe']} incomplete={r['incomplete']}")

# A and B are unprotected on purpose. If neither fails, the faults are not firing.
if not any(r["unsafe"] for r in rows if r["mode"] in "AB"):
    problems.append("A and B never paid wrongly, so fault injection may be broken")

if problems:
    print("FAILED")
    print("\n".join(problems))
    sys.exit(1)
print(f"PASSED: {len(rows)} trials checked")
