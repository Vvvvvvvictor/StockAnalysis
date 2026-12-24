import re
import time
from collections import Counter
from datetime import date, datetime, timedelta
from functools import lru_cache
from statistics import median

import requests
import yaml

from .filings import normalize
from .store import CN, ROOT, dump, now, rows, save

PRICE = "daily_prices"
FIELDS = {
    "balance_details": "GOODWILL MINORITY_EQUITY TOTAL_PARENT_EQUITY TOTAL_CURRENT_ASSETS TOTAL_CURRENT_LIAB SHORT_LOAN LONG_LOAN BOND_PAYABLE LEASE_LIAB NONCURRENT_LIAB_1YEAR",
    "income_details": "NETPROFIT MINORITY_INTEREST FE_INTEREST_EXPENSE FE_INTEREST_INCOME RESEARCH_EXPENSE",
    "cash_details": "END_CCE BEGIN_CCE RECEIVE_LOAN_CASH PAY_DEBT_CASH SUBSIDIARY_PAY_DIVIDEND RECEIVE_INVEST_INCOME",
    "financial_ratios": "EPSJB EPSKCJB BPS TOTALOPERATEREVE MLR PARENTNETPROFIT KCFJCXSYJLR ROEJQ ZZCJLL XSJLL XSMLL LD ZCFZL TOTAL_SHARE INTEREST_COVERAGE_RATIO NON_PERFORMING_LOAN",
    "balance_sheets": "TOTAL_ASSETS TOTAL_LIABILITIES TOTAL_EQUITY MONETARYFUNDS ACCOUNTS_RECE INVENTORY",
    "income_statements": "INDUSTRY_CODE INDUSTRY_NAME TOTAL_OPERATE_INCOME OPERATE_PROFIT PARENT_NETPROFIT DEDUCT_PARENT_NETPROFIT TOTAL_PROFIT INCOME_TAX",
    "cash_flow_statements": "NETCASH_OPERATE NETCASH_FINANCE NETCASH_INVEST CONSTRUCT_LONG_ASSET",
    "dividends": "PRETAX_BONUS_RMB EX_DIVIDEND_DATE TOTAL_SHARES ASSIGN_PROGRESS",
    "macro_data": "EMM00166466 EMM00166469",
}


@lru_cache
def session(day: str, closed: bool = True) -> str:
    import exchange_calendars as xc

    cal = xc.get_calendar("XSHG")
    d = date.fromisoformat(day)
    if not closed:
        d -= timedelta(days=1)
    if d > cal.last_session.date():
        extensions = yaml.safe_load((ROOT / "config/xshg.yaml").read_text())
        while d > cal.last_session.date():
            if d.year not in extensions:
                raise ValueError("XSHG calendar expired")
            if d.weekday() < 5 and not any(
                start <= d.month * 100 + d.day <= end
                for start, end in extensions[d.year]
            ):
                return d.isoformat()
            d -= timedelta(days=1)
    return str(
        cal.date_to_session(
            min(d, cal.last_session.date()).isoformat(), direction="previous"
        ).date()
    )


def freshness(k, r, at, policy):
    if not r:
        return "MISSING"
    d = date.fromisoformat(at[:10])
    if k == "annual_filings":
        return (
            "FRESH"
            if (d - date.fromisoformat(r["period"])).days <= policy["annual_days"]
            else "STALE"
        )
    if k == PRICE:
        expected = session(at[:10], datetime.fromisoformat(at).hour >= 15)
        return "FRESH" if r["period"] >= expected else "STALE"
    annual = r["period"].endswith("12-31")
    age = (d - date.fromisoformat(r["published"])).days
    limit = policy.get(k, policy["annual_days"] if annual else policy["quarter_days"])
    if k not in policy and r["period"].endswith("09-30"):
        limit = policy["q3_days"]
    if (
        k in FIELDS
        and k not in policy
        and (d - date.fromisoformat(r["period"])).days
        > (215 if r["period"].endswith("09-30") else 180)
    ):
        return "STALE"
    return "FRESH" if age <= limit else "STALE"


