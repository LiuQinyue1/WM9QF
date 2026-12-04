"""Run all project tests and report results by area with code coverage."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from collections import Counter
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from tests.coverage_reporting import (
    javascript_coverage_flags,
    measure_python,
    show_javascript_coverage,
    show_python_coverage,
)
from tests.local_test_services import local_test_environment


PROJECT = Path(__file__).resolve().parent
DJANGO_RESULT = "__WM9QF_DJANGO_RESULT__="
PYTHON_AREAS = {
    "tests.test_api": "API and access control",
    "tests.test_concurrency": "Concurrency and shared rate limiting",
    "tests.test_coverage": "Scheduling, maintenance and API edge cases",
    "tests.test_domain": "Booking rules and attendance",
    "tests.test_frontend": "Page hosting and session flows",
    "tests.test_operations": "Backups, certificates and startup",
    "tests.test_policy": "Policy and data protection",
}
JAVASCRIPT_AREA = "JavaScript client and page semantics"


@dataclass(frozen=True)
class Counts:
    passed: int
    failed: int
    skipped: int

    def display(self):
        return f"{self.passed} passed, {self.failed} failed, {self.skipped} skipped."


def python_counts_by_area(result, labels):
    failed = {getattr(test, "test_case", test).id() for test, _ in result.failures + result.errors}
    failed.update(test.id() for test in result.unexpectedSuccesses)
    skipped = {getattr(test, "test_case", test).id() for test, _ in result.skipped + result.expectedFailures}
    outcomes = {"passed": result.successes, "failed": failed, "skipped": skipped - failed}
    grouped = {label: Counter() for label in labels}

    for outcome, test_ids in outcomes.items():
        for test_id in test_ids:
            # A suite setup or teardown error wraps the test path in parentheses.
            name = test_id.split(" (", 1)[-1]
            module = next((label for label in labels if name.startswith(label + ".")), "")
            grouped.setdefault(module, Counter())[outcome] += 1

    return {
        PYTHON_AREAS.get(label, label or "Other Python tests"): [
            counts["passed"],
            counts["failed"],
            counts["skipped"],
        ]
        for label, counts in grouped.items()
        if counts
    }


def run_django_suite(labels):
    from django import setup
    from django.conf import settings
    from django.test.runner import DiscoverRunner

    setup()
    database = settings.DATABASES["default"]
    if database["ENGINE"] == "django.db.backends.postgresql":
        database.setdefault("TEST", {})["NAME"] = f"test_wm9qf4_{uuid4().hex}"

    class CountingResult(unittest.TextTestResult):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.successes = []

        def addSuccess(self, test):
            super().addSuccess(test)
            self.successes.append(test.id())

    class ReportingRunner(DiscoverRunner):
        def get_resultclass(self):
            return CountingResult

        def suite_result(self, suite, result, **kwargs):
            print(DJANGO_RESULT + json.dumps(python_counts_by_area(result, labels)), flush=True)
            return super().suite_result(suite, result, **kwargs)

    return int(bool(ReportingRunner(interactive=False, verbosity=1).run_tests(labels)))


def read_areas(output, django_suite):
    if django_suite:
        for line in reversed(output.splitlines()):
            if line.startswith(DJANGO_RESULT):
                areas = json.loads(line.removeprefix(DJANGO_RESULT))
                return {name: Counts(*counts) for name, counts in areas.items()}
        return {}

    tap_counts = {
        kind: int(number)
        for kind, number in re.findall(r"^# (pass|fail|skipped|todo) (\d+)$", output, re.MULTILINE)
    }
    if {"pass", "fail", "skipped"} <= tap_counts.keys():
        return {
            JAVASCRIPT_AREA: Counts(
                tap_counts["pass"], tap_counts["fail"], tap_counts["skipped"] + tap_counts.get("todo", 0)
            )
        }
    return {}


def run_suite(command, environment, django_suite=False):
    try:
        completed = subprocess.run(
            command,
            cwd=PROJECT,
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as error:
        print(f"Could not start the test process. {error}", flush=True)
        return {}, False

    areas = read_areas(completed.stdout, django_suite)
    succeeded = completed.returncode == 0 and bool(areas) and not any(counts.failed for counts in areas.values())
    if not succeeded:
        for line in completed.stdout.splitlines():
            if not line.startswith(DJANGO_RESULT):
                print(line)
    for name, counts in areas.items():
        print(f"\n{name}\n{counts.display()}", flush=True)
    if not areas:
        print("The test suite did not report results.", flush=True)
    return areas, succeeded


def main():
    tests = PROJECT / "tests"
    django_tests = sorted(tests.rglob("test_*.py"))
    javascript_tests = sorted(tests.rglob("*.test.mjs"))
    if not django_tests and not javascript_tests:
        print("No automated test files were found.")
        return 1

    local_python = PROJECT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    python = str(local_python) if local_python.is_file() else sys.executable
    print("WM9QF-4 automated tests", flush=True)

    results = []
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="wm9qf4-tests-") as data, ExitStack() as services:
        scratch = Path(data)
        python_report = scratch / "python-coverage.json"
        javascript_report = scratch / "javascript-coverage.lcov"
        environment = dict(
            os.environ,
            DJANGO_SETTINGS_MODULE="config.settings",
            CAMPUS_DATA_DIR=str(scratch / "app"),
            PYTHONUTF8="1",
            PYTHONDONTWRITEBYTECODE="1",
        )
        if django_tests:
            try:
                environment = services.enter_context(
                    local_test_environment(PROJECT / ".venv" / "test-services", scratch / "services", environment)
                )
            except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
                print(f"Could not start the test services. {error}", flush=True)
                results.append(({}, False))
            else:
                if environment.get("DATABASE_URL") and environment.get("REDIS_URL"):
                    print("Using PostgreSQL and Redis for concurrency tests.", flush=True)
                labels = [".".join(test.relative_to(PROJECT).with_suffix("").parts) for test in django_tests]
                command = [python, "-B", str(Path(__file__).resolve()), "--django-suite", python_report, *labels]
                results.append(run_suite(command, environment, django_suite=True))

        if javascript_tests:
            node = shutil.which("node")
            if node:
                coverage_flags = javascript_coverage_flags(node, javascript_report)
                command = [node, "--test", "--test-reporter=tap", *coverage_flags, *javascript_tests]
                results.append(run_suite(command, environment))
            else:
                print("Node.js is required to run the JavaScript tests.", flush=True)
                results.append(({}, False))

        print("\nCode coverage")
        if django_tests:
            show_python_coverage(python_report)
        if javascript_tests:
            show_javascript_coverage(javascript_report, PROJECT / "frontend" / "static")

    reported_counts = [counts for areas, _ in results for counts in areas.values()]
    total = Counts(
        passed=sum(counts.passed for counts in reported_counts),
        failed=sum(counts.failed for counts in reported_counts),
        skipped=sum(counts.skipped for counts in reported_counts),
    )
    incomplete = any(not succeeded for _, succeeded in results)
    print("\nTest summary")
    print(total.display())
    print(f"Completed in {time.monotonic() - started:.2f} seconds.")
    if incomplete:
        print("One or more test suites failed or could not complete.")
    elif total.skipped:
        print("All executed tests passed. Some tests were skipped.")
    else:
        print("All tests passed.")
    if total.skipped and not environment.get("DATABASE_URL"):
        print("PostgreSQL concurrency tests require DATABASE_URL.")
    if total.skipped and not environment.get("REDIS_URL"):
        print("The Redis concurrency test requires REDIS_URL.")
    return int(incomplete)


if __name__ == "__main__":
    if len(sys.argv) > 3 and sys.argv[1] == "--django-suite":
        report = Path(sys.argv[2])
        labels = sys.argv[3:]
        sys.exit(measure_python(lambda: run_django_suite(labels), PROJECT, report))
    sys.exit(main())
