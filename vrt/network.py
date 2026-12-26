"""One serialized transport per upstream across clients and local CLI runs."""

import fcntl
import json
import os
import random
import subprocess
import tempfile
import time
from collections import Counter
from datetime import timezone
from email.utils import parsedate_to_datetime
from math import ceil
from pathlib import Path
from threading import Lock

import requests


def group(source):
    return (
        source if source in ("baostock", "tencent", "reviewed", "sina") else "eastmoney"
    )


class CircuitOpen(requests.RequestException):
    pass


def retry_after(value):
    try:
        return max(0, float(value))
    except ValueError:
        try:
            return max(
                0,
                parsedate_to_datetime(value).astimezone(timezone.utc).timestamp()
                - time.time(),
            )
        except (ValueError, TypeError, OverflowError):
            return 0


class Transport:
    def __init__(self, name, cfg, counts):
        self.name = name
        self.policy = cfg["parallel_fetch"]["groups"][name]
        if self.policy["max_concurrency"] != 1:
            raise ValueError("only serialized upstream requests supported")
        self.counts = counts
        self.stats = Counter(
            retries=0,
            limit_seconds=0,
            retry_seconds=0,
            timeouts=0,
            http_429=0,
            circuit_skips=0,
            fallbacks=0,
            **({"bao_attempts": 0} if name == "baostock" else {"http_requests": 0}),
        )
        self.times = []
        self.lock = Lock()
        self.session = requests.Session()
        root = Path(tempfile.gettempdir()) / f"vrt-{os.getuid()}"
        root.mkdir(mode=0o700, exist_ok=True)
        if root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077:
            raise PermissionError(root)
        self.path = root / name

    def report(self):
        times = sorted(self.times)
        return dict(
            self.stats,
            network_seconds=round(sum(times), 4),
            **{
                k: round(times[ceil(q * len(times)) - 1], 4) if times else 0
                for k, q in (("p50", 0.5), ("p95", 0.95), ("max", 1))
            },
        )

    def call(self, fn, budget=None):
        policy = self.policy
        breaker = policy["circuit_breaker"]
        bao = self.name == "baostock"
        key = "bao_attempts" if bao else "http_requests"
        for i in range(policy["retries"] + 1):
            start = time.monotonic()
            with self.lock, self.path.open("a+") as f:
                fcntl.flock(f, fcntl.LOCK_EX)
                f.seek(0)
                state = json.loads(f.read() or "{}")
                if state.get("until", 0) > time.time():
                    self.stats["circuit_skips"] += 1
                    raise CircuitOpen
                if budget is not None and self.counts[key] >= budget:
                    raise requests.ConnectionError("budget exhausted")
                delay = max(0, state.get("next", 0) - time.time())
                if delay:
                    time.sleep(delay)
                self.stats["limit_seconds"] += time.monotonic() - start
                self.counts[key] += 1
                self.stats[key] += 1
                if i:
                    self.counts["bao_retries" if bao else "http_retries"] += 1
                    self.stats["retries"] += 1
                state["next"] = time.time() + policy["interval"]
                t = time.monotonic()
                wait = 0
                try:
                    result = fn(policy["timeout"])
                    if not bao:
                        self.stats["headers_seconds"] += result.elapsed.total_seconds()
                        self.stats["body_seconds"] += max(
                            0, time.monotonic() - t - result.elapsed.total_seconds()
                        )
                        result.raise_for_status()
                    state["fail"] = 0
                    return result
                except (requests.RequestException, subprocess.SubprocessError) as exc:
                    res = getattr(exc, "response", None)
                    status = res.status_code if res is not None else 0
                    if status == 429:
                        self.stats["http_429"] += 1
                        wait = retry_after(res.headers.get("Retry-After", ""))
                    elif status and status < 500 and status != 408:
                        raise
                    elif isinstance(
                        exc,
                        (requests.exceptions.SSLError, requests.exceptions.InvalidURL),
                    ):
                        raise
                    if isinstance(exc, (requests.Timeout, subprocess.TimeoutExpired)):
                        self.stats["timeouts"] += 1
                    self.stats[type(exc).__name__] += 1
                    if "NameResolutionError" in str(exc):
                        self.stats["dns_errors"] += 1
                    state["fail"] = state.get("fail", 0) + 1
                    if (
                        state["fail"] >= breaker["threshold"]
                        or wait > 30
                        or (status == 429 and i == policy["retries"])
                    ):
                        state.update(
                            fail=0, until=time.time() + max(wait, breaker["cooldown"])
                        )
                    if i == policy["retries"] or state.get("until", 0) > time.time():
                        raise
                    wait = max(wait, min(15, 2**i + random.random() / 2))
                    state["next"] = max(state["next"], time.time() + wait)
                finally:
                    self.times.append(time.monotonic() - t)
                    f.seek(0)
                    f.truncate()
                    json.dump(state, f)
            t = time.monotonic()
            time.sleep(wait)
            self.stats["retry_seconds"] += time.monotonic() - t
