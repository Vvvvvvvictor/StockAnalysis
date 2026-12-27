"""Compare the frozen and repaired SQLite, exported snapshots and generated tables."""

import csv
import gzip
import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

from scripts.repair_fields import payload
from vrt.completeness import CORE, requirements, window
from vrt.fields import BANK_NAMES, DERIVED, FIELD_NAMES, SCREEN, gap
from vrt.history import MULTIPLES, sessions
from vrt.providers import statement_fields
from vrt.sina import FIELDS as SINA
from vrt.store import ROOT, configure, now, rows
from vrt.terms import NAMES
from vrt.web import fmt, slug, translate

HEAD = "股票代码 公司 数据模块 字段中文名称 字段代码 报告期间 主数据源 实际API响应状态 数据库状态 网页状态 缺失原因 备用来源 是否可计算 处理措施 修复结果 修复前 修复后 JSON状态 原库请求".split()
QUOTE = dict(
    price="收盘价",
    shares="总股数",
    pe_ttm="滚动市盈率",
    pb="市净率",
    change_pct="涨跌幅",
    market_cap="总市值",
    yield_pct="近一年股息率",
)
PARENT = dict(
    cash="现金",
    retained="未分配利润",
    investment_receipts="投资收益收现",
    ordinary_dividends_paid="普通股分红付现",
)
EXTRA = dict(
    dps="每股股息",
    total="分红总额估算",
    payout="支付率",
    fcf_coverage="自由现金流覆盖倍数",
)


def index(items):
    return {r["period"]: r for r in items}


def response(doc, day, row, key):
    if doc["status"] != 200:
        return str(doc["status"])
    if not doc.get("data"):
        return "200 空响应"
    if not row:
        return "200 未返回该期"
    if key not in row:
        return "200 未返回目标字段"
    if row[key] in (None, ""):
        return "200 字段为空"
    return "200 有值"


def classify(api, stored, exported, visible, reason):
    if stored is not None and exported is None:
        return "库有值，未导出"
    if exported is not None and not visible:
        return "已导出，页面未匹配"
    if exported is not None:
        return ""
    if reason:
        return reason
    if api == "未请求":
        return "从未发起采集"
    if api == "200 有值":
        return "原始值未入库，检查映射或筛选"
    if api.startswith("200"):
        return api[4:]
    return "请求失败、限流或超时"


