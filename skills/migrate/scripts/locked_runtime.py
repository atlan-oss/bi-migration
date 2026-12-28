"""Run the plugin's scripts, and the engine they use, from its frozen Python project.

Keep the project independent of the working folder. uv owns each invocation's
isolated interpreter. Only the wheel cache, never that interpreter path, is reusable.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
FEATURES = {"pbix": "Power BI files (.pbix)"}
EXTRAS = frozenset(FEATURES)
CORE = "reading and translating dashboards"
_UV_HELP = "BI Migration needs uv on PATH. See https://docs.astral.sh/uv/getting-started/installation/ and retry."
_PROJECT_HELP = "The BI Migration package is incomplete. Refresh the plugin before retrying."
PYTHON_HELP = "No Python 3.11, 3.12 or 3.13 is available to uv. Prepare BI Migration's tools to get one."


def preflight() -> str | None:
    """Check local prerequisites without creating an environment or resolving packages."""
    if not shutil.which("uv"):
        return _UV_HELP
    for name in ("pyproject.toml", "uv.lock"):
        path = ROOT / name
        if not path.is_file() or path.is_symlink():
            return _PROJECT_HELP
    return None


def source_names() -> set[str]:
    """The package sources uv.lock downloads from, without any credentials in their URLs."""
    # Setup shows this before a supported Python exists, so it cannot use tomllib.
    names = set()
    try:
        lock = (ROOT / "uv.lock").read_text(encoding="utf-8")
        for url in set(re.findall(r"""\b(?:registry|url) = ["']([^"']+)["']""", lock)):
            parts = urlsplit(url)
            host = parts.hostname or ""
            names.add("PyPI" if host in ("pypi.org", "files.pythonhosted.org")
                      else "GitHub" if host == "github.com"
                      else f"{host}:{parts.port}" if parts.port else host)
    except (OSError, ValueError):
        names = set()
    return names - {""}


def package_sources() -> str:
    """The same sources in words, for setup's question and the download messages."""
    names = source_names()
    if not names:
        return "the package index in uv.lock"
    return " and ".join(sorted(names, key=lambda name: (name != "PyPI", name)))


def decode_utf8(value: bytes | str, *, errors: str = "strict") -> str:
    return value.decode("utf-8", errors=errors) if isinstance(value, bytes) else value


class MissingPython(ValueError):
    """uv could not find an installed interpreter in the supported range."""


