"""Run the WM9QF-5 Python and browser-code tests and save their reports."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from tests.local_test_services import local_test_environment, services_available


PROJECT = Path(__file__).resolve().parent
PYTHON_SOURCE = ("booking", "config", "frontend", "scripts")
PYTHON_AREAS = {
    "test_api": "API and access control",
    "test_account_revision": "Accounts and passwords",
    "test_programme_access": "Programmes and course access",
    "test_catalogue_import": "Programmes and course access",
    "test_domain": "Booking rules and attendance",
    "test_booking_revision": "Booking rules and attendance",
    "test_concurrency": "PostgreSQL and Redis concurrency",
    "test_frontend": "Page hosting and session flows",
    "test_logging": "Server logging and audit",
    "test_logging_audit": "Server logging and audit",
    "test_operations": "Backups and maintenance",
    "test_operational_branches": "Backups and maintenance",
    "test_postgres_recovery": "Backups and maintenance",
    "test_policy": "Policy and data protection",
    "test_reporting_window": "Reporting and analytics",
    "test_revision_migration": "Upgrade and account workflows",
    "test_revision_workflows": "Upgrade and account workflows",
}
JAVASCRIPT_AREAS = {
    "frontend_core.test.mjs": "API client and UTC formatting",
    "frontend_accounts.test.mjs": "Account and password workflows",
    "frontend_password_workflows.test.mjs": "Account and password workflows",
    "frontend_semantics.test.mjs": "Accessibility and dialogs",
    "frontend_dialog.test.mjs": "Accessibility and dialogs",
    "frontend_calendar.test.mjs": "Workspace and calendar",
    "frontend_workspace_workflows.test.mjs": "Workspace and calendar",
    "frontend_booking_workflows.test.mjs": "Bookings and notifications",
    "frontend_admin_workflows.test.mjs": "Administration and reporting",
}


@dataclass(frozen=True)
class Counts:
    passed: int = 0
    failed: int = 0
    skipped: int = 0

    @property
    def total(self):
        return self.passed + self.failed + self.skipped

    def __add__(self, other):
        return Counts(self.passed + other.passed, self.failed + other.failed, self.skipped + other.skipped)

    def __sub__(self, other):
        return Counts(self.passed - other.passed, self.failed - other.failed, self.skipped - other.skipped)


@dataclass(frozen=True)
class Suite:
    areas: dict[str, Counts]
    problem: str = ""

    @property
    def counts(self):
        return sum(self.areas.values(), Counts())


class CountingResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.passed = set()

    def addSuccess(self, test):
        super().addSuccess(test)
        self.passed.add(test.id())


def test_id(test):
    return getattr(test, "test_case", test).id()


def django_counts(result):
    outcomes = dict.fromkeys(result.passed, "passed")
    outcomes.update((test_id(test), "skipped") for test, _ in result.skipped + result.expectedFailures)
    outcomes.update((test_id(test), "failed") for test, _ in result.failures + result.errors)
    outcomes.update((test_id(test), "failed") for test in result.unexpectedSuccesses)
    groups = defaultdict(lambda: {"passed": 0, "failed": 0, "skipped": 0})
    for identifier, outcome in outcomes.items():
        modules = (part for part in identifier.split(".") if part.startswith("test_"))
        module = next(modules, "Other Python tests")
        groups[PYTHON_AREAS.get(module, module)][outcome] += 1
    return groups


def discover_python_tests(results_path):
    import django
    from django.conf import settings
    from django.test.runner import DiscoverRunner

    django.setup()
    database = settings.DATABASES["default"]
    if database["ENGINE"] == "django.db.backends.postgresql":
        database.setdefault("TEST", {})["NAME"] = f"test_wm9qf5_{uuid4().hex}"

    class ReportingRunner(DiscoverRunner):
        def get_resultclass(self):
            return CountingResult

        def suite_result(self, suite, result, **kwargs):
            results_path.write_text(json.dumps(django_counts(result)), encoding="utf-8")
            return super().suite_result(suite, result, **kwargs)

    return int(bool(ReportingRunner(interactive=False, verbosity=2).run_tests(["tests"])))


def python_worker(results_path, coverage_path):
    try:
        from coverage import Coverage
    except ModuleNotFoundError as error:
        if error.name != "coverage":
            raise
        print("Install the Python development requirements to collect coverage.", file=sys.stderr)
        return discover_python_tests(results_path)

    measurement = Coverage(
        branch=True, config_file=False, data_file=None, omit=["*/migrations/*"],
        source_dirs=[str(PROJECT / directory) for directory in PYTHON_SOURCE],
    )
    with measurement.collect():
        exit_code = discover_python_tests(results_path)
    measurement.json_report(outfile=coverage_path)
    return exit_code


def read_python_areas(path):
    results = json.loads(path.read_text(encoding="utf-8"))
    return {name: Counts(**outcomes) for name, outcomes in results.items()}


def read_javascript_areas(path):
    areas = defaultdict(Counts)
    overall = None
    for line in path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        file = row.pop("file")
        counts = Counts(**row)
        if file is None:
            overall = counts
        else:
            name = Path(file).name
            areas[JAVASCRIPT_AREAS.get(name, name)] += counts
    if overall is None:
        raise ValueError("Node did not emit an overall test summary")
    remainder = overall - sum(areas.values(), Counts())
    if min(remainder.passed, remainder.failed, remainder.skipped) < 0:
        raise ValueError("Node's per-file counts exceed its overall summary")
    if remainder.total:
        areas["JavaScript runner"] = remainder
    return dict(areas)


def run_suite(command, environment, log_path, results_path, read_areas):
    with log_path.open("wb") as log:
        try:
            result = subprocess.run(
                command, cwd=PROJECT, env=environment, stdin=subprocess.DEVNULL,
                stdout=log, stderr=subprocess.STDOUT,
            )
        except OSError as error:
            return Suite({}, f"Could not launch the test process. {error}")
    try:
        areas = read_areas(results_path) if results_path.is_file() else {}
    except (OSError, KeyError, TypeError, ValueError) as error:
        return Suite({}, f"Could not read the test summary. {error}")
    if result.returncode:
        return Suite(areas, f"The process exited with status {result.returncode}. See {log_path.name}.")
    if not areas or not sum(areas.values(), Counts()).total:
        return Suite(areas, f"No tests were reported. See {log_path.name}.")
    return Suite(areas)


def isolated_environment(data_directory):
    environment = {
        key: value for key, value in os.environ.items()
        if not key.startswith(("CAMPUS_", "DJANGO_", "DATABASE_", "REDIS_", "POSTGRES_", "PG", "COVERAGE_"))
        and key not in {"FIELD_ENCRYPTION_KEYS", "INDEX_KEY", "SQLITE_PATH", "TRUST_PROXY_HEADERS"}
    }
    environment.update(
        APP_PRODUCTION="0", CAMPUS_DATA_DIR=str(data_directory), CAMPUS_LOG_TO_FILE="0", CAMPUS_TEST_ASGI="1",
        DJANGO_SETTINGS_MODULE="config.settings", MAINTENANCE_MODE="0", RATE_LIMITS_ENABLED="1",
        PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1",
    )
    return environment


def python_and_runtime(requested):
    local_env = PROJECT / ".venv"
    local_python = local_env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    python = local_python if local_python.is_file() else Path(sys.executable)
    if requested is not None:
        return python, requested.resolve()
    candidates = (local_env / "test-services", Path(sys.prefix) / "test-services")
    return python, next((path for path in candidates if services_available(path)), None)


def run_python(python, runtime, scratch, report_dir, environment):
    results = scratch / "python-results.json"
    coverage = report_dir / "python-coverage.json"
    log = report_dir / "python-tests.log"
    command = [python, "-B", Path(__file__).resolve(), "--python-worker", results, coverage]
    suite = Suite({})
    try:
        with local_test_environment(runtime, scratch / "services", environment) as python_env:
            suite = run_suite(command, python_env, log, results, read_python_areas)
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        with log.open("a", encoding="utf-8") as stream:
            stream.write(f"Isolated test services error. {error}\n")
        return Suite(suite.areas, "The isolated test services reported an error. See python-tests.log.")
    return suite


def run_javascript(scratch, report_dir, environment):
    node = shutil.which("node")
    if not node:
        return Suite({}, "Node.js is required for the frontend tests.")
    tests = (PROJECT / "tests").rglob("*.test.mjs")
    test_files = sorted(path.relative_to(PROJECT).as_posix() for path in tests)
    if not test_files:
        return Suite({}, "No frontend test files were found.")
    results = scratch / "javascript-results.jsonl"
    reporter = (PROJECT / "tests" / "frontend_test_reporter.mjs").as_uri()
    command = [
        node, "--test", "--experimental-test-coverage", "--test-coverage-include=frontend/static/**/*.js",
        "--test-coverage-include=frontend/static/**/*.mjs",
        "--test-reporter=spec", "--test-reporter-destination=stdout",
        f"--test-reporter={reporter}", f"--test-reporter-destination={results}",
        "--test-reporter=lcov", f"--test-reporter-destination={report_dir / 'javascript-coverage.lcov'}",
        *test_files,
    ]
    log = report_dir / "javascript-tests.log"
    return run_suite(command, environment, log, results, read_javascript_areas)


def coverage_rows(report_dir):
    problems = []
    metrics = {}
    try:
        totals = json.loads((report_dir / "python-coverage.json").read_text(encoding="utf-8"))["totals"]
        metrics = {
            "Python statements": (totals["covered_lines"], totals["num_statements"]),
            "Python branches": (totals["covered_branches"], totals["num_branches"]),
        }
    except (OSError, ValueError, KeyError):
        problems.append("Python coverage is unavailable. Check the development requirements and python-tests.log.")

    javascript = dict.fromkeys(("LF", "LH", "BRF", "BRH"), 0)
    files = set()
    try:
        for line in (report_dir / "javascript-coverage.lcov").read_text(encoding="utf-8").splitlines():
            record, _, value = line.partition(":")
            if record == "SF":
                files.add(value)
            elif record in javascript:
                javascript[record] += int(value)
    except (OSError, ValueError):
        files.clear()
    if not files or not javascript["LF"]:
        problems.append("JavaScript coverage is unavailable. Check the Node version and javascript-tests.log.")
    else:
        metrics.update({
            "JavaScript lines": (javascript["LH"], javascript["LF"]),
            "JavaScript branches": (javascript["BRH"], javascript["BRF"]),
        })
    return metrics, len(files), problems


def format_report(suites, database_name, coverage, measured_scripts, problems, started, elapsed):
    totals = sum((suite.counts for suite in suites.values()), Counts())
    status = "Completed with skips" if totals.skipped else "Passed"
    if problems or totals.failed:
        status = "Failed or incomplete"
    lines = [
        "# WM9QF-5 test report", "", f"Started at {started.isoformat(timespec='seconds')}.",
        f"Python database environment was {database_name}.", f"Elapsed time was {elapsed:.2f} seconds.", "",
        "## Overall result", "", f"**{status}**", "",
        "| Tests | Passed | Failed | Skipped |", "| ---: | ---: | ---: | ---: |",
        f"| {totals.total} | {totals.passed} | {totals.failed} | {totals.skipped} |", "",
    ]
    for name, suite in suites.items():
        lines.extend([
            f"## {name}", "", "| Category | Passed | Failed | Skipped |", "| --- | ---: | ---: | ---: |",
        ])
        lines.extend(
            f"| {area} | {count.passed} | {count.failed} | {count.skipped} |"
            for area, count in sorted(suite.areas.items())
        )
        count = suite.counts
        lines.extend([f"| **Total** | **{count.passed}** | **{count.failed}** | **{count.skipped}** |", ""])

    lines.extend([
        "## Code coverage", "", "| Measure | Covered | Total | Coverage |", "| --- | ---: | ---: | ---: |",
    ])
    for label in ("Python statements", "Python branches", "JavaScript lines", "JavaScript branches"):
        covered, total = coverage.get(label, (0, 0))
        if total:
            lines.append(f"| {label} | {covered} | {total} | {covered / total:.2%} |")
        else:
            lines.append(f"| {label} | - | - | Unavailable |")
    lines.extend(["", "Python coverage measures application and operational source outside migrations."])
    static_files = (PROJECT / "frontend" / "static").rglob("*")
    script_count = sum(path.is_file() and path.suffix in {".js", ".mjs"} for path in static_files)
    lines.extend([f"JavaScript measured {measured_scripts} of {script_count} frontend scripts.", ""])
    if database_name == "temporary SQLite" and suites["Python"].counts.skipped:
        lines.extend(["PostgreSQL and Redis tests require the portable test services for a full run.", ""])
    if problems:
        lines.extend(["## Run problems", "", *(f"- {problem}" for problem in problems), ""])
    return "\n".join(lines)


def main(services_dir):
    started = datetime.now(UTC)
    clock = time.monotonic()
    reports = PROJECT / "test-reports"
    reports.mkdir(exist_ok=True)
    report_dir = Path(tempfile.mkdtemp(prefix=started.strftime("%Y%m%d-%H%M%SZ-"), dir=reports))
    python, runtime = python_and_runtime(services_dir)
    database_name = "temporary PostgreSQL and Redis" if runtime else "temporary SQLite"
    with tempfile.TemporaryDirectory(prefix="wm9qf5-tests-") as temporary:
        scratch = Path(temporary)
        environment = isolated_environment(scratch / "app")
        print(f"Running Python tests with {database_name}...", flush=True)
        python_suite = run_python(python, runtime, scratch, report_dir, environment)
        print("Running frontend JavaScript tests...", flush=True)
        javascript_suite = run_javascript(scratch, report_dir, environment)

    suites = {"Python": python_suite, "Frontend JavaScript": javascript_suite}
    coverage, measured_scripts, problems = coverage_rows(report_dir)
    problems[:0] = [f"{name}. {suite.problem}" for name, suite in suites.items() if suite.problem]
    elapsed = time.monotonic() - clock
    report = format_report(suites, database_name, coverage, measured_scripts, problems, started, elapsed)
    artifacts = {
        "python-tests.log": "Python test log", "javascript-tests.log": "JavaScript test log",
        "python-coverage.json": "Python coverage details",
        "javascript-coverage.lcov": "JavaScript coverage details",
    }
    links = [f"- [{label}]({name})" for name, label in artifacts.items() if (report_dir / name).is_file()]
    report += "\n## Report files\n\n" + "\n".join(links) + "\n"
    report_path = report_dir / "report.md"
    report_path.write_text(report, encoding="utf-8")
    print(report, flush=True)
    print(f"Report saved to {report_path}")
    return int(bool(problems or any(suite.counts.failed for suite in suites.values())))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--services-dir", type=Path, help="Directory holding portable PostgreSQL and Redis test binaries.",
    )
    parser.add_argument("--python-worker", nargs=2, type=Path, help=argparse.SUPPRESS)
    arguments = parser.parse_args()
    if arguments.python_worker:
        sys.exit(python_worker(*arguments.python_worker))
    sys.exit(main(arguments.services_dir))
