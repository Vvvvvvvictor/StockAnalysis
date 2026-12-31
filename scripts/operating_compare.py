"""Compare published and rebuilt operating JSON for the entire pool."""

import csv
import json
import sys
from collections import Counter
from pathlib import Path

from vrt.operating import PROFIT

METRICS = (
    PROFIT
    + ["nopat"]
    + [
        k + suffix
        for k in PROFIT + ["nopat"]
        for suffix in ("_margin", "_growth", "_volatility")
    ]
    + """da tax_rate reconstruction gap gap_ratio difference market debt minority preferred gross basic nonop net ev capital average capital_gap
ebit_yield ebitda_yield nopat_yield fcff_yield ebit_multiple ebitda_multiple nopat_multiple fcff_multiple
roic incremental turnover nwc nwc_ratio net_ratio interest_cover leverage net_leverage fcf fcff fcf_conversion fcf_nopat capex_ebitda maintenance owner owner_margin fcf_margin conversion burden ccc dso dio dpo ar_ratio contract_ratio liquidity sales_growth fcf_growth""".split()
)
FIELDS = {
    "roic": "TOTAL_EQUITY MONETARYFUNDS TOTAL_ASSETS",
    "turnover": "TOTAL_EQUITY MONETARYFUNDS TOTAL_OPERATE_INCOME",
    "interest_cover": "FE_INTEREST_EXPENSE",
    "burden": "CONSTRUCT_LONG_ASSET NETCASH_OPERATE",
    "fcf_growth": "NETCASH_OPERATE CONSTRUCT_LONG_ASSET",
    "fcff_multiple": "NETCASH_OPERATE CONSTRUCT_LONG_ASSET",
    "risk_coverage_pct": "净资本 风险资本准备合计",
    "ccc": "INVENTORY ACCOUNTS_RECE ACCOUNTS_PAYABLE",
}
ALIASES = {
    "nopat": "core_nopat",
    "roic": "core_roic",
    "ev": "estimated",
    "core_volatility": "volatility",
}


def write(before, site, out):
    out.mkdir(exist_ok=True, parents=True)
    counts = Counter()
    rows = []
    gaps = []
    for path in sorted((site / "operating").glob("*.json")):
        new = json.loads(path.read_text())
        previous = before / "operating" / path.name
        old = json.loads(previous.read_text()) if previous.exists() else {"latest": {}, "total": None}
        current, prior = new["latest"], old["latest"]
        sector = "券商" if new["broker"] else "银行" if new["bank"] else "普通"
        keys = list(new["details"]) + new["missing"] if new["bank"] else METRICS
        for k in keys + ["total"]:
            v = new["total"] if k == "total" else current.get(k)
            orig = old["total"] if k == "total" else prior.get(k)
            ref = prior.get("beta", {}).get(ALIASES.get(k, k))
            if k == "ev":
                ref = prior.get("ev_tiers", {}).get("estimated", {}).get("value")
            if k.endswith(("_yield", "_multiple")):
                ref = prior.get("beta", {}).get("selected_" + k)
            if k == "total":
                ref = old.get("beta_score", {}).get("score")
            counts[sector, k, "n"] += 1
            counts[sector, k, "old"] += orig is not None
            counts[sector, k, "available"] += orig is not None or ref is not None
            counts[sector, k, "new"] += v is not None
            rows.append([sector, new["name"], k, orig, ref, v])
            if v is not None:
                continue
            fields = FIELDS.get(k, "").split()
            api = []
            pdf = []
            for field in fields:
                api.append(
                    field
                    + " "
                    + (
                        "有"
                        if any(
                            r.get(field) is not None
                            for t, r in new["raw"].items()
                            if t in current.get("terms", {})
                        )
                        else "本期接口无值"
                    )
                )
                periods = [
                    t
                    for t, r in new["raw"].items()
                    if t.endswith(("06-30", "12-31"))
                    and any(
                        i["field"] == field and i["paired"] and i["value"] is not None
                        for i in r.get("document", {}).get("items", [])
                    )
                ]
                pdf.append(
                    field + " " + (max(periods) if periods else "未定位当期配对金额")
                )
            reason = current.get("missing_inputs", {}).get(k)
            if k == "risk_coverage_pct":
                reason = "集团合并报表未定位券商子公司净资本和风险资本准备总额"
            if not fields or not reason:
                raise ValueError((new["name"], k, "请核对缺口"))
            gaps.append(
                [
                    new["name"],
                    k,
                    "、".join(fields),
                    "；".join(api),
                    "；".join(pdf),
                    "能推导分母"
                    if k not in ("interest_cover", "risk_coverage_pct")
                    else "无可靠正值",
                    "无经济意义"
                    if k != "risk_coverage_pct"
                    else "集团权益不能替代净资本",
                    reason,
                ]
            )
    for name, head, body in [
        ("metrics", "分类 公司 指标 原主值 原参考值 新值", rows),
        ("missing", "公司 指标 原始字段 API 年报或半年报 能否推导 代理 原因", gaps),
        (
            "coverage",
            "分类 指标 分母 原主值 原含参考 新值",
            [
                [s, k, *[counts[s, k, f] for f in ("n", "old", "available", "new")]]
                for s, k, col in counts
                if col == "n"
            ],
        ),
    ]:
        with (out / (name + ".csv")).open("w", newline="") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow(head.split())
            writer.writerows(body)
    for col in ("old", "available", "new", "n"):
        print(
            col,
            sum(
                n
                for (sector, k, key), n in counts.items()
                if sector == "普通" and k != "total" and col == key
            ),
        )


if __name__ == "__main__":
    write(*map(Path, sys.argv[1:]))
