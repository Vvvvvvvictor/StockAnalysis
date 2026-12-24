"""Isolate BaoStock's process-global socket and enforce timeout in caller."""

import contextlib
import json
import sys

import baostock as bs


def results(query):
    while query.error_code == "0" and query.next():
        yield dict(zip(query.fields, query.get_row_data(), strict=True))
    if query.error_code != "0":
        raise ValueError(query.error_msg)


def fetch(code, start, end):
    if bs.login().error_code != "0":
        raise ValueError("BaoStock login")
    try:
        (info,) = results(bs.query_stock_basic(code=code))
        if info["code"] != code or info["status"] != "1" or info["type"] != "1":
            raise ValueError("inactive security")
        fields = "date,code,close,peTTM,pbMRQ,psTTM,pcfNcfTTM,tradestatus,adjustflag"
        out = []
        for a in results(
            bs.query_history_k_data_plus(
                code,
                fields,
                start_date=start,
                end_date=end,
                frequency="d",
                adjustflag="3",
            )
        ):
            d = a["date"]
            if (
                a["code"] != code
                or a["adjustflag"] != "3"
                or not max(start, info["ipoDate"]) <= d <= end
                or (out and d <= out[-1]["period"])
            ):
                raise ValueError("invalid BaoStock series")
            out.append(
                dict(
                    period=d,
                    published=d,
                    listed=info["ipoDate"],
                    trading=a["tradestatus"] == "1",
                    **{
                        k: float(a[k]) if a[k] else None for k in fields.split(",")[2:7]
                    },
                )
            )
        if not out or out[-1]["period"] != end:
            raise ValueError("incomplete BaoStock series")
        return out[::-1]
    finally:
        bs.logout()


if __name__ == "__main__":
    with contextlib.redirect_stdout(sys.stderr):
        items = fetch(*sys.argv[1:])
    print(json.dumps(items, allow_nan=False))
