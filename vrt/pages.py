"""Calendar gate for the daily UTC Pages schedule."""

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

from vrt.providers import session
from vrt.store import CN


def publish_decision(start, schedule):
    if not schedule:
        return True, "手动触发，跳过交易日判断"

    # GitHub can start the daily run after midnight in Shanghai.
    minute, hour, *_ = schedule.split()
    slot = start.astimezone(UTC).replace(
        hour=int(hour), minute=int(minute), second=0, microsecond=0
    )
    if slot > start:
        slot -= timedelta(days=1)
    day = slot.astimezone(CN).date().isoformat()
    trading = session(day) == day
    return trading, f"计划交易日期 {day}，{'交易日' if trading else '休市，跳过发布'}"


if __name__ == "__main__":
    start = datetime.now(CN)
    publish, reason = publish_decision(start, os.environ["SCHEDULE"])
    message = f"上海时间 {start:%Y-%m-%d %H:%M} · {reason}"
    print(message)
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as summary:
        print(message, file=summary)
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as output:
        print(f"publish={str(publish).lower()}", file=output)
