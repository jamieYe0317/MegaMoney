"""Compare saved eval runs side by side, e.g. the same model on two branches,
or two models on one branch.

    python evals/compare.py evals/results/A.json evals/results/B.json ...
    python evals/compare.py --latest 3     # the three newest result files
"""

import json
import sys
from pathlib import Path

RESULTS = Path(__file__).with_name("results")


def label(run: dict) -> str:
    return f"{run['branch']}@{run['commit']} {run['model'].split(':')[-1]}"


def main(paths: list[str]) -> None:
    if paths[:1] == ["--latest"]:
        n = int(paths[1]) if len(paths) > 1 else 2
        paths = [str(p) for p in sorted(RESULTS.glob("*.json"))[-n:]]
    if not paths:
        sys.exit(__doc__)
    runs = [json.loads(Path(p).read_text()) for p in paths]

    print("Runs:")
    for i, r in enumerate(runs, 1):
        s = r["summary"]
        dirty = " (+ uncommitted)" if r.get("uncommitted_changes") else ""
        print(f"  [{i}] {label(r)}{dirty}  prompt {r['prompt_hash']}: {s['passed']}/{s['cases']} "
              f"({s['pass_rate']:.0%}), without known gaps {s['pass_rate_without_known_gaps']:.0%}, "
              f"right tool {s['right_tool_rate']:.0%}, avg {s['mean_seconds']}s")

    # A case run several times shows as passes/runs.
    ids = list(dict.fromkeys(x["id"] for r in runs for x in r["runs"]))
    print(f"\n{'case':24}" + "".join(f"[{i}]".rjust(8) for i in range(1, len(runs) + 1)))
    for case in ids:
        cells = []
        for r in runs:
            mine = [x for x in r["runs"] if x["id"] == case]
            ok = sum(x["passed"] for x in mine)
            cells.append("-" if not mine else ("ok" if ok == len(mine) else f"{ok}/{len(mine)}" if ok else "FAIL"))
        changed = "  <- differs" if len(set(cells)) > 1 else ""
        print(f"{case:24}" + "".join(c.rjust(8) for c in cells) + changed)


if __name__ == "__main__":
    main(sys.argv[1:])
