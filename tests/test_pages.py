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
