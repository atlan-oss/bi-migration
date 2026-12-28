"""Run a test program, or the engine itself, with the packages that a person has: offline, and without the tests' own."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills/migrate/scripts'))
import locked_runtime


def run(args, connectors=(), **kwargs):
    """Use cached packages only. In CI, missing packages fail the test."""
    problem = locked_runtime.preflight() or locked_runtime.check_ready(())
    if problem:
        raise RuntimeError(problem) if os.environ.get('CI') else unittest.SkipTest(problem)
    kwargs.setdefault('capture_output', True)
    with tempfile.TemporaryDirectory() as compiled:
        env = {**locked_runtime.environment(connectors), 'PYTHONPYCACHEPREFIX': compiled}
        del env['PYTHONDONTWRITEBYTECODE']
        return subprocess.run([*locked_runtime._command(()), 'python', '-P', *map(str, args)], env=env, **kwargs)


def run_probe(program, *args, **kwargs):
    return run(['-c', program, *args], **kwargs)