def number(v):
    return float(v) if v not in ("", "-", None) else None


class MissingData(ValueError):
    pass


class Provider:
    def __init__(self, cfg):
        self.cfg = cfg
        self.http = requests.Session()
        self.fail = Counter()
        self.last = 0
        self.macro = None

    def get(self, url, **params):
        for i in range(self.cfg["retries"] + 1):
            time.sleep(max(0, self.last + self.cfg["interval"] - time.monotonic()))
            self.last = time.monotonic()
            try:
                r = self.http.get(url, params=params, timeout=self.cfg["timeout"])
                r.raise_for_status()
                return r
            except requests.RequestException as e:
                if i == self.cfg["retries"] or (
                    e.response is not None and e.response.status_code < 500
                ):
                    raise
                time.sleep(2**i)

    def fetch(self, p, k, s, old, full) -> list:
        ex, code = s.split(":")
        sh = ex == "SSE"
        if k == "annual_filings" and p == "reviewed":
            items = [normalize(f) for f in self.cfg["filings"].get(s, [])]
            if len({f["period"] for f in items}) != len(items):
                raise ValueError("duplicate annual filing")
            return sorted(items, key=lambda f: f["period"], reverse=True)
        url = self.cfg["providers"][p]
        if k == PRICE and p in ("tencent", "eastmoney"):
            if p == "tencent":
                # ValuationRadar data_fetch.fetch_spot, A-share fields only.
                raw = (
                    self.get(url + ("sh" if sh else "sz") + code)
                    .content.decode("gbk")
                    .split('"')[1]
                    .split("~")
                )
                if raw[2] != code:
                    raise ValueError("symbol")
                t = datetime.strptime(raw[30], "%Y%m%d%H%M%S").replace(tzinfo=CN)
                data = dict(
                    price=float(raw[3]),
                    change_pct=number(raw[32]),
                    pe_ttm=number(raw[39]),
                    pb=number(raw[46]),
                    shares=number(raw[73]) if len(raw) > 73 else None,
                )
            else:
                a = self.get(
                    url, secid=f"{int(sh)}.{code}", fields="f43,f57,f86,f60,f59"
                ).json()["data"]
                if a["f57"] != code:
                    raise ValueError("symbol")
                t = datetime.fromtimestamp(a["f86"], CN)
                data = dict(
                    price=a["f43"] / 10 ** a["f59"],
                    change_pct=(a["f43"] / a["f60"] - 1) * 100,
                    pe_ttm=None,
                    pb=None,
                    shares=None,
                )
            if data["price"] <= 0 or t.hour < 15:
                raise ValueError("no closing quote")
            return [
                dict(
                    data,
                    period=str(t.date()),
                    published=str(t.date()),
                    time=t.isoformat(),
                    currency="CNY",
                    unit="元/股",
                )
            ]
        if k == "announcements" and p == "notices":
            raw = self.get(
                url, stock_list=code, page_size=20, page_index=1, ann_type="A"
            ).json()["data"]["list"]
            groups = {}
            for a in raw:
                if not any(
                    c["stock_code"] == code for c in a["codes"]
                ) or not re.fullmatch("AN[0-9]+", a["art_code"]):
                    raise ValueError("identity")
                day = a["display_time"][:10]
                groups.setdefault(day, []).append(
                    dict(
                        title=a["title"],
                        url=f"https://data.eastmoney.com/notices/detail/{code}/{a['art_code']}.html",
                    )
                )
            return [
                dict(period=d, published=d, events=groups[d])
                for d in sorted(groups, reverse=True)
            ]
        if k == "earnings_forecasts" and p == "reports":
            end = date.fromisoformat(now()[:10])
            raw = self.get(
                url,
                pageSize=25,
                pageNo=1,
                code=code,
                beginTime=str(end - timedelta(days=180)),
                endTime=str(end),
                qType=0,
            ).json()["data"]
            groups = {}
            for a in raw:
                if a["stockCode"] != code:
                    raise ValueError("identity")
                day = a["publishDate"][:10]
                if a.get("predictNextYearEps"):
                    groups.setdefault(day, []).append(
                        dict(
                            org=a["orgName"],
                            id=a["infoCode"],
                            next_eps=number(a["predictNextYearEps"]),
                            current_eps=number(a.get("predictThisYearEps")),
                        )
                    )
            return [
                dict(
                    period=d,
                    published=d,
                    forecasts=groups[d],
                    unit="CNY/share",
                    scope="individual analyst",
                )
                for d in sorted(groups, reverse=True)
            ]
        if k == "industry_metrics" and p == "datacenter":
            income = self.income
            industry = income["INDUSTRY_CODE"]
            date_key = income["period"]
            if not industry or not str(industry).isdigit():
                raise ValueError("industry")
            result = self.get(
                url,
                reportName=self.cfg["reports"]["income_statements"],
                columns="SECURITY_CODE,NOTICE_DATE,REPORT_DATE,INDUSTRY_CODE,TOI_RATIO,PARENT_NETPROFIT_RATIO",
                pageSize=500,
                sortColumns="SECURITY_CODE",
                sortTypes=-1,
                filter=f"""(INDUSTRY_CODE="{industry}")(REPORT_DATE='{date_key}')""",
            ).json()["result"]
            peers = result["data"]
            if (
                not peers
                or result["pages"] != 1
                or any(
                    a["REPORT_DATE"][:10] != date_key
                    or str(a["INDUSTRY_CODE"]) != str(industry)
                    for a in peers
                )
            ):
                raise ValueError("incomplete industry")
            vals = {
                key: [a[key] for a in peers if a[key] is not None]
                for key in ["TOI_RATIO", "PARENT_NETPROFIT_RATIO"]
            }
            return [
                dict(
                    period=date_key,
                    published=max(a["NOTICE_DATE"][:10] for a in peers),
                    industry=income["INDUSTRY_NAME"],
                    unit="%",
                    sample=len(peers),
                    median_yoy={
                        key: median(v) if v else None for key, v in vals.items()
                    },
                )
            ]
        if p != "datacenter" or k not in FIELDS:
            raise NotImplementedError
        macro = k == "macro_data"
        if macro and self.macro:
            return self.macro
        key = "SOLAR_DATE" if macro else "REPORT_DATE"
        report = self.cfg["reports"][k]
        detailed = isinstance(report, dict)
        if detailed:
            kind = self.cfg["types"][s]
            if kind in ("insurance", "etf"):
                raise NotImplementedError
            report = report["bank" if kind == "bank" else "general"]
        params = dict(
            reportName=report,
            columns="ALL",
            sortColumns=key,
            sortTypes=-1,
            pageSize=1 if macro else 40,
        )
        if not macro:
            params["filter"] = f'(SECURITY_CODE="{code}")'
        if detailed:
            secucode = code + (".SH" if sh else ".SZ")
            params["filter"] = f'(SECUCODE="{secucode}")'
        if old and not full and not macro:
            params["pageSize"] = 2
        response = self.get(url, **params).json()
        if not response.get("result"):
            if response.get("message") == "返回数据为空":
                raise MissingData
            raise ValueError("invalid report response")
        raw = response["result"]["data"]
        out = []
        for a in raw:
            if not macro and (
                a["SECUCODE"] != code + (".SH" if sh else ".SZ")
                or a.get("CURRENCY", "CNY") != "CNY"
            ):
                raise ValueError("identity")
            values = {f: a.get(f) for f in FIELDS[k].split()}
            if detailed:
                if a["CURRENCY"] != "CNY" or (self.cfg["types"][s] == "bank") != (
                    a["ORG_TYPE"] == "银行"
                ):
                    raise ValueError("report scope mismatch")
                if not any(v is not None for v in values.values()) and out:
                    continue
            if not any(isinstance(v, (float, int)) for v in values.values()):
                raise ValueError("empty")
            period = a[key][:10]
            published = (
                period
                if macro
                else (a.get("NOTICE_DATE") or a["PLAN_NOTICE_DATE"])[:10]
            )
            out.append(
                dict(
                    values,
                    period=period,
                    published=published,
                    currency="CNY",
                    scope="market"
                    if macro
                    else "issuer"
                    if k == "dividends"
                    else "consolidated",
                    unit="元" if detailed else "%" if macro else "CNY / 股 / %",
                    updated=a.get("UPDATE_DATE"),
                    **({"report": report} if detailed else {}),
                )
            )
        if macro:
            self.macro = out
        return out

    def update(self, db, s, k, full=False):
        at = now()
        old = rows(db, s, k, at)
        if k == "industry_metrics":
            self.income = next(iter(rows(db, s, "income_statements", at)), {})
        last = db.execute(
            "select * from attempts where symbol=? and dataset=? order by at desc limit 1",
            (s, k),
        ).fetchone()
        success = last["success_at"] if last else None
        if (
            not full
            and k != "annual_filings"
            and last
            and last["status"] == "SUCCESS"
            and (
                datetime.fromisoformat(at) - datetime.fromisoformat(success)
            ).total_seconds()
            < self.cfg["cache_seconds"]
        ):
            return "SKIPPED"
        errors = []
        start = time.monotonic()
        status = "NOT_SUPPORTED"
        source = None
        providers = self.cfg["datasets"][k] if s.startswith(("SZSE:", "SSE:")) else []
        for p in providers:
            source = p
            if self.fail[p] >= self.cfg["breaker"]:
                errors.append(p + " circuit open")
                status = "FAILED"
                continue
            try:
                items = self.fetch(p, k, s, old, full)
                dump(items)
                if not items:
                    raise MissingData
                if old and items[0]["period"] < old[0]["period"]:
                    raise ValueError("regression")
                for r in items:
                    if (
                        not date.fromisoformat(r["period"])
                        <= date.fromisoformat(r["published"])
                        <= date.fromisoformat(at[:10])
                    ):
                        raise ValueError("date")
                status = "SUCCESS"
                success = at
                self.fail[p] = 0
                break
            except (
                requests.RequestException,
                ValueError,
                KeyError,
                TypeError,
                IndexError,
                ArithmeticError,
                NotImplementedError,
            ) as e:
                status = (
                    "MISSING"
                    if isinstance(e, MissingData)
                    else "FAILED"
                    if isinstance(e, requests.RequestException)
                    else "NOT_SUPPORTED"
                    if isinstance(e, NotImplementedError)
                    else "INVALID"
                )
                errors.append(p + " " + type(e).__name__)
                if isinstance(e, requests.RequestException):
                    self.fail[p] += 1
        with db:
            if status == "SUCCESS":
                save(db, s, k, p, items, at)
            db.execute(
                "insert into attempts values(?,?,?,?,?,?,?,?)",
                (
                    s,
                    k,
                    at,
                    source,
                    status,
                    ", ".join(errors),
                    round(1000 * (time.monotonic() - start)),
                    success,
                ),
            )
        return status


def quality(db, s, k, at, policy):
    data = rows(db, s, k, at)
    a = db.execute(
        "select * from attempts where symbol=? and dataset=? and at<=? order by at desc limit 1",
        (s, k, at),
    ).fetchone()
    info = dict(a) if a else {"dataset": k, "symbol": s}
    stats = db.execute(
        "select count(*),avg(status='SUCCESS') from attempts where symbol=? and dataset=? and at<=? and status!='NOT_SUPPORTED'",
        (s, k, at),
    ).fetchone()
    info.update(attempts=stats[0], success_rate=stats[1])
    r = data[0] if data else {}
    fresh = freshness(k, r, at, policy)
    return dict(
        info,
        status=fresh if not a or a["status"] == "SUCCESS" else a["status"],
        freshness=fresh,
        period=r.get("period"),
        published=r.get("published"),
        retained=bool(data and a and a["status"] != "SUCCESS"),
    )
