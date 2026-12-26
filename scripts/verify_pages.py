"""Bounded read-only verification of the exact published revision."""

import hashlib
import json
import re
import sys
import time
from urllib.error import HTTPError
from urllib.request import urlopen


def check(html, expected):
    rows = re.findall(r'<tr data-watch="[01]" data-symbol="([^"]+)"', html)
    if len(rows) != len(expected) or set(rows) != set(expected):
        raise ValueError("home pool mismatch")


if __name__ == "__main__":
    url = sys.argv[1].rstrip("/")
    meta = json.loads(sys.argv[2])
    for attempt in range(5):
        try:
            with urlopen(url + "/index.html", timeout=12) as r:
                body = r.read()
            check(body.decode(), meta["pool"])
            if hashlib.sha256(body).hexdigest() != meta["sha"]:
                raise ValueError("old homepage")
            for s in meta["kept"] + meta["removed"]:
                try:
                    with urlopen(
                        url + "/stocks/" + s.replace(":", "-") + "/", timeout=12
                    ) as r:
                        if s in meta["removed"] or s not in r.read().decode():
                            raise ValueError("incorrect deployed page")
                except HTTPError as exc:
                    if s not in meta["removed"] or exc.code != 404:
                        raise
            print("Verified deployed pool", len(meta["pool"]))
            break
        except (OSError, ValueError):
            if attempt == 4:
                raise
            time.sleep(15)
