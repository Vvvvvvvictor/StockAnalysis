import importlib.util
import json
import re
import subprocess
import sys
import time
from collections import Counter
from datetime import date, datetime, timedelta
from functools import lru_cache
from statistics import median

import requests
import yaml

from . import sina
from .completeness import BANK_FIELDS, CORE, missing, requirements, window
from .filings import normalize
from .network import CircuitOpen, Transport, group
from .store import CN, ROOT, dump, now, rows, save, timed

PRICE = "daily_prices"
FIELDS = {
    "balance_details": "FIXED_ASSET DEVELOP_EXPENSE OTHER_EQUITY_TOOL DIVIDEND_PAYABLE GOODWILL MINORITY_EQUITY TOTAL_PARENT_EQUITY TOTAL_CURRENT_ASSETS TOTAL_CURRENT_LIAB SHORT_LOAN LONG_LOAN BOND_PAYABLE LEASE_LIAB NONCURRENT_LIAB_1YEAR NOTE_RECE NOTE_ACCOUNTS_RECE PREPAYMENT CONTRACT_LIAB ACCOUNTS_PAYABLE OTHER_PAYABLE TOTAL_OTHER_PAYABLE TRADE_FINASSET LONG_EQUITY_INVEST USERIGHT_ASSET PREFERRED_SHARES PERPETUAL_BOND SHARE_CAPITAL LOAN_ADVANCE",
    "income_details": "NETPROFIT MINORITY_INTEREST FE_INTEREST_EXPENSE FE_INTEREST_INCOME RESEARCH_EXPENSE OPERATE_COST SALE_EXPENSE MANAGE_EXPENSE FINANCE_EXPENSE OPERATE_TAX_ADD CREDIT_IMPAIRMENT_INCOME ASSET_IMPAIRMENT_INCOME CREDIT_IMPAIRMENT_LOSS ASSET_IMPAIRMENT_LOSS INVEST_INCOME INVEST_JOINT_INCOME FAIRVALUE_CHANGE_INCOME ASSET_DISPOSAL_INCOME OTHER_INCOME NONBUSINESS_INCOME NONBUSINESS_EXPENSE",
    "cash_details": "FA_IR_DEPR IA_AMORTIZE LPE_AMORTIZE USERIGHT_ASSET_AMORTIZE PAY_STAFF_CASH END_CCE BEGIN_CCE RECEIVE_LOAN_CASH PAY_DEBT_CASH SUBSIDIARY_PAY_DIVIDEND RECEIVE_INVEST_INCOME SALES_SERVICES BUY_SERVICES PAY_ALL_TAX RECEIVE_OTHER_OPERATE PAY_OTHER_OPERATE RECEIVE_TAX_REFUND ASSET_IMPAIRMENT INVENTORY_REDUCE OPERATE_RECE_REDUCE OPERATE_PAYABLE_ADD INVEST_LOSS FAIRVALUE_CHANGE_LOSS DISPOSAL_LONGASSET_LOSS DT_ASSET_REDUCE DT_LIAB_ADD OTHER ASSIGN_DIVIDEND_PORFIT PAY_OTHER_FINANCE RATE_CHANGE_EFFECT CCE_ADD",
    "financial_ratios": "ROIC EPSJB EPSKCJB BPS TOTALOPERATEREVE MLR PARENTNETPROFIT KCFJCXSYJLR ROEJQ ZZCJLL XSJLL XSMLL LD ZCFZL TOTAL_SHARE INTEREST_COVERAGE_RATIO NON_PERFORMING_LOAN",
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


STATEMENTS = set(FIELDS) - {"dividends", "macro_data"}


def due(day):
    y = int(day[:4])
    md = day[5:10]
    if md > "10-31":
        return f"{y}-09-30"
    if md > "08-31":
        return f"{y}-06-30"
    if md > "04-30":
        return f"{y}-03-31"
    return f"{y - 1}-09-30"


def event(title):
    if "业绩快报" in title:
        return "FLASH", None
    if "业绩预告" in title:
        return "GUIDANCE", None
    match = re.search(r"(20[0-9]{2})年(度|半年度|第?一季度|第?三季度)报告", title)
    if not match or any(
        x in title for x in ["预约", "提示", "审议", "意见", "英文", "披露时间", "延期"]
    ):
        return "OTHER", None
    suffix = {"度": "12-31", "半年度": "06-30", "一季度": "03-31", "三季度": "09-30"}[
        match[2].lstrip("第")
    ]
    return ("REVISION" if re.search("更正|修订|更新|补充", title) else "FORMAL"), match[
        1
    ] + "-" + suffix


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
    if k in STATEMENTS or k == "quarterly_filings":
        return "FRESH" if due(at) <= r["period"] <= at[:10] else "STALE"
    if k in (PRICE, "historical_valuation"):
        expected = session(at[:10], datetime.fromisoformat(at).hour >= 15)
        return "FRESH" if r["period"] == expected else "STALE"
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


def critical(k, kind, period):
    if kind == "bank":
        return requirements(k, kind, period)[0]
    return CORE[k].split()


def statement_fields(k, kind):
    fields = FIELDS[k].split()
    if kind == "bank":
        fields.extend(BANK_FIELDS.get(k, "").split())
    return fields


class Provider:
    def __init__(self, cfg):
        self.cfg = cfg
        self.counts = Counter(
            http_requests=0,
            http_retries=0,
            batch_failures=0,
            bao_attempts=0,
            bao_retries=0,
            shared_cache_hits=0,
        )
        self.source_seconds = Counter()
        self.transports = {
            name: Transport(name, cfg, self.counts)
            for name in cfg["parallel_fetch"]["groups"]
        }
        self.http = self.transports["eastmoney"].session
        self.budget = None
        self.targets = {}
        self.partial = set()
        self.macro = None
        self.peers = {}
        self.batch = {}

    def get(self, url, **params):
        source = next(
            (p for p, base in self.cfg["providers"].items() if url.startswith(base)),
            "datacenter",
        )
        transport = self.transports[group(source)]
        return transport.call(
            lambda timeout: transport.session.get(
                url, params=params, timeout=timeout, allow_redirects=False
            ),
            self.budget,
        )

    def prefetch(self, k, symbols):
        self.partial.clear()
        if not symbols or len(symbols) > 10:
            raise ValueError("batch size")
        report = self.cfg["reports"][k]
        detailed = isinstance(report, dict)
        banks = {self.cfg["types"].get(s) == "bank" for s in symbols}
        if len(banks) != 1:
            raise ValueError("mixed statement scope")
        bank = banks.pop()
        self.counts["batches"] += 1
        self.counts["batch_expected_codes"] += len(symbols)
        cols = "SECUCODE REPORT_DATE NOTICE_DATE " + FIELDS[k]
        if detailed or k == "financial_ratios":
            cols += " CURRENCY ORG_TYPE UPDATE_DATE"
        ids = {
            s.split(":")[1] + (".SH" if s.startswith("SSE:") else ".SZ"): s
            for s in symbols
        }
        codes = ",".join('"' + c + '"' for c in ids)
        first = window(due(now()))[-1]
        filt = f"(SECUCODE in ({codes}))(REPORT_DATE>='{first}')"
        started = time.monotonic()
        self.batch = {s: [] for s in symbols}
        try:
            resp = self.get(
                self.cfg["providers"]["datacenter"],
                reportName=report["bank" if bank else "general"]
                if detailed
                else report,
                columns="ALL" if bank else cols.replace(" ", ","),
                filter=filt,
                sortColumns="REPORT_DATE",
                sortTypes=-1,
                pageSize=500,
            ).json()
            result = resp.get("result") if isinstance(resp, dict) else None
            if not result or result["pages"] != 1:
                raise ValueError("incomplete batch")
            self.counts["batch_returned_codes"] += len(
                ids.keys() & {a["SECUCODE"] for a in result["data"]}
            )
            for a in result["data"]:
                self.batch[ids[a["SECUCODE"]]].append(a)
            for symbol in symbols:
                batch = self.batch[symbol][:40]
                if any(not a.get("REPORT_DATE") for a in batch):
                    self.partial.add(symbol)
                    del self.batch[symbol]
                    continue
                kind = self.cfg["types"].get(symbol)
                expected = window(
                    max(
                        due(now()),
                        max((a["REPORT_DATE"][:10] for a in batch), default=""),
                    )
                )
                expected = [
                    d for d in expected if d >= self.cfg["listed"].get(symbol, "")
                ]
                if (
                    not batch
                    or not set(expected).issubset(a["REPORT_DATE"][:10] for a in batch)
                    or any(
                        (
                            a["REPORT_DATE"][:10] in expected
                            and missing(a, critical(k, kind, a["REPORT_DATE"][:10]))
                        )
                        or not a.get("NOTICE_DATE")
                        or (
                            detailed
                            and (
                                a.get("CURRENCY") != "CNY"
                                or (a.get("ORG_TYPE") == "银行") != bank
                            )
                        )
                        for a in batch
                    )
                ):
                    self.partial.add(symbol)
                    del self.batch[symbol]
                else:
                    self.batch[symbol] = batch
            self.counts["batch_partial"] += len(self.partial)
            self.counts["batch_fallbacks"] += len(self.partial)
        except (requests.RequestException, ValueError, KeyError, TypeError):
            # Fall back to single-symbol fetches so transient batch errors
            # retry individually instead of poisoning every symbol as INVALID.
            self.counts["batch_failure_" + k] += 1
            self.counts["batch_failures"] += 1
            self.counts["batch_fallbacks"] += len(symbols)
            self.batch = {}
        finally:
            self.source_seconds["datacenter"] += time.monotonic() - started

    def fetch(self, p, k, s, old, full) -> list:
        ex, code = s.split(":")
        sh = ex == "SSE"
        if k == "historical_valuation" and p == "baostock":
            if importlib.util.find_spec("baostock") is None:
                raise NotImplementedError("baostock not installed")
            at = now()
            end = session(at[:10], datetime.fromisoformat(at).hour >= 15)
            start = str(int(end[:4]) - self.cfg.get("years", 10)) + end[4:].replace(
                "-02-29", "-02-28"
            )
            if old and not full:
                start = old[0]["period"]
                if start == end:
                    self.counts["shared_cache_hits"] += 1
                    return [
                        {
                            k: v
                            for k, v in old[0].items()
                            if k not in ("provider", "retrieved", "revision")
                        }
                    ]
            cmd = [
                sys.executable,
                "-m",
                "vrt.bao",
                ("sh." if sh else "sz.") + code,
                start,
                end,
            ]
            try:
                return json.loads(
                    self.transports[p]
                    .call(
                        lambda timeout: subprocess.run(
                            cmd, capture_output=True, check=True, timeout=timeout
                        )
                    )
                    .stdout
                )
            except subprocess.SubprocessError as exc:
                raise requests.ConnectionError("BaoStock unavailable") from exc
        if k == "quarterly_filings" and p == "reviewed":
            return sorted(
                [normalize(f, True) for f in self.cfg["quarterly"].get(s, [])],
                key=lambda a: a["period"],
                reverse=True,
            )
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
                url, stock_list=code, page_size=100, page_index=1, ann_type="A"
            ).json()["data"]["list"]
            groups = {}
            for a in raw:
                if not any(
                    c["stock_code"] == code for c in a["codes"]
                ) or not re.fullmatch("AN[0-9]+", a["art_code"]):
                    raise ValueError("identity")
                day = (a["display_time"] or a["notice_date"])[:10]
                kind, period = event(a["title"])
                groups.setdefault(day, []).append(
                    dict(
                        kind=kind,
                        report_period=period,
                        notice_date=a["notice_date"][:10],
                        display_time=a["display_time"],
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
                            target_year=int(day[:4]) + 1,
                            expires=str(date.fromisoformat(day) + timedelta(days=90)),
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
            if (industry, date_key) in self.peers:
                self.counts["shared_cache_hits"] += 1
                return self.peers[industry, date_key]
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
            self.peers[industry, date_key] = [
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
            return self.peers[industry, date_key]
        if p != "datacenter" or k not in FIELDS:
            raise NotImplementedError
        macro = k == "macro_data"
        if macro and self.macro:
            self.counts["shared_cache_hits"] += 1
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
        if self.targets and k in STATEMENTS:
            dates = ",".join(f"'{date.fromisoformat(d)}'" for d in self.targets)
            params["filter"] += f"(REPORT_DATE in ({dates}))"
            params["pageSize"] = len(self.targets)
            # Keep the full statement signature: records are immutable whole revisions.
            if not detailed:
                params["columns"] = ",".join(
                    [
                        "SECUCODE",
                        "REPORT_DATE",
                        "NOTICE_DATE",
                        *statement_fields(k, self.cfg["types"][s]),
                    ]
                    + (
                        ["CURRENCY", "ORG_TYPE", "UPDATE_DATE"]
                        if k == "financial_ratios"
                        else []
                    )
                )
        if s in self.batch and k in STATEMENTS:
            raw = self.batch.pop(s)
            if raw is None:
                raise ValueError("batch unavailable")
        else:
            response = self.get(url, **params).json()
            if not isinstance(response, dict):
                raise ValueError("schema")
            if not response.get("result"):
                if response.get("message") == "返回数据为空":
                    raise MissingData
                raise ValueError("invalid report response")
            result = response["result"]
            raw = result["data"]
            if not isinstance(raw, list):
                raise ValueError("schema")
            if k in STATEMENTS:
                limit = params["pageSize"]
                for page in range(2, min(int(result.get("pages", 1)), limit) + 1):
                    if len(raw) >= limit:
                        break
                    more = self.get(url, **params, pageNumber=page).json()["result"][
                        "data"
                    ]
                    if not more:
                        break
                    raw.extend(more)
                raw = raw[:limit]
                if self.targets and any(a[key][:10] not in self.targets for a in raw):
                    raise ValueError("unrequested period")
        out = []
        for a in raw:
            if not macro and (
                a["SECUCODE"] != code + (".SH" if sh else ".SZ")
                or a.get("CURRENCY", "CNY") != "CNY"
            ):
                raise ValueError("identity")
            values = {
                f: a.get(f) for f in statement_fields(k, self.cfg["types"].get(s))
            }
            if detailed:
                if a["CURRENCY"] != "CNY" or (self.cfg["types"][s] == "bank") != (
                    a["ORG_TYPE"] == "银行"
                ):
                    raise ValueError("report scope mismatch")
            if k in STATEMENTS:
                absent = sorted(values.keys() - a.keys())
                if absent:
                    values["absent_fields"] = absent
            if not any(isinstance(v, (float, int)) for v in values.values()):
                raise ValueError("empty")
            period = a[key][:10]
            published = (
                period
                if macro
                else a["NOTICE_DATE"][:10]
                if k in STATEMENTS
                else (a.get("NOTICE_DATE") or a["PLAN_NOTICE_DATE"])[:10]
            )
            if (
                k == "dividends"
                and published < period
                and a.get("ASSIGN_PROGRESS") == "预披露"
            ):
                continue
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

    def update(self, db, s, k, full=False, targets=None):
        return commit(db, self.collect(*prepare(db, s, k, full, targets)))

    def collect(self, s, k, full, targets, old, last, income, anchors):
        self.targets = targets or {}
        self.income = income
        at = now()
        success = last["success_at"] if last else None
        if (
            not full
            and not targets
            and k not in ("annual_filings", "quarterly_filings")
            and last
            and last["status"] == "SUCCESS"
            and (
                datetime.fromisoformat(at) - datetime.fromisoformat(success)
            ).total_seconds()
            < self.cfg["cache_seconds"]
        ):
            return ("SKIPPED", None, None)
        errors = ["BATCH_PARTIAL"] if s in self.partial and k in STATEMENTS else []
        start = time.monotonic()
        status = "NOT_SUPPORTED"
        source = None
        providers = self.cfg["datasets"][k] if s.startswith(("SZSE:", "SSE:")) else []
        for p in providers:
            source = p
            try:
                with timed(self.source_seconds, p):
                    items = self.fetch(p, k, s, old, full)
                at = now()
                dump(items)
                if len({r["period"] for r in items}) != len(items):
                    raise ValueError("duplicate period")
                if not items:
                    raise MissingData
                if not targets and old and items[0]["period"] < old[0]["period"]:
                    raise ValueError("regression")
                for r in items:
                    if (
                        not date.fromisoformat(r["period"])
                        <= date.fromisoformat(r["published"])
                        <= date.fromisoformat(at[:10])
                    ):
                        raise ValueError("date")
                status = "SUCCESS"
                if k in STATEMENTS:
                    previous = {r["period"]: r for r in old}
                    if (
                        not targets
                        and (full or not old)
                        and any("scope" in r for r in items)
                        and {
                            d
                            for d in window(max(items[0]["period"], due(at)))
                            if d >= self.cfg["listed"].get(s, "")
                        }
                        - {r["period"] for r in items}
                    ):
                        errors.append("HISTORY_INCOMPLETE")
                    if targets and set(targets) - {r["period"] for r in items}:
                        errors.append("HISTORY_INCOMPLETE")
                    latest_period = max(
                        due(at), items[0]["period"], max(previous, default="")
                    )
                    kind = self.cfg["types"][s]
                    protected = set()
                    if kind == "bank":
                        protected.update(BANK_FIELDS.get(k, "").split())
                        if k == "financial_ratios":
                            protected.add("NON_PERFORMING_LOAN")
                    for r in items:
                        if "scope" in r and r["period"] >= self.cfg["listed"].get(
                            s, ""
                        ):
                            need, _ = requirements(k, kind, r["period"])
                            if len(missing(r, need)) == len(need):
                                raise ValueError("no core fields")
                            prior = previous.get(r["period"], {})
                            if any(
                                prior.get(f) is not None and r.get(f) is None
                                for f in need | protected
                            ):
                                raise ValueError("lost core field")
                            if missing(r, need) and (
                                r["period"] == latest_period
                                or missing(r, critical(k, kind, r["period"]))
                            ):
                                if "FIELD_MISSING" not in errors:
                                    errors.append("FIELD_MISSING")
                    if "FIELD_MISSING" in errors or "HISTORY_INCOMPLETE" in errors:
                        status = "PARTIAL"
                if status == "SUCCESS":
                    success = at
                break
            except (
                requests.RequestException,
                ValueError,
                KeyError,
                TypeError,
                IndexError,
                AttributeError,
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
                tag = (
                    "CIRCUIT_OPEN"
                    if isinstance(e, CircuitOpen)
                    else "RATE_LIMITED"
                    if getattr(getattr(e, "response", None), "status_code", 0) == 429
                    else "API_EMPTY"
                    if isinstance(e, MissingData)
                    else "SCHEMA_MISMATCH"
                    if status == "INVALID"
                    or isinstance(e, requests.exceptions.JSONDecodeError)
                    or isinstance(e, requests.HTTPError)
                    and e.response.status_code < 500
                    else "NETWORK_ERROR"
                    if status == "FAILED"
                    else "NOT_SUPPORTED"
                )
                errors.append(f"{p} {tag} {type(e).__name__}")
        if (
            k == "cash_details"
            and status in ("PARTIAL", "MISSING", "FAILED")
            and anchors
            and "sina" in self.cfg.get("fallback_providers", {}).get(k, [])
        ):
            code = ("sh" if s.startswith("SSE:") else "sz") + s.split(":")[1]
            self.transports["sina"].stats["fallbacks"] += 1
            try:
                res = self.transports["sina"].call(
                    lambda timeout: self.transports["sina"].session.get(
                        sina.URL,
                        params=dict(
                            paperCode=code, source="llb", type=0, page=1, num=40
                        ),
                        timeout=timeout,
                        allow_redirects=False,
                    ),
                    self.budget,
                )
                evidence = sina.compare(res.json(), anchors, at)
                for flag in ("SOURCE_CONFLICT", "PENDING_REVIEW"):
                    periods = [d for d, r in evidence.items() if r["status"] == flag]
                    if periods:
                        errors.append(f"sina {flag} {len(periods)}")
                if not evidence:
                    errors.append("sina API_EMPTY")
            except (
                requests.RequestException,
                KeyError,
                TypeError,
                ValueError,
                OverflowError,
                AttributeError,
            ) as e:
                errors.append("sina " + type(e).__name__)
        attempt = (
            s,
            k,
            at,
            source,
            status,
            ", ".join(errors),
            round(1000 * (time.monotonic() - start)),
            success,
        )
        return status, attempt, items if status in ("SUCCESS", "PARTIAL") else None


def prepare(db, s, k, full, targets=None):
    at = now()
    old = rows(db, s, k, at)
    income = (
        next(iter(rows(db, s, "income_statements", at)), {})
        if k == "industry_metrics"
        else {}
    )
    last = db.execute(
        "select * from attempts where symbol=? and dataset=? order by at desc limit 1",
        (s, k),
    ).fetchone()
    anchors = []
    if k == "cash_details":
        existing = {r["period"]: r for r in old}
        anchors = [
            r | existing.get(r["period"], {})
            for r in rows(db, s, "cash_flow_statements", at)
            if not targets or r["period"] in targets
        ]
    return s, k, full, targets, old, dict(last) if last else None, income, anchors


def commit(db, result):
    status, attempt, items = result
    if attempt:
        s, k, at, source = attempt[:4]
        with db:
            if items:
                save(db, s, k, source, items, at)
            db.execute("insert into attempts values(?,?,?,?,?,?,?,?)", attempt)
    return status


def signature(k, r, kind):
    need, na = requirements(k, kind, r["period"])
    return (set(FIELDS[k].split()) | need) - na <= r.keys()


def quality(db, s, k, at, policy, data=None, kind=None):
    if data is None:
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
    if k in STATEMENTS:
        info["attempt_status"] = info.get("status")
        if r and r.get("scope") == "consolidated":
            kind = kind or (
                "bank"
                if str(r.get("report", "")).startswith("RPT_F10_FINANCE_B")
                or r.get("NON_PERFORMING_LOAN") is not None
                else "general"
            )
            info["period_gaps"] = {
                item["period"]: gaps
                for item in data[:40]
                if (gaps := missing(item, requirements(k, kind, item["period"])[0]))
            }
            info["schema_gap"] = not signature(k, r, kind)
            info["missing_fields"] = missing(r, requirements(k, kind, r["period"])[0])
            if (info["schema_gap"] or info["missing_fields"]) and not info.get("error"):
                info["error"] = "FIELD_MISSING"
        required = due(at)
        for day in rows(db, s, "announcements", at):
            for ev in day["events"]:
                if (
                    ev.get("kind") in ("FORMAL", "REVISION")
                    and ev["notice_date"] <= at[:10]
                ):
                    required = max(required, ev["report_period"])
                    if ev["kind"] == "REVISION" and (
                        not any(x["period"] == ev["report_period"] for x in data)
                        or any(
                            x["period"] == ev["report_period"]
                            and (x.get("updated") or x["published"])[:10]
                            < ev["notice_date"]
                            for x in data
                        )
                    ):
                        fresh = "STALE"
                        info["error"] = "修订公告尚未反映到报表"
        if r.get("period", "") < required:
            info["error"] = "缺少正式报告 " + required
            if data:
                fresh = "STALE"
        info["required_period"] = required
        if required[5:] == "03-31" and not any(
            x["period"] == str(int(required[:4]) - 1) + "-12-31" for x in data
        ):
            fresh = "STALE" if data else "MISSING"
            info["error"] = "缺少上年年报"
    return dict(
        info,
        status=(
            "FIELD_MISSING"
            if info.get("error") == "FIELD_MISSING" and fresh == "FRESH"
            else fresh
            if not a or a["status"] == "SUCCESS"
            else a["status"]
        ),
        freshness=fresh,
        period=r.get("period"),
        published=r.get("published"),
        retained=bool(data and a and a["status"] != "SUCCESS"),
    )
