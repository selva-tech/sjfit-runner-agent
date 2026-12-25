"""Test the examples against the real Claude. This uses a little API credit.

    python evaluate.py            test every example
    python evaluate.py orders     test one example
"""

import asyncio
import os
import re
import sys
import tempfile


async def main(names: list[str]) -> int:
    from agent import EXAMPLES, run_agent

    unknown = [n for n in names if n not in EXAMPLES]
    if unknown:
        print(f"No example called {unknown[0]}. Choose from: {', '.join(EXAMPLES)}")
        return 2

    failed, total, cost = 0, 0, 0.0
    for name in names or EXAMPLES:
        print(f"\n{name}: {EXAMPLES[name].description}")
        for test in EXAMPLES[name].tests:
            total += 1
            try:
                result = await run_agent(name, "test", test.question)
            except Exception as problem:
                result, answer, ok = None, f"{type(problem).__name__}: {problem}", False
            else:
                answer = ((result and result.result) or "(no answer)").strip()
                ok = bool(
                    result
                    and not result.is_error
                    and re.search(test.expect, answer, re.I)
                    and not (test.reject and re.search(test.reject, answer, re.I))
                )
            cost += (result and result.total_cost_usd) or 0
            failed += not ok
            print(f"  {'PASS' if ok else 'FAIL'}  {test.question}\n        -> {answer}")
            if not ok:
                print(f"        expected: {test.expect}")

    print(f"\n{total - failed} of {total} passed, about ${cost:.3f}")
    return 1 if failed else 0


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        # Set before the examples load, so tests never touch the real run log.
        os.environ["DB_PATH"] = os.path.join(folder, "test.db")
        sys.exit(asyncio.run(main(sys.argv[1:])))
