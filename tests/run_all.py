"""Run every test, several at a time: python tests/run_all.py. The browser tests are slow one after another."""
import re
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SLOW = ("old_notice", "never_clicked_again", "code", "slow", "taken")  # started first, so nothing long is left for the end


def groups() -> list:
    """Each browser test on its own, and every other test file together."""
    sys.path.insert(0, str(ROOT))
    from tests import test_selfapply
    each = ["tests.test_selfapply.Forms." + n for n in unittest.TestLoader().getTestCaseNames(test_selfapply.Forms)]
    each.sort(key=lambda n: not any(s in n for s in SLOW))
    others = sorted({v.__name__ for v in vars(test_selfapply).values() if isinstance(v, type) and issubclass(v, unittest.TestCase)
                     and v.__module__ == test_selfapply.__name__} - {"Forms"})
    files = ["tests." + f.stem for f in sorted((ROOT / "tests").glob("test_*.py")) if f.stem != "test_selfapply"]
    return [[n] for n in each] + [[f] for f in files] + [["tests.test_selfapply." + n for n in others]]


def run(names: list) -> tuple:
    r = subprocess.run([sys.executable, "-m", "unittest", *names], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    ran = re.search(r"Ran (\d+) test", r.stderr)
    return names, r.returncode, int(ran[1]) if ran else 0, r.stderr


def main() -> int:
    start, total, failed = time.time(), 0, 0
    with ThreadPoolExecutor(6) as pool:
        for names, code, ran, out in pool.map(run, groups()):
            total += ran
            if code or not ran:
                failed += 1
                print(f"FAILED {' '.join(names)}\n{out[-3000:]}")
            elif "skipped=" in out:
                print(f"skipped some of {' '.join(names)}")
    print(f"{total} tests in {time.time() - start:.0f} s: " + (f"{failed} group(s) FAILED" if failed else "all passed"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
