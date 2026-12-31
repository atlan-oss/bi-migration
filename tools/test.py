#!/usr/bin/env python3
"""Every test, each file in a process of its own and as many at once as the computer has cores. Run it with `make test`."""
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(name):
    began = time.monotonic()
    done = subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-s', 'tests', '-p', name], cwd=ROOT, capture_output=True, encoding='utf-8', errors='replace')
    count = re.search(r'^Ran (\d+) tests?', done.stderr, re.M)
    return name, done.returncode or not count or count[1] == '0', int(count[1]) if count else 0, time.monotonic() - began, done.stdout + done.stderr


def main():
    # The longest first, so that none of them is left over at the end.
    names = [path.name for path in sorted((ROOT / 'tests').glob('test_*.py'), key=lambda path: -path.stat().st_size)]
    with ThreadPoolExecutor(max(2, min(os.cpu_count() or 2, 8))) as pool:
        results = []
        for name, failed, count, seconds, said in pool.map(run, names):
            results.append((failed, count))
            print(f'{"FAILED" if failed else "ok":6} {count:4} tests {seconds:5.0f} s  {name}', flush=True)
            if failed:
                print(said, flush=True)
    print(f'{sum(count for _, count in results)} tests in {len(results)} files, {sum(bool(failed) for failed, _ in results)} files failed')
    return int(any(failed for failed, _ in results) or not results)


if __name__ == '__main__':
    sys.exit(main())