def installed_python() -> str:
    """Find an existing interpreter without using the caller's project or fetching Python."""
    uv = shutil.which("uv")
    if not uv:
        raise ValueError(_UV_HELP)
    try:
        result = subprocess.run(
            [str(Path(uv).absolute()), "python", "find", "--system", "--no-project", "--no-config",
             "--offline", "--no-python-downloads", ">=3.11,<3.14"],
            cwd=ROOT, env=environment(), stdin=subprocess.DEVNULL, capture_output=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError(failure()) from None
    if result.returncode:
        detail = decode_utf8(result.stderr or "", errors="replace").lower()
        if any(marker in detail for marker in ("no interpreter found", "no matching python",
                                               "no python installation found")):
            raise MissingPython(PYTHON_HELP)
        raise ValueError(failure(result.stderr))
    try:
        path = Path(decode_utf8(result.stdout).strip())
    except UnicodeDecodeError:
        raise ValueError(failure()) from None
    if not path.is_absolute() or not path.is_file():
        raise ValueError(failure())
    return str(path)


def require_python(python=None) -> None:
    """On older system Python, launch this bundled script once with a supported local Python."""
    if sys.version_info >= (3, 11):
        return
    # Restart the original bundled entry point once, before it reads stdin or starts any work.
    entry = Path(getattr(sys.modules['__main__'], '__file__', None) or '').resolve()
    fix = PYTHON_HELP
    if (entry.suffix == '.py' and ROOT / 'skills' in entry.parents
            and not os.environ.get('ATLAN_BI_MIGRATION_RELAUNCHED')):
        try:
            python = python or installed_python()
            env = dict(os.environ, ATLAN_BI_MIGRATION_RELAUNCHED='1')
            raise SystemExit(subprocess.call([python, '-E', '-s', '-B', str(entry), *sys.argv[1:]], env=env))
        except ValueError as error:
            fix = str(error)
        except OSError:
            fix = failure()
    print(json.dumps({'status': 'blocked',
                      'message': 'These helpers need Python 3.11 or later. The current version is %d.%d.' % sys.version_info[:2],
                      'fix': fix}))
    raise SystemExit(2)


def fingerprint() -> str:
    digest = hashlib.sha256()
    for name in ("pyproject.toml", "uv.lock"):
        path = ROOT / name
        if not path.is_file() or path.is_symlink():
            raise ValueError(_PROJECT_HELP)
        digest.update(hashlib.sha256(path.read_text(encoding="utf-8").encode()).digest())
    return digest.hexdigest()


def command(script: Path, args, features=()) -> list[str]:
    """Select extras by fixed name and execute a Python file inside this plugin."""
    script = Path(script).resolve()
    if (not script.is_relative_to(ROOT / "skills") or script == HERE / "prepare.py"
            or script.suffix != ".py" or not script.is_file()):
        raise ValueError("Choose a bundled BI Migration script.")
    argv = _command(features) + [str(script), *map(str, args)]
    refresh(features)
    return argv


def _project_args() -> list[str]:
    problem = preflight()
    if problem:
        raise ValueError(problem)
    return [
        "uv", "run", "--directory", str(ROOT), "--project", str(ROOT),
        "--frozen", "--isolated", "--no-dev", "--no-build", "--no-config", "--no-python-downloads",
    ]


def _extras(features) -> list[str]:
    selected = set(features)
    if not selected <= EXTRAS:
        raise ValueError("Unknown BI Migration feature.")
    return [item for feature in sorted(selected) for item in ("--extra", feature)]


def _command(features) -> list[str]:
    """Every launch of the plugin's tools stays offline. Only setup and refresh() contact a package source."""
    return _project_args() + ["--offline"] + _extras(features)


class CacheMiss(ValueError):
    """The frozen project needs a wheel missing from the local cache."""


def _probe(argv, features, *, verify=False, timeout=300) -> dict[str, str]:
    script = HERE / "runtime_check.py"
    if not script.is_file() or script.is_symlink():
        raise ValueError(_PROJECT_HELP)
    online = "--offline" not in argv
    args = sorted(set(features))
    if online:
        args = ["--prime"]
    elif verify:
        args.insert(0, "--verify")
    try:
        result = subprocess.run(
            [*argv, str(script), *args], env=environment(),
            stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError(failure()) from None
    if result.returncode:
        group = decode_utf8(result.stdout or "", errors="replace").strip()
        if group in EXTRAS | {"core"}:
            task = FEATURES.get(group, CORE)
            raise ValueError(f"The tools for {task} could not load. Check system requirements and prepare them again.")
        code = failure_code(result.stderr)
        if code == "runtime_network":
            if online:
                raise ValueError(f"Setup could not fetch a package from {package_sources()}. "
                                 "Check network access and retry setup.")
            raise CacheMiss(message(code, features=features))
        raise ValueError(message(code))
    if online:
        return {}
    try:
        info = json.loads(decode_utf8(result.stdout or "{}"))
    except ValueError:
        raise ValueError(failure()) from None
    if not isinstance(info, dict) or not all(isinstance(info.get(key), str)
                                             for key in ("python", "platform", "machine")):
        raise ValueError(failure())
    return {key: info[key] for key in ("python", "platform", "machine")}


def prepare(features) -> dict[str, str]:
    """Only the user-invoked setup skill may populate the cache. Its target is fixed."""
    _probe(_project_args() + _extras(features), features)
    # An ephemeral or disabled cache must never be reported as ready.
    try:
        return inspect_cache(features)
    except CacheMiss:
        raise ValueError("Setup could not reuse the packages offline. Check that uv can keep a local cache.") from None


def inspect_cache(features) -> dict[str, str]:
    return _probe(_command(features), features, verify=True)


def summary_path() -> Path:
    base = Path(os.environ.get("XDG_CACHE_HOME", ""))
    if not base.is_absolute():
        if sys.platform == "darwin":
            base = Path.home() / "Library/Caches"
        elif os.name == "nt" and Path(os.environ.get("LOCALAPPDATA", "")).is_absolute():
            base = Path(os.environ["LOCALAPPDATA"])
        else:
            base = Path.home() / ".cache"
    return base / "atlan/bi-migration/setup.json"


def _groups(names) -> bool:
    return isinstance(names, list) and set(names) <= EXTRAS


def read_summary(path) -> dict:
    """What setup prepared on this computer. Its values only ever select this plugin's own fixed package groups."""
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 4096:
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data["fingerprint"], str) or not _groups(data["features"]):
            return {}
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return {}
    try:
        approved = data["approved"]
        if not _groups(approved["features"]) or not isinstance(approved["sources"], list):
            raise ValueError
    except (ValueError, TypeError, KeyError):
        data.pop("approved", None)
    return data


def save_summary(path, data) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        json.dump(data, tmp, sort_keys=True)
    try:
        os.replace(tmp.name, path)
    except OSError:
        os.unlink(tmp.name)
        raise


def approve(summary, features) -> dict:
    """Record a yes to downloading these tools now and their later versions, from the sources setup named.
    Earlier tools stay approved only if their yes already covered every one of these sources."""
    sources, earlier = source_names(), summary.get("approved", {"features": [], "sources": []})
    kept = earlier["features"] if sources <= set(earlier["sources"]) else []
    return {"features": sorted({*kept, *features}), "sources": sorted(sources)}


def refresh_approved(summary, features=()) -> bool:
    approved, sources = summary.get("approved"), source_names()
    return bool(approved and sources) and sources <= set(approved["sources"]) and set(features) <= set(approved["features"])


_refresh_tried = set()


def refresh(features) -> None:
    """Before a tool's first use after a plugin update, fetch the version the update pins, if setup covered that."""
    wanted, path, current = set(features), summary_path(), fingerprint()
    summary = read_summary(path)
    if summary.get("fingerprint") == current and wanted <= set(summary["features"]):
        return
    # A launch can check its tools and then build its command. One failed download is enough for both.
    attempt = (current, frozenset(wanted))
    if attempt in _refresh_tried or not refresh_approved(summary, wanted):
        return
    _refresh_tried.add(attempt)
    try:
        try:
            info = _probe(_command(wanted), wanted)
        except CacheMiss:
            print(f"Preparing BI Migration's tools for the updated plugin, from {package_sources()}.", file=sys.stderr)
            # Shorter than setup's own limit: some callers stop a launch after two minutes.
            _probe(_project_args() + _extras(wanted), wanted, timeout=90)
            info = _probe(_command(wanted), wanted)
        latest = read_summary(path) or summary
        ready = set(latest["features"]) if latest["fingerprint"] == current else set()
        save_summary(path, {**latest, **info, "fingerprint": current, "features": sorted(ready | wanted)})
    except OSError:
        return
    except ValueError as error:
        if str(error) == FAILURES["runtime_integrity"]:
            raise
        # Otherwise the offline launch that follows says what is missing and how to repair it.


def check_ready(features) -> str | None:
    try:
        refresh(features)
        _probe(_command(features), features)
    except ValueError as exc:
        return str(exc)
    return None


def environment(connectors=()) -> dict[str, str]:
    """Do not inherit another project's Python imports or virtual environment. `connectors` says which of
    powerbi and tableau the engine may use to fetch from a link."""
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV")}
    env["METRICS_AGENT_FEATURES"] = ",".join(sorted(connectors))
    # An update replaces the plugin's folder, so nothing compiled is written there.
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    # Children write UTF-8 to pipes, as their callers read them, also on Windows.
    env.setdefault("PYTHONUTF8", "1")
    return env


FAILURES = {
    "runtime_start_failed": (
        "BI Migration could not start its locked tools. "
        "Prepare them again to check Python and the local packages."
    ),
    "runtime_uv_crash": (
        "uv crashed while starting the BI Migration tools. "
        "Update uv using your environment's approved installation method, then retry."
    ),
    "runtime_network": "Some local tools are missing. Prepare them, then resume this task.",
    "runtime_integrity": "A package did not match its locked hash. Stop setup and report the mismatch.",
    "runtime_wheel": (
        "A locked dependency has no compatible wheel for this OS, CPU architecture or Python version. "
        "Retry in an environment supported by that feature."
    ),
}


def failure_code(stderr: str | bytes | None = None) -> str:
    """Classify known uv diagnostics before returning any user-facing text."""
    if isinstance(stderr, bytes):
        stderr = stderr.decode("utf-8", errors="replace")
    detail = (stderr or "").lower()
    if "panicked at" in detail and ("tokio executor failed" in detail or "uv/src/" in detail.replace("\\", "/")):
        return "runtime_uv_crash"
    if "hash mismatch" in detail or "does not match the expected hash" in detail:
        return "runtime_integrity"
    if any(marker in detail for marker in (
        "no wheels with a matching", "no wheel with a matching", "no compatible wheel",
        "doesn't have a source distribution or wheel for the current platform",
        "is not available as a wheel", "has no binary distribution",
    )):
        return "runtime_wheel"
    if any(marker in detail for marker in (
        "network connectivity is disabled", "network is unreachable", "not found in the cache",
        "error sending request for url", "failed to download", "failed to fetch",
        "failed to lookup address information", "dns error", "could not resolve host",
        "connection refused", "connection timed out", "proxy connect", "proxy denied",
    )):
        return "runtime_network"
    return "runtime_start_failed"


def message(code, *, features=()) -> str:
    """Describe the task without asking people to pass internal feature names."""
    if code == "runtime_network":
        tasks = " and ".join(FEATURES[group] for group in sorted(set(features) & EXTRAS))
        if tasks:
            return f"Local tools are missing for {tasks}. Prepare them, then resume this task."
    return FAILURES.get(code, FAILURES["runtime_start_failed"])


def failure(stderr: str | bytes | None = None, *, features=()) -> str:
    # Never echo uv's raw diagnostics, which may include authenticated package index URLs.
    return message(failure_code(stderr), features=features)
