"""Collect and display coverage for the application's Python and JavaScript code."""

import json
import subprocess
from collections import Counter


PYTHON_SOURCE = ("booking", "config", "frontend", "scripts")


def measure_python(run_tests, project, report):
    try:
        from coverage import Coverage
    except ModuleNotFoundError as error:
        if error.name != "coverage":
            raise
        return run_tests()

    measurement = Coverage(
        branch=True,
        config_file=False,
        data_file=None,
        source_dirs=[str(project / directory) for directory in PYTHON_SOURCE],
        omit=["*/migrations/*"],
    )
    with measurement.collect():
        result = run_tests()
    if measurement.get_data().measured_files():
        measurement.json_report(outfile=report)
    return result


def javascript_coverage_flags(node, report):
    try:
        help_output = subprocess.run(
            [node, "--help"],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        ).stdout
    except OSError:
        return []
    if "--test-coverage-include" not in help_output:
        return []
    return [
        "--experimental-test-coverage",
        "--test-coverage-include=frontend/static/**/*.js",
        "--test-coverage-include=frontend/static/**/*.mjs",
        "--test-reporter-destination=stdout",
        "--test-reporter=lcov",
        f"--test-reporter-destination={report}",
    ]


def show_rate(label, covered, total):
    value = f"{covered / total:.2%} ({covered}/{total})" if total else "Unavailable"
    print(f"{label} - {value}")


def show_python_coverage(report):
    if not report.is_file():
        print("Python coverage unavailable. Coverage.py is listed in requirements-dev.txt.")
        return

    totals = json.loads(report.read_text(encoding="utf-8"))["totals"]
    print(f"Python source - {', '.join(PYTHON_SOURCE)} (excluding migrations)")
    show_rate("Python statement coverage", totals["covered_lines"], totals["num_statements"])
    show_rate("Python branch coverage", totals["covered_branches"], totals["num_branches"])


def show_javascript_coverage(report, source):
    totals = Counter()
    if report.is_file():
        for line in report.read_text(encoding="utf-8").splitlines():
            record, _, value = line.partition(":")
            if record == "SF":
                totals["files"] += 1
            elif record in {"LH", "LF"}:
                totals[record] += int(value)

    total_files = sum(path.suffix in {".js", ".mjs"} for path in source.rglob("*") if path.is_file())
    show_rate("JavaScript line coverage (loaded files)", totals["LH"], totals["LF"])
    print(f"Frontend JavaScript files in the coverage report - {totals['files']}/{total_files}")
