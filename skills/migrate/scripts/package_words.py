"""Settings and setup wording for BI Migration's bundled scripts."""
from pathlib import Path

import usage

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parents[2]
PREPARE = SCRIPTS / "prepare.py"
NAME = "BI Migration"
SLUG = "bi-migration"
ENV_PREFIX = "ATLAN_BI_MIGRATION"
SETUP = "prepare.py --apply core"
SETUP_ACTION = "Prepare BI Migration's tools: step 1 of its migrate skill says how."
START_ACTION = "Prepare them again to check Python and the local packages: step 1 of the migrate skill says how."
MISSING_ACTION = "Prepare them, then resume this task: step 1 of the migrate skill says how."
CORE = "reading and translating dashboards"
FEATURES = {"duckdb": "DuckDB files", "pbix": "Power BI files (.pbix)"}
IMPORTS = {"core": ("jsonschema", "yaml", "sqlglot", "metrics_agent"), "duckdb": ("duckdb",), "pbix": ("pbixray",)}
REPAIR = {"core": ("analytics-engine", "jsonschema", "pyyaml", "sqlglot"), "duckdb": ("duckdb",), "pbix": ("pbixray",)}
BASIC = {"core"}
STDLIB_FEATURES = set()
NEEDS = {}
DEFAULT_FEATURE = None
ALLOW_ALL = False
TRACK_HOST = False
REFRESH_NOTICE = STALE_APPROVED = ""   # After an update of the plugin, a new version of a package needs a new yes.


def report_ready(result, ready):
    step = "packages-ready" if ready else None
    return result, lambda: usage.report(step)