def report(root, oldsite, site, out):
    cfg = configure(ROOT / "config")
    dbs = [
        sqlite3.connect(f"file:{root}/{name}/vrt.sqlite?mode=ro", uri=True)
        for name in ("base", "live")
    ]
    for db in dbs:
        db.row_factory = sqlite3.Row
    dbs[1].execute(
        "attach database ? as frozen", (f"file:{root}/base/vrt.sqlite?mode=ro",)
    )
    for table in (
        "records",
        "attempts",
        "valuation_results",
        "candidate_history",
        "pipeline_runs",
    ):
        if (
            dbs[1]
            .execute(
                f"select rowid,* from frozen.{table} except select rowid,* from main.{table} limit 1"
            )
            .fetchone()
        ):
            raise ValueError(f"历史记录变化 {table}")
        print(
            table,
            dbs[0].execute(f"select count(*) from {table}").fetchone()[0],
            "→",
            dbs[1].execute(f"select count(*) from {table}").fetchone()[0],
            flush=True,
        )
    out.mkdir(parents=True, exist_ok=True)
    counts = defaultdict(Counter)
    reasons = Counter()
    stock_results = []
    comparisons = Counter()
    summary = []
    links = json.loads((root / "links.json").read_text())
    exchange_checks = json.loads((root / "ex-links.json").read_text())
    link_results = []
    context = []
    for f in sorted((root / "raw").glob("context-*.json")):
        doc = json.loads(f.read_text())
        result = doc.get("data", {}).get("result") or {}
        context.append(
            [
                f.stem[8:],
                doc["params"]["reportName"],
                doc["params"].get("filter", "最新一条"),
                doc["status"],
                result.get("count"),
                len(result.get("data", [])),
                doc["at"],
            ]
        )
    at = now()
    with gzip.open(
        out / "FIELD_AUDIT.csv.gz", "wt", encoding="utf-8-sig", newline=""
    ) as handle:
        writer = csv.writer(handle)
        writer.writerow(HEAD)
        for s, kind in sorted(cfg["providers"]["types"].items()):
            code = s.split(":")[1]
            paths = [p / "stocks" / slug(s) for p in (oldsite, site)]
            old, x = [json.loads((p / "research.json").read_text()) for p in paths]
            html = (paths[1] / "index.html").read_text()
            fields = (paths[1] / "fields.html").read_text()
            name = x["company"]["name"]
            q = x["market_price"]
            day = q["period"]
            oldm, newm = [index(v["financial_metrics"]) for v in (old, x)]
            dates = list(newm)
            columns = {
                key: dict(zip(dates, re.findall(r"<td>(.*?)</td>", r)[1:], strict=True))
                for key, r in re.findall(r'<tr id="([^"]+)">(.*?)</tr>', fields, re.S)
            }
            listed = cfg["providers"]["listed"].get(s) or x["historical_valuation"].get(
                "listed", ""
            )
            raw = root / "raw"

            def emit(
                ds,
                key,
                label,
                d,
                source,
                api,
                stored,
                exported,
                visible,
                prior,
                reason="",
                alt="巨潮资讯定期报告",
                calc="否",
                applicable=True,
            ):
                daily = ds == "historical_valuation"
                before, after = (
                    int(prior is not None),
                    int(
                        stored is not None
                        if daily
                        else exported is not None and visible
                    ),
                )
                cause = classify(api, stored, exported, visible, reason)
                if daily and stored is not None:
                    cause = ""
                if not applicable:
                    cause = reason
                if applicable:
                    for axis in (
                        ("逐股日行情" if daily else "逐股", s, name),
                        ("逐字段", ds, key, label),
                    ):
                        counts[axis].update(total=1, before=before, after=after)
                    if cause:
                        reasons[cause] += 1
                status = (
                    "保留"
                    if after and before
                    else "新增"
                    if after
                    else "待核"
                    if applicable
                    else "不适用"
                )
                action = (
                    "核对同口径"
                    if status == "保留"
                    else "追加或派生"
                    if after
                    else "保留空值，查原文"
                    if applicable
                    else "排除并保留说明"
                )
                orig = old["data_quality"].get(ds, {})
                request = (
                    "有请求"
                    if orig.get("attempts")
                    else "无尝试记录"
                    if orig
                    else "非直接采集"
                )
                writer.writerow(
                    [
                        s,
                        name,
                        ds,
                        label,
                        key,
                        d,
                        source,
                        api,
                        "有值"
                        if stored is not None
                        else "派生或外部"
                        if calc != "否"
                        else "无值",
                        ("按窗口汇总" if visible else "未生成窗口")
                        if daily
                        else "已核对"
                        if after
                        else "无数值"
                        if exported is None
                        else "未匹配",
                        cause,
                        alt,
                        calc,
                        action,
                        status,
                        before,
                        after,
                        "仅汇总"
                        if daily
                        else "有值"
                        if exported is not None
                        else "无值",
                        request,
                    ]
                )

            docs = {ds: payload(raw, code, ds) for ds in [*CORE, "dividends"]}
            reports = {
                ds: {
                    a["REPORT_DATE"][:10]: a
                    for a in ((doc.get("data") or {}).get("result") or {}).get(
                        "data", []
                    )
                }
                for ds, doc in docs.items()
            }
            secondary = {src: payload(raw, code, src) for src in ("llb", "lrb", "fzb")}
            for small, full in (
                ("income_statements", "income_details"),
                ("balance_sheets", "balance_details"),
                ("cash_flow_statements", "cash_details"),
            ):
                for d, row in reports[small].items():
                    other = reports[full].get(d, {})
                    for k in statement_fields(small, kind):
                        if k not in other:
                            continue
                        if row.get(k) is not None and other[k] is not None:
                            comparisons[
                                (small, k, "相同" if row[k] == other[k] else "冲突")
                            ] += 1
                        elif row.get(k) is None and other[k] is not None:
                            comparisons[(small, k, "仅明细有值")] += 1
            for ds in [*CORE, "derived"] + (["bank"] if kind == "bank" else []):
                direct = ds in CORE
                dbdata = index(rows(dbs[1], s, ds, at)) if direct else {}
                if direct:
                    previous = index(old["financial_statements"][ds])
                    current = index(x["financial_statements"][ds])
                keys = (
                    statement_fields(ds, kind)
                    if direct
                    else DERIVED
                    if ds == "derived"
                    else BANK_NAMES
                )
                for d in window(max(dates)):
                    exclude = requirements(ds, kind, d)[1] if direct else set()
                    for key in keys:
                        app = d >= listed and key not in exclude
                        reason = (
                            "上市前"
                            if d < listed
                            else "特殊报表口径"
                            if key in exclude
                            else ""
                        )
                        alt = "巨潮资讯或交易所原文"
                        if direct:
                            item = reports[ds].get(d, {})
                            api = response(docs[ds], d, item, key)
                            stored = dbdata.get(d, {}).get(key)
                            v = current.get(d, {}).get(key)
                            prior = previous.get(d, {}).get(key)
                            source = (
                                "东方财富 " + cfg["providers"]["reports"][ds]
                                if isinstance(cfg["providers"]["reports"][ds], str)
                                else "东方财富 "
                                + cfg["providers"]["reports"][ds][
                                    "bank" if kind == "bank" else "general"
                                ]
                            )
                            if item and (
                                item.get("SECUCODE")
                                != code + (".SH" if s.startswith("SSE") else ".SZ")
                                or item.get("CURRENCY", "CNY") != "CNY"
                                or (v is not None and item.get(key) != v)
                            ):
                                api = "证券、币种或数值冲突"
                                reason = api
                            src = (
                                "llb"
                                if ds.startswith("cash")
                                else "fzb"
                                if ds.startswith("balance")
                                else "lrb"
                            )
                            snap = (
                                secondary[src]
                                .get("data", {})
                                .get("result", {})
                                .get("data", {})
                                .get("report_list", {})
                                .get(d.replace("-", ""))
                            )
                            if snap:
                                alt += (
                                    "；新浪同季"
                                    + str(snap.get("rType", ""))
                                    + "，未授权替换"
                                )
                                candidates = {
                                    name for name, k in SINA.items() if key == k
                                } | {FIELD_NAMES[key]}
                                entries = [
                                    a
                                    for a in snap["data"]
                                    if a["item_title"] in candidates
                                ]
                                if entries:
                                    candidate = entries[0].get("item_value")
                                    alt += "，同名候选" + (
                                        "有值"
                                        if candidate not in ("", None, "-")
                                        else "为空"
                                    )
                                    if snap.get("publish_date") != (
                                        item.get("NOTICE_DATE") or ""
                                    )[:10].replace("-", ""):
                                        alt += "，披露时间待核"
                            if (
                                key in ("RESEARCH_EXPENSE", "CONTRACT_LIAB")
                                and v is None
                            ):
                                alt += "；旧准则列报需查附注"
                            calc = "否"
                        else:
                            a, b = oldm.get(d, {}), newm.get(d, {})
                            if ds == "bank":
                                a, b = a.get("bank", {}), b.get("bank", {})
                            v, prior = b.get(key), a.get(key)
                            stored = None
                            source = (
                                "银行披露及监管摘录" if ds == "bank" else "合并报表派生"
                            )
                            api = "非独立接口，见同期原始字段"
                            calc = "已派生或摘录" if v is not None else "需补输入"
                            reason = reason or (
                                "集团监管或普通股证据待核"
                                if ds == "bank"
                                else gap(b, key)
                            )
                        cell = columns.get(ds + "-" + key, {}).get(d)
                        emit(
                            ds,
                            key,
                            FIELD_NAMES[key],
                            d,
                            source,
                            api,
                            stored,
                            v,
                            cell == fmt(v),
                            prior,
                            reason,
                            alt,
                            calc,
                            app,
                        )
            hist = [index(rows(db, s, "historical_valuation", at)) for db in dbs]
            bao = payload(raw, code, "baostock")
            daily = index(bao.get("data", []))
            start = max(
                listed,
                next(iter(daily.values()), {}).get("listed", ""),
                str(int(day[:4]) - 10) + day[4:],
            )
            for k in MULTIPLES:
                for years in ("1Y", "3Y", "5Y", "10Y", "IPO"):

                    def lookup(y):
                        return next(
                            (
                                r
                                for r in y["historical_valuation"].get("windows", [])
                                if r["metric"] == k and r["window"] == years
                            ),
                            {},
                        )

                    result = lookup(x)
                    exc = next(
                        (
                            r["reason"]
                            for r in x["historical_valuation"].get("excluded", [])
                            if r.get("metric", k) == k and r["window"] == years
                        ),
                        "窗口样本不足",
                    )
                    label = NAMES[k] + years + "分位"
                    emit(
                        "history_window",
                        k + "." + years,
                        label,
                        day,
                        "BaoStock",
                        "见逐日数据",
                        None,
                        result.get("percentile"),
                        NAMES[k] in html
                        and fmt(result.get("percentile"), True) in html,
                        lookup(old).get("percentile"),
                        exc,
                        "仅同源时间序列",
                        "派生",
                        bool(result) or "上市时间不足" not in exc,
                    )
                windows = [
                    r for r in x["historical_valuation"]["windows"] if r["metric"] == k
                ]
                for d in sorted(sessions(start, day)):
                    a, b = hist
                    r = b.get(d, {})
                    v = r.get(k)
                    api = response(bao, d, daily.get(d), k)
                    cause = "停牌" if r and not r["trading"] else ""
                    emit(
                        "historical_valuation",
                        k,
                        NAMES[k],
                        d,
                        "BaoStock",
                        api,
                        v,
                        v,
                        (
                            bool(windows)
                            or any(
                                e.get("metric") == k
                                for e in x["historical_valuation"]["excluded"]
                            )
                        )
                        and NAMES[k] in html,
                        a.get(d, {}).get(k),
                        cause,
                        "同源窗口汇总展示，不发布日行情",
                        "否",
                        not cause,
                    )
            divs = [index(y["dividends"]) for y in (old, x)]
            dbdiv = index(rows(dbs[1], s, "dividends", at))
            if not dbdiv and not reports["dividends"]:
                for key in [*statement_fields("dividends", kind), "dps", "total"]:
                    emit(
                        "dividends",
                        key,
                        EXTRA.get(key, FIELD_NAMES.get(key)),
                        day,
                        "东方财富分红",
                        response(docs["dividends"], day, {}, key),
                        None,
                        None,
                        False,
                        None,
                    )
            for d in sorted(set(reports["dividends"]) | set(divs[0]) | set(divs[1])):
                r = reports["dividends"].get(d, {})
                preliminary = (
                    r.get("ASSIGN_PROGRESS") == "预披露"
                    and (r.get("NOTICE_DATE") or "")[:10] < d
                )
                for key in [*statement_fields("dividends", kind), "dps", "total"]:
                    v = divs[1].get(d, {}).get(key)
                    derived = key in EXTRA
                    api = response(
                        docs["dividends"], d, r, "PRETAX_BONUS_RMB" if derived else key
                    )
                    emit(
                        "dividends",
                        key,
                        EXTRA.get(key, FIELD_NAMES.get(key)),
                        d,
                        "东方财富分红",
                        api,
                        None if derived else dbdiv.get(d, {}).get(key),
                        v,
                        d in html and fmt(v) in html,
                        divs[0].get(d, {}).get(key),
                        "期末前预披露，尚非当期分红"
                        if preliminary
                        else "股本或每股派息不足"
                        if derived
                        else "",
                        calc="派生" if derived else "否",
                        applicable=not preliminary,
                    )
            tencent = payload(raw, code, "tencent")
            dbquote = rows(dbs[1], s, "daily_prices", at)[0]
            parts = tencent.get("data", "").split("~")
            for key, label in QUOTE.items():

                def value(y):
                    return (
                        y.get("market_cap")
                        if key == "market_cap"
                        else y["market_price"].get(
                            "yield" if key == "yield_pct" else key
                        )
                    )

                v = value(x)
                derived = key in ("market_cap", "yield_pct")
                api = "见分红和行情" if derived else str(tencent["status"])
                if not derived and len(parts) > 73 and parts[2] == code:
                    slot = dict(price=3, change_pct=32, pe_ttm=39, pb=46, shares=73)[
                        key
                    ]
                    api += " 有值" if parts[slot] else " 字段为空"
                    if parts[slot] and float(parts[slot]) != v:
                        api += " 与库冲突"
                emit(
                    "daily_prices",
                    key,
                    label,
                    day,
                    "腾讯财经及分红",
                    api,
                    None if derived else dbquote.get(key),
                    v,
                    fmt(v, key == "yield_pct") in html,
                    value(old),
                    "未取得近一年有效除息额" if key == "yield_pct" else "",
                    calc="派生" if derived else "否",
                )
            for d, r in newm.items():
                if not d.endswith("12-31"):
                    continue
                for key in ("payout", "fcf_coverage"):
                    if kind == "bank" and key == "fcf_coverage":
                        continue
                    v = r.get(key)
                    emit(
                        "dividends",
                        key,
                        EXTRA[key],
                        d,
                        "分红及合并报表",
                        "见已除息明细",
                        None,
                        v,
                        fmt(v) in html,
                        oldm.get(d, {}).get(key),
                        "同年分红、每股盈利或现金流输入不足",
                        calc="派生",
                        applicable=d >= listed,
                    )
            for ds in ("annual_filings", "quarterly_filings"):
                dbfilings = index(rows(dbs[1], s, ds, at))
                for d in window(max(dates)):
                    if (
                        ds == "annual_filings"
                        and not d.endswith("12-31")
                        or ds == "quarterly_filings"
                        and d.endswith("12-31")
                    ):
                        continue
                    for key, label in PARENT.items():

                        def parent(y):
                            return index(y[ds]).get(d, {}).get("parent", {}).get(key)

                        v = parent(x)
                        emit(
                            ds,
                            "parent." + key,
                            "母公司" + label,
                            d,
                            "巨潮资讯及交易所",
                            "正式目录已查，未自动核证正文",
                            dbfilings.get(d, {}).get("parent", {}).get(key),
                            v,
                            fmt(v) in html,
                            parent(old),
                            "缺已复核母公司单体摘录" if d >= listed else "上市前",
                            applicable=d >= listed,
                        )
            if x.get("quality_screen") and kind != "bank":
                for key, v in x["quality_screen"]["inputs"].items():
                    if key not in SCREEN:
                        continue
                    label, inputs = SCREEN[key]
                    marker = f'data-screen="{key}"><th>{label}</th><td>{fmt(v)}</td>'
                    emit(
                        "quality_screen",
                        key,
                        label,
                        max(dates),
                        "东财合并报表派生",
                        "见相关财报字段",
                        None,
                        v,
                        marker in html,
                        old["quality_screen"]["inputs"].get(key),
                        "所需数据不足或分母为零 · " + inputs,
                        calc="派生",
                    )
            for m, model in x["valuation_models"].items():

                def value(y):
                    return (
                        y["valuation_models"][m]["cases"]
                        .get("BASE_CASE", {})
                        .get("value")
                    )

                emit(
                    "models",
                    m,
                    NAMES[m],
                    day,
                    "情景模型",
                    "核对依赖和公式",
                    None,
                    value(x),
                    fmt(value(x)) in html,
                    value(old),
                    translate(model.get("reason", "")),
                    "来源及参数版本",
                    "派生",
                )
                for key in model["readiness"]["required_fields"]:
                    miss = key in model["readiness"]["missing_required_fields"]
                    prev = old["valuation_models"][m]["readiness"]
                    prev_ok = (
                        key in prev["required_fields"]
                        and key not in prev["missing_required_fields"]
                    )
                    emit(
                        "model." + m,
                        key,
                        NAMES[m] + " · " + translate(key),
                        max(dates),
                        "模型校验",
                        "见底层字段或配置",
                        None,
                        None if miss else True,
                        key in html,
                        True if prev_ok else None,
                        "待核准或条件不满足",
                        "正式财报及参数复核",
                        "组合检查",
                    )
            forecast = payload(raw, code, "reports")
            details = forecast.get("data", {}).get("data", [])
            verified = [
                a
                for a in details
                if a.get("stockCode") == code and a.get("predictNextYearEps")
            ]
            exch = payload(raw, code, "exchange").get("data", {})
            cached_forecasts = {
                a["id"]: a
                for row in rows(dbs[1], s, "forecast_candidates", at)
                for a in row["forecasts"]
            }
            exported_forecasts = {
                a["id"]: a
                for row in x.get("forecast_candidates", [])
                for a in row["forecasts"]
            }
            prior_forecasts = {
                a["id"]: a
                for row in old["earnings_forecasts"]
                for a in row["forecasts"]
            }
            for item in details:
                uid = item["infoCode"]
                value = exported_forecasts.get(uid, {}).get("next_eps")
                api = "200 有值" if item.get("predictNextYearEps") else "200 字段为空"
                emit(
                    "forecast_candidates",
                    "next_eps",
                    "次年每股收益候选",
                    item["publishDate"][:10],
                    "东方财富研报 " + uid,
                    api,
                    cached_forecasts.get(uid, {}).get("next_eps"),
                    value,
                    str(value) in html,
                    prior_forecasts.get(uid, {}).get("next_eps"),
                    "研报未提供数值或身份待核",
                    "研报原文，币种及股本待核",
                )
            if not details:
                emit(
                    "forecast_candidates",
                    "next_eps",
                    "次年每股收益候选",
                    day,
                    "东方财富研报",
                    "200 空响应"
                    if forecast["status"] == 200
                    else str(forecast["status"]),
                    None,
                    None,
                    False,
                    None,
                    alt="机构研报原文",
                )
            exchange_rows = (
                [
                    a
                    for batch in exch.get("result", [])
                    for a in batch
                    if a["SECURITY_CODE"] == code
                ]
                if s.startswith("SSE")
                else [a for a in exch.get("data", []) if code in a["secCode"]]
            )
            summary.append(
                [
                    s,
                    name,
                    *[docs[k]["status"] for k in [*CORE, "dividends"]],
                    tencent["status"],
                    bao["status"],
                    *[secondary[k]["status"] for k in ("llb", "lrb", "fzb")],
                    payload(raw, code, "ths")["status"],
                    forecast["status"],
                    len(verified),
                    len(exchange_rows),
                ]
            )
            if old["primary"] and x["primary"] != old["primary"]:
                raise ValueError(f"原展示模型变化 {s}")
            unchanged = 0
            for m in old["available_models"]:
                for key, c in old["valuation_models"][m]["cases"].items():
                    if x["valuation_models"][m]["cases"][key]["value"] != c["value"]:
                        raise ValueError((s, m, key))
                unchanged += 1
            counts_docs = [
                (paths[1] / f).read_text().count("<section data-year=")
                for f in ["filings.html", "announcements.html"]
            ]
            cursor = rows(dbs[1], s, "notice_cursor", at)
            if (
                not cursor
                or not cursor[0]["cursor"]["done"]
                or counts_docs[1] < cursor[0]["cursor"]["total"]
            ):
                raise ValueError(f"公告分页未核齐 {s}")
            if (
                not rows(dbs[1], s, "report_index", at)[0].get("indexed")
                or not counts_docs[0]
            ):
                raise ValueError(f"定期披露未完成 {s}")
            pages = [
                (paths[1] / f).read_text()
                for f in ("filings.html", "announcements.html")
            ]
            pdfs = [
                url
                for url, status in links.items()
                if status == "PDF" and url in pages[0]
            ]
            details = [
                url
                for url, status in links.items()
                if status == "HTML" and url in pages[1]
            ]
            if not pdfs or not details:
                raise ValueError(f"原文抽查未覆盖 {s}")
            ex_url, ex_status = exchange_checks.get(s, ["", "无同日同标题样本"])
            link_results.append(
                [
                    s,
                    name,
                    cursor[0]["cursor"]["total"],
                    counts_docs[1],
                    " ".join(pdfs),
                    " ".join(details),
                    ex_status,
                    ex_url,
                ]
            )
            stock_results.append(
                [
                    s,
                    name,
                    old["primary"],
                    x["primary"],
                    unchanged,
                    len(x["available_models"]),
                    len(hist[1]),
                    len(divs[1]),
                    *counts_docs,
                    "、".join(x["available_models"]),
                ]
            )
            print(s, counts_docs, flush=True)
    for title, headers, entries in [
        ("参数旁证", "代码 数据集 条件 请求状态 结果总数 实取条数 抓取时间", context),
        (
            "链接抽查",
            "证券 公司 公告源总数 公告目录数 已核PDF文件头 已核详情正文及编号 交易所抽检 交易所样本",
            link_results,
        ),
    ]:
        with (out / (title + ".csv")).open(
            "w", encoding="utf-8-sig", newline=""
        ) as file:
            w = csv.writer(file)
            w.writerow(headers.split())
            w.writerows(entries)
    with (out / "响应.csv").open("w", encoding="utf-8-sig") as file:
        w = csv.writer(file)
        w.writerow(
            [
                "代码",
                "公司",
                *CORE,
                "dividends",
                "腾讯",
                "BaoStock",
                "新浪现金",
                "新浪利润",
                "新浪资产",
                "同花顺",
                "东财研报",
                "次年EPS候选数",
                "交易所近期公告命中",
            ]
        )
        w.writerows(summary)
    with (out / "摘要明细核对.csv").open("w", encoding="utf-8-sig") as file:
        w = csv.writer(file)
        w.writerow(["模块", "字段", "对照", "次数"])
        w.writerows([*k, n] for k, n in sorted(comparisons.items()))
    for group in ("逐股", "逐股日行情", "逐字段"):
        with (out / (group + "覆盖.csv")).open("w", encoding="utf-8-sig") as handle:
            w = csv.writer(handle)
            w.writerow(
                (
                    ["股票", "公司"]
                    if group.startswith("逐股")
                    else ["模块", "字段", "中文名"]
                )
                + ["适用", "修复前", "修复后", "前覆盖率", "后覆盖率"]
            )
            for axis, c in sorted(counts.items()):
                if axis[0] == group:
                    w.writerow(
                        [
                            *axis[1:],
                            c["total"],
                            c["before"],
                            c["after"],
                            f"{c['before'] / c['total']:.3%}",
                            f"{c['after'] / c['total']:.3%}",
                        ]
                    )
    with (out / "逐股验收.csv").open("w", encoding="utf-8-sig") as handle:
        w = csv.writer(handle)
        w.writerow(
            "代码 公司 原展示 现展示 原组合三情景一致 现成功组合 历史行情日 分红期 财报目录 公告目录 现可用模型".split()
        )
        w.writerows(stock_results)
    print(reasons.most_common(15))


if __name__ == "__main__":
    report(*map(Path, sys.argv[1:]))
