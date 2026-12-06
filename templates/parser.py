"""Record pytest outcomes by node ID, including setup and teardown failures."""

import json
import os
from pathlib import Path

outcomes = {}


def pytest_runtest_logreport(report):
    if report.failed:
        outcomes[report.nodeid] = "FAILED"
    elif report.nodeid not in outcomes and (report.when == "call" or report.skipped):
        outcomes[report.nodeid] = report.outcome.upper()


def pytest_sessionfinish(session, exitstatus):
    Path(os.environ["FACTORY_TEST_RESULTS"]).write_text(json.dumps(outcomes, sort_keys=True))
