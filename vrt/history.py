"""Same-feed, unadjusted multiples. Never substitute estimates for missing sessions."""

from datetime import date, timedelta
from functools import lru_cache
from math import isfinite
from statistics import median, quantiles

from .providers import session

MULTIPLES = ("peTTM", "pbMRQ", "psTTM", "pcfNcfTTM")


@lru_cache(128)
def sessions(start, end):
    d = date.fromisoformat(start)
    days = set()
    while d.isoformat() <= end:
        if d.weekday() < 5 and session(d.isoformat()) == d.isoformat():
            days.add(d.isoformat())
        d += timedelta(days=1)
    return days


def classify(row, key, limit):
    if not row:
        return "missing"
    if not row["trading"]:
        return "suspended"
    x = row.get(key)
    if x is None:
        return "missing"
    if not isfinite(x) or abs(x) > limit or not (row.get("close") or 0) > 0:
        return "invalid"
    if x <= 0:
        return "nonpositive"
    return "valid"


def summarize(records, quote, policy):
    result = dict(
        provider="baostock",
        usage="RELATIVE_EVIDENCE_ONLY",
        windows=[],
        excluded=[],
        formula="(less + ties / 2) / valid",
    )

    def reject(reason):
        return dict(result, reason=reason)

    if not records:
        return reject("无历史行情")
    last = records[0]
    end = last["period"]
    listed = last["listed"]
    if end != quote.get("period") or not last["trading"]:
        return reject("停牌或收盘日期不一致")
    if last["close"] != quote.get("price"):
        return reject("跨来源收盘价冲突")
    index = {r["period"]: r for r in records}
    if len(index) != len(records) or any(
        r["provider"] != "baostock"
        or r["listed"] != listed
        or not listed <= r["period"] <= end
        for r in records
    ):
        return reject("来源、上市日或日期异常")
    result.update(as_of=end, listed=listed)
    for years in [1, 3, 5, 10, None]:
        start = (
            listed
            if not years
            else str(int(end[:4]) - years) + end[4:].replace("-02-29", "-02-28")
        )
        label = str(years) + "Y" if years else "IPO"
        if start < listed or (not years and min(index) > listed):
            result["excluded"].append(
                dict(window=label, reason="上市时间不足或未覆盖上市首日")
            )
            continue
        expected = sessions(start, end)
        if not expected or end not in expected:
            return reject("日期非交易日")
        for k in MULTIPLES:
            counts = dict(nonpositive=0, missing=0, invalid=0, suspended=0)
            vals = {}
            for d in expected:
                kind = classify(index.get(d), k, policy["history_max_multiple"])
                if kind == "valid":
                    vals[d] = index[d][k]
                else:
                    counts[kind] += 1
            n = len(vals)
            row = dict(
                metric=k,
                window=label,
                n=n,
                expected=len(expected),
                coverage=n / len(expected),
                **{a: v / len(expected) for a, v in counts.items()},
            )
            if (
                end not in vals
                or n < max(3, policy["history_min_days"])
                or row["coverage"] < policy["history_coverage"]
            ):
                result["excluded"].append(
                    dict(
                        row,
                        reason="当日倍数无效"
                        if end not in vals
                        else "有效交易日或覆盖率不足",
                    )
                )
                continue
            x = vals[end]
            deciles = quantiles(vals.values(), n=10, method="inclusive")
            prior = [value for day, value in vals.items() if day < end]
            previous = quantiles(prior, n=10, method="inclusive")
            result["windows"].append(
                dict(
                    row,
                    start=min(vals),
                    end=end,
                    current=x,
                    prior_levels=[previous[i] for i in (1, 4, 7)],
                    percentile=sum(
                        1 if v < x else 0.5 if v == x else 0 for v in vals.values()
                    )
                    / n,
                    levels=[deciles[i] for i in (0, 1, 4, 7, 8)],
                )
            )
    return result if result["windows"] else reject("没有可用窗口")


def monthly(records, summary, policy):
    # Render only aggregates, never embed the underlying daily history.
    charts = {}
    for k in {r["metric"] for r in summary["windows"]}:
        buckets = {}
        for r in records:
            month = r["period"][:7]
            bucket = buckets.setdefault(month, [])
            if classify(r, k, policy["history_max_multiple"]) == "valid":
                bucket.append(r[k])
        charts[k] = [
            dict(period=m, label=m, value=median(v) if len(v) >= 5 else None)
            for m, v in sorted(buckets.items())
        ]
    return charts
