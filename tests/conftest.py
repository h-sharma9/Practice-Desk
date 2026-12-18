"""Every run owns a fresh private data directory, never the interactive demo."""

import json
import os
import tempfile
from pathlib import Path

import pytest

WORK = Path("work")
WORK.mkdir(exist_ok=True)
os.environ["DESK_DATA"] = tempfile.mkdtemp(prefix="checks-", dir=WORK)
records = []
observations = {}


@pytest.fixture
def record(request):
    def save(example, expected, actual):
        observations[request.node.nodeid] = dict(input=example, expected=expected, actual=actual)

    return save


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    rep = outcome.get_result()
    if rep.when == "call" or (rep.when == "setup" and not rep.passed):
        data = observations.get(
            item.nodeid, dict(input=item.name, expected=item.function.__doc__, actual=rep.outcome)
        )
        records.append(
            dict(
                check=item.name,
                **data,
                status="BLOCKED" if rep.skipped else "PASS" if rep.passed else "FAIL",
                failure_note="" if rep.passed else str(rep.longrepr)[-1400:],
            )
        )
        latest = WORK / "latest.json"
        latest.write_text(json.dumps(records, indent=2, ensure_ascii=False))
        latest.chmod(0o600)
