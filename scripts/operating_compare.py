"""Compare two offline OP1 builds, retaining field gaps and reference provenance."""

import csv
import gzip
import json
import sys
from collections import Counter
from pathlib import Path

from vrt.operating import FLOW, STOCK, number
from vrt.operating_beta import merge
from vrt.operating_filings import TABLES

REASONS = {
    "ebit": "累计期间费用化利息或税前勾稽不足",
    "ebitda": "缺标准 EBIT 或同期互斥折摊",
    "basic": "无可用融资负债明细或资本、现金不足",
    "traditional": "融资负债、资本或货币资金不足",
    "net": "融资负债或现金等价物不足",
    "nwc": "应收、预付、存货、应付或合同负债缺项",
    "core": "非经营和一次性项目未审核",
    "core_da": "核心利润或损益折摊未审核",
    "ev": "超额现金和剥离资产未审核",
    "roic": "核心利润、税率或平均资本未审核",
    "fcff": "正常经营现金调整待审",
}


GAPS = {
    "debt": "五项融资负债均未列金额",
    "da": "四项折摊不齐且无合并列证据",
    "trading": "交易性金融资产两字段均无金额",
    "ebit_yield": "缺标准 EBIT 或正基础 EV",
    "ebitda_yield": "缺参考 EBITDA 或正基础 EV",
    "nwc_ratio": "缺基础 NWC 或正收入",
    "burden": "经营现金流非正",
    "fcf_growth": "上年同期 FCF 非正或缺失",
}
for group, explanation in [
    ("inventory_growth dio ccc", "存货期初、期末金额或正成本不足"),
    ("core_da_margin leverage net_leverage fcf_conversion", "核心折摊与费用化归属未核"),
    (
        "other_cost recurring core_margin reconstruction gap core_growth volatility interest_cover",
        "经营成本、持续收益及核心调整未核",
    ),
    ("ebit_margin", "组成期间利息不全"),
    ("capex_da capex_ebitda ebitda_margin operating_da", "损益折摊归属未核"),
    (
        "capital capital_gap average turnover incremental spread tangible_roic",
        "同口径投入资本、剥离资产及回报未核",
    ),
    ("nopat nopat_margin fcf_nopat", "核心利润及正常化税率未核"),
    (
        "cash_normalization maintenance owner owner_margin",
        "正常经营现金或维持性资本开支未核",
    ),
    ("lease_cash_fcf lease_interest lease_principal", "租赁本金与利息未分拆审核"),
    ("after_tax_interest net_borrowing fcfe", "税后利息及净借款未核"),
    (
        "excess excess_net net_ratio nonop asset_ratio minority preferred gross",
        "资本桥、可用现金或非经营资产未核",
    ),
    ("nwc_delta nwc_growth", "其他经营流动项目缺少同口径审核"),
    ("cash_pe owner_yield", "股东归属超额现金及收益未核"),
]:
    GAPS.update(dict.fromkeys(group.split(), explanation))
for name in ("ebit", "ebitda", "nopat", "fcff"):
    GAPS[name + "_multiple"] = "经营 EV 或核心收益未核"
    GAPS.setdefault(name + "_yield", "经营 EV 或核心收益未核")


def state(t, k):
    if k in t.get("absent", []):
        return "未返回"
    if k not in t.get("fields", {}):
        return "未采集"
    if t.get(k) is None:
        return "null"
    return "显式零" if t[k] == 0 else "有值"


