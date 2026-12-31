from datetime import datetime

import pytest
import yaml

from vrt.pages import publish_decision
from vrt.store import ROOT

workflow = yaml.load(
    (ROOT / ".github/workflows/update_daily.yml").read_text(), Loader=yaml.BaseLoader
)
cron = workflow["on"]["schedule"][0]["cron"]


@pytest.mark.parametrize(
    "start, day, publish",
    [
        ("2026-12-25T09:35:00Z", "2026-12-25", True),
        ("2026-12-25T16:47:57Z", "2026-12-25", True),
        ("2026-12-26T09:35:00Z", "2026-12-26", False),
        ("2026-12-27T16:47:57Z", "2026-12-27", False),
        ("2026-10-01T16:47:57Z", "2026-10-01", False),
    ],
)
def test_daily_pages(start, day, publish):
    allowed, reason = publish_decision(datetime.fromisoformat(start), cron)
    assert allowed is publish
    assert day in reason


def test_manual_pages():
    assert publish_decision(datetime.fromisoformat("2026-12-26T10:00:00Z"), "")[0]


def test_ubuntu_only_deployment_chain():
    workflows = ROOT / ".github/workflows"
    jobs = workflow["jobs"]
    assert jobs["deploy"]["needs"] == "build"
    assert set(jobs) == {"build", "deploy"}
    assert jobs["build"]["permissions"]["actions"] == "read"
    ci = yaml.load((workflows / "ci.yml").read_text(), Loader=yaml.BaseLoader)
    assert set(ci["on"]) == {"push", "pull_request"}
    assert set(ci["jobs"]) == {"core"}
    core = ci["jobs"]["core"]
    assert core["runs-on"] == "ubuntu-latest"
    mac = yaml.load((workflows / "macos.yml").read_text(), Loader=yaml.BaseLoader)
    assert set(mac["on"]) == {"workflow_dispatch"}
    compatibility = mac["jobs"]["compatibility"]
    assert compatibility["runs-on"] == "macos-latest"
    assert core["steps"][-1]["uses"] == compatibility["steps"][-1]["uses"]
    for job in (core, *jobs.values()):
        assert "continue-on-error" not in job
        assert all("continue-on-error" not in step for step in job.get("steps", []))
    steps = jobs["build"]["steps"]
    gate = next(i for i, step in enumerate(steps) if step.get("id") == "checks")
    assert "scripts/gate.py" in steps[gate]["run"]
    assert "scripts/check_site.py" in steps[gate]["run"]
    assert "playwright install" in steps[gate]["run"]
    assert "scripts/check_push_ci.sh" in str(
        steps[: next(i for i, step in enumerate(steps) if step.get("id") == "restored")]
    )
    assert "--no-dev --group pages" in str(steps)
    for token in ("pytest", ".github/actions/test", "tests/", "uv run "):
        assert token not in str(jobs)
    assert steps[-1]["uses"].startswith("actions/upload-pages-artifact@")