def write(before, site, out):
    out.mkdir(parents=True, exist_ok=True)
    totals = {}
    companies = []
    metrics = []
    fields = list(
        dict.fromkeys(FLOW + STOCK + [k for t in TABLES.values() for k in t.values()])
    )
    with gzip.open(
        out / "fields.csv.gz", "wt", encoding="utf-8-sig", newline=""
    ) as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(
            [
                "代码",
                "期间",
                "字段",
                "原状态",
                "采集状态",
                "合并后元",
                "来源或缺口",
                "PDF核对",
                "公告",
                "页",
                "PDF候选元",
                "URL",
                "SHA256",
            ]
        )
        for f in sorted((site / "operating").glob("*.json")):
            x = json.loads(f.read_text())
            old = json.loads((before / "operating" / f.name).read_text())
            s = x["symbol"]
            r = x["latest"]
            b = r.get("beta", {})
            previous = old["latest"]
            if x["bank"]:
                companies.append(
                    [
                        s,
                        x["name"],
                        r.get("period"),
                        "NOT_APPLICABLE",
                        x["total"],
                        None,
                        None,
                        None,
                        "金融专用",
                    ]
                )
                continue
            assert previous["period"] == r["period"] and set(x["raw"]) == set(
                old["raw"]
            )
            companies.append(
                [
                    s,
                    x["name"],
                    r["period"],
                    "普通",
                    x["total"],
                    x["beta_score"]["score"],
                    x["beta_score"]["coverage"],
                    b.get("da_period"),
                    " / ".join(
                        k + " " + REASONS[k]
                        for k in ("ebit", "ebitda", "basic", "nwc")
                        if b.get(k) is None
                    ),
                ]
            )
            for p, t in x["raw"].items():
                orig = old["raw"][p]
                doc = t.get("document", {})
                v = merge(t, doc)
                items = {
                    a.get("mapped_field", a["field"]): a for a in doc.get("items", [])
                }
                if "TRADE_FINASSET_NOTFVTPL" in items:
                    items["TRADE_FINASSET"] = items["TRADE_FINASSET_NOTFVTPL"]
                for k in fields:
                    item = items.get(k, {})
                    a = state(orig, k)
                    z = state(t, k)
                    source = (
                        t["sources"].get(k, t["fields"].get(k))
                        if k in v
                        else ("待核" if item else z)
                    )
                    if t["sources"].get(k) == "CONFLICT":
                        source = "别名冲突"
                    writer.writerow(
                        [
                            s,
                            p,
                            k,
                            a,
                            z,
                            v.get(k),
                            source,
                            item.get("status"),
                            doc.get("id"),
                            item.get("page"),
                            item.get("value"),
                            doc.get("url") if item else None,
                            doc.get("sha256") if item else None,
                        ]
                    )
                    c = totals.setdefault(("历史字段", k), Counter())
                    c.update(
                        {
                            "n": 1,
                            "old": int(number(orig.get(k))),
                            "after": int(number(v.get(k))),
                            "pdf": int(bool(item)),
                            "matched": int(item.get("status") == "MATCHED"),
                            z: 1,
                        }
                    )
            keys = [
                k
                for k, v in r.items()
                if k not in fields and k != "book_proxy" and (number(v) or v is None)
            ]
            keys += list(GAPS)
            refs = set(b["status"]) | {"nwc_ratio"}
            for k in dict.fromkeys(keys + list(REASONS) + ["trading", "beta_score"]):
                oldval = previous.get(k)
                val = b.get(k) if k in refs else r.get(k)
                if k == "trading":
                    oldval = previous.get("TRADE_FINASSET")
                if k == "beta_score":
                    val = x["beta_score"]["score"]
                label = "参考" if k in refs or k == "beta_score" else "原口径"
                status = b["status"].get(
                    k, r["status"].get(k, "PARTIAL" if number(val) else "UNAVAILABLE")
                )
                reason = (
                    ""
                    if number(val)
                    else REASONS.get(k, GAPS.get(k, "缺少必要输入、有效分母或审核"))
                )
                if k in ("ebit", "ebitda") and not number(val):
                    reason += " " + " ".join(
                        p + " 利息缺失"
                        for p in r["terms"]
                        if x["raw"].get(p, {}).get("FE_INTEREST_EXPENSE") is None
                    )
                if k == "nwc" and not number(val):
                    reason += " " + " ".join(b["omitted_nwc"])
                if k == "beta_score" and val is None:
                    reason = "权重不足80%或缺EBIT收益率"
                metrics.append([s, x["name"], k, label, oldval, val, status, reason])
                totals.setdefault((label, k), Counter()).update(
                    n=1, old=int(number(oldval)), after=int(number(val))
                )
            for k in (
                "ebitda",
                "roic",
                "nopat",
                "turnover",
                "interest_cover",
                "basic",
                "nwc",
                "net",
                "traditional",
                "da",
                "ebit_yield",
                "ebitda_yield",
                "nwc_ratio",
            ):
                strict_reason = (
                    "折摊损益归属未审核"
                    if k in ("ebitda", "da")
                    else "其他经营流动项目未审核"
                    if k.startswith("nwc")
                    else "审核资本桥及经营资产匹配不足"
                )
                metrics.append(
                    [
                        s,
                        x["name"],
                        k,
                        "严格",
                        previous.get(k),
                        r.get(k),
                        r["status"].get(
                            k, "PARTIAL" if number(r.get(k)) else "UNAVAILABLE"
                        ),
                        "" if number(r.get(k)) else strict_reason,
                    ]
                )
                totals.setdefault(("严格", k), Counter()).update(
                    n=1, old=int(number(previous.get(k))), after=int(number(r.get(k)))
                )

    def save(name, header, rows):
        with (out / name).open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(header.split())
            w.writerows(rows)

    save("metrics.csv", "代码 公司 指标 口径 修复前 修复后 状态 缺口", metrics)
    save(
        "issuers.csv",
        "代码 公司 期间 分组 严格评分 Beta评分 Beta权重 折摊截止 缺口",
        companies,
    )
    save(
        "coverage.csv",
        "口径 字段或指标 分母 前 后 前覆盖率 后覆盖率 采集未返回 采集null 未采集 显式零 PDF候选期数 金额相同期数",
        (
            [
                kind,
                k,
                c["n"],
                c["old"],
                c["after"],
                f"{c['old'] / c['n']:.2%}",
                f"{c['after'] / c['n']:.2%}",
                *[
                    c[j]
                    for j in ("未返回", "null", "未采集", "显式零", "pdf", "matched")
                ],
            ]
            for (kind, k), c in totals.items()
        ),
    )


if __name__ == "__main__":
    write(*map(Path, sys.argv[1:]))
